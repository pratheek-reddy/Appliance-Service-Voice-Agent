from __future__ import annotations

import asyncio
import audioop
import base64
import json
import logging
import struct
from urllib.parse import urlparse
from typing import Optional

import httpx
from fastapi import WebSocket, WebSocketDisconnect

try:
    from websockets.asyncio.client import connect as ws_connect
except ImportError:  # pragma: no cover
    ws_connect = None

from app.models.schemas import VoiceInboundRequest, VoiceUtteranceRequest
from app.config import settings
from app.services.voice_agent import VoiceAgentService
from app.voice.providers import SpeechProvider

logger = logging.getLogger("shs_agent.realtime_voice")


class RealtimeVoiceBridge:
    def __init__(
        self,
        call_id: Optional[str],
        twilio_ws: WebSocket,
        voice_agent: VoiceAgentService,
        speech_provider: SpeechProvider,
        deepgram_api_key: Optional[str],
        deepgram_model: str,
    ) -> None:
        self.call_id = call_id or ""
        self.twilio_ws = twilio_ws
        self.voice_agent = voice_agent
        self.speech_provider = speech_provider
        self.deepgram_api_key = deepgram_api_key
        self.deepgram_model = deepgram_model
        self.stream_sid: Optional[str] = None
        self._deepgram_ws = None
        self._recv_task: Optional[asyncio.Task] = None
        self._greeting_sent = False
        self._media_frames_in = 0
        self._media_frames_out = 0
        self._twilio_closed = False
        self._stream_failures = 0
        self._fallback_triggered = False
        self.account_sid: Optional[str] = None
        self.public_base_url = self._derive_public_base_url()
        self._stt_parts: list[str] = []
        self._last_interim_transcript: str = ""
        self._is_speaking = False
        self._barge_in_event = asyncio.Event()

    async def run(self) -> None:
        await self.twilio_ws.accept()
        logger.info(
            json.dumps(
                {
                    "event": "twilio_ws_connected",
                    "call_id": self.call_id,
                }
            )
        )
        # Delay Deepgram connection until we receive the first media frame.
        # This avoids Deepgram timing out on idle streams during greeting.

        try:
            while True:
                try:
                    message = await self.twilio_ws.receive_text()
                except (WebSocketDisconnect, RuntimeError):
                    self._twilio_closed = True
                    logger.info(
                        json.dumps(
                            {
                                "event": "twilio_stream_disconnected",
                                "call_id": self.call_id,
                                "stream_sid": self.stream_sid,
                            }
                        )
                    )
                    break
                event = json.loads(message)
                event_type = event.get("event")
                if event_type == "start":
                    self.stream_sid = event.get("start", {}).get("streamSid")
                    self.account_sid = event.get("start", {}).get("accountSid")
                    if not self.call_id:
                        self.call_id = event.get("start", {}).get("callSid", "")
                    logger.info(
                        json.dumps(
                            {
                                "event": "twilio_stream_start",
                                "call_id": self.call_id,
                                "stream_sid": self.stream_sid,
                            }
                        )
                    )
                    await self._send_initial_greeting_if_available()
                elif event_type == "media":
                    await self._handle_media(event)
                elif event_type == "stop":
                    logger.info(
                        json.dumps(
                            {
                                "event": "twilio_stream_stop",
                                "call_id": self.call_id,
                                "stream_sid": self.stream_sid,
                                "media_frames_in": self._media_frames_in,
                                "media_frames_out": self._media_frames_out,
                            }
                        )
                    )
                    break
        finally:
            if self._recv_task:
                self._recv_task.cancel()
            if self._deepgram_ws:
                await self._deepgram_ws.close()
            if not self._twilio_closed:
                try:
                    await self.twilio_ws.close()
                except RuntimeError:
                    pass
            logger.info(
                json.dumps(
                    {
                        "event": "twilio_ws_closed",
                        "call_id": self.call_id,
                    }
                )
            )

    async def _connect_deepgram(self) -> None:
        if ws_connect is None:
            raise RuntimeError(
                "websockets dependency is required for Deepgram live STT."
            )
        url = (
            "wss://api.deepgram.com/v1/listen"
            f"?model={self.deepgram_model}"
            "&encoding=mulaw"
            "&sample_rate=8000"
            "&interim_results=true"
            "&punctuate=true"
            "&smart_format=true"
            "&endpointing=3500"
            "&utterance_end_ms=4000"
        )
        self._deepgram_ws = await ws_connect(
            url,
            additional_headers={"Authorization": f"Token {self.deepgram_api_key}"},
        )
        logger.info(
            json.dumps(
                {
                    "event": "deepgram_ws_connected",
                    "call_id": self.call_id,
                    "model": self.deepgram_model,
                }
            )
        )
        self._recv_task = asyncio.create_task(self._receive_deepgram_results())

    async def _handle_media(self, event: dict) -> None:
        payload = event.get("media", {}).get("payload")
        if not payload:
            return
        if not self._deepgram_ws and self.deepgram_api_key:
            await self._connect_deepgram()
        if not self._deepgram_ws:
            return
        audio_bytes = base64.b64decode(payload)
        self._media_frames_in += 1
        if self._is_speaking and not self._barge_in_event.is_set():
            if _has_voice_activity(audio_bytes):
                self._barge_in_event.set()
                logger.info(
                    json.dumps(
                        {
                            "event": "twilio_barge_in_detected",
                            "call_id": self.call_id,
                            "stream_sid": self.stream_sid,
                        }
                    )
                )
                await self._send_clear_to_twilio()
        try:
            await self._deepgram_ws.send(audio_bytes)
        except Exception as exc:  # pragma: no cover
            logger.warning(
                json.dumps(
                    {
                        "event": "deepgram_send_failed",
                        "call_id": self.call_id,
                        "error": str(exc),
                    }
                )
            )

    async def _receive_deepgram_results(self) -> None:
        if not self._deepgram_ws:
            return
        while True:
            message = await self._deepgram_ws.recv()
            data = json.loads(message)
            if data.get("type") == "UtteranceEnd":
                transcript = " ".join(self._stt_parts).strip() or self._last_interim_transcript.strip()
                self._stt_parts = []
                self._last_interim_transcript = ""
                if transcript and self.call_id:
                    logger.info(
                        json.dumps(
                            {
                                "event": "deepgram_final_transcript",
                                "call_id": self.call_id,
                                "chars": len(transcript),
                                "transcript": transcript,
                                "source": "utterance_end",
                            }
                        )
                    )
                    await self._handle_final_transcript(transcript)
                continue
            transcript = (
                data.get("channel", {})
                .get("alternatives", [{}])[0]
                .get("transcript", "")
                .strip()
            )
            is_final = bool(data.get("is_final"))
            speech_final = bool(data.get("speech_final"))
            if transcript and not is_final:
                self._last_interim_transcript = transcript
                logger.info(
                    json.dumps(
                        {
                            "event": "deepgram_interim_transcript",
                            "call_id": self.call_id,
                            "chars": len(transcript),
                            "transcript": transcript,
                        }
                    )
                )
            if not transcript:
                continue
            if not self.call_id:
                continue
            # Some streams don't emit speech_final reliably; process finalized chunks directly.
            if is_final:
                self._stt_parts.append(transcript)
                self._last_interim_transcript = ""
            if not is_final and not speech_final:
                continue
            transcript = " ".join(self._stt_parts).strip()
            self._stt_parts = []
            self._last_interim_transcript = ""
            if not transcript:
                continue
            logger.info(
                json.dumps(
                    {
                        "event": "deepgram_final_transcript",
                        "call_id": self.call_id,
                        "chars": len(transcript),
                        "transcript": transcript,
                    }
                )
            )

            await self._handle_final_transcript(transcript)

    async def _handle_final_transcript(self, transcript: str) -> None:
        try:
            reply = self.voice_agent.handle_utterance(
                self.call_id,
                VoiceUtteranceRequest(
                    transcript=transcript,
                    is_final=True,
                    confidence=None,
                ),
            )
            audio = self._safe_synthesize(reply.text)
            if audio:
                await self._send_audio_to_twilio(audio)
                if self._fallback_triggered:
                    return
            if reply.end_call:
                return
        except Exception as exc:  # pragma: no cover
            logger.error(
                json.dumps(
                    {
                        "event": "voice_turn_failed",
                        "call_id": self.call_id,
                        "error": str(exc),
                    }
                )
            )

    async def _send_audio_to_twilio(self, audio_bytes: bytes) -> None:
        if not self.stream_sid or self._twilio_closed:
            return
        # Twilio media streams expect 8kHz mu-law audio paced in small frames.
        try:
            mulaw_bytes = _to_mulaw_8k(audio_bytes)
        except Exception as exc:  # pragma: no cover
            self._stream_failures += 1
            logger.error(
                json.dumps(
                    {
                        "event": "twilio_audio_send_failed",
                        "call_id": self.call_id,
                        "stream_sid": self.stream_sid,
                        "error": str(exc),
                    }
                )
            )
            await self._trigger_non_stream_fallback(reason=f"conversion_failed:{exc}")
            return
        frame_size = 160  # 20ms at 8kHz, 8-bit mu-law.
        self._is_speaking = True
        self._barge_in_event.clear()
        for offset in range(0, len(mulaw_bytes), frame_size):
            if self._barge_in_event.is_set():
                logger.info(
                    json.dumps(
                        {
                            "event": "twilio_audio_stopped_for_barge_in",
                            "call_id": self.call_id,
                            "stream_sid": self.stream_sid,
                        }
                    )
                )
                break
            frame = mulaw_bytes[offset : offset + frame_size]
            payload = base64.b64encode(frame).decode("utf-8")
            message = {
                "event": "media",
                "streamSid": self.stream_sid,
                "media": {"payload": payload},
            }
            try:
                await self.twilio_ws.send_text(json.dumps(message))
            except (WebSocketDisconnect, RuntimeError):
                self._twilio_closed = True
                self._stream_failures += 1
                logger.info(
                    json.dumps(
                        {
                            "event": "twilio_audio_send_interrupted",
                            "call_id": self.call_id,
                            "stream_sid": self.stream_sid,
                        }
                    )
                )
                await self._trigger_non_stream_fallback(reason="ws_send_interrupted")
                self._is_speaking = False
                return
            self._media_frames_out += 1
            await asyncio.sleep(0.02)
        self._is_speaking = False
        logger.info(
            json.dumps(
                {
                    "event": "twilio_audio_sent",
                    "call_id": self.call_id,
                    "stream_sid": self.stream_sid,
                    "bytes": len(mulaw_bytes),
                    "frames_sent": (len(mulaw_bytes) + frame_size - 1) // frame_size,
                }
            )
        )

    async def _send_clear_to_twilio(self) -> None:
        if not self.stream_sid or self._twilio_closed:
            return
        message = {"event": "clear", "streamSid": self.stream_sid}
        try:
            await self.twilio_ws.send_text(json.dumps(message))
        except (WebSocketDisconnect, RuntimeError):
            self._twilio_closed = True

    async def _send_initial_greeting_if_available(self) -> None:
        if self._greeting_sent or not self.call_id:
            return
        session = self.voice_agent.get_session(self.call_id)
        if not session:
            reply = self.voice_agent.start_call(
                VoiceInboundRequest(call_id=self.call_id)
            )
            greeting_text = reply.text
        else:
            greeting_text = None
            caller_turns = [turn for turn in session.turns if turn.get("role") == "caller"]
            if caller_turns:
                greeting_text = "We got disconnected. Let us continue from where we left off."
            else:
                for turn in reversed(session.turns):
                    if turn.get("role") == "agent" and turn.get("text"):
                        greeting_text = str(turn["text"])
                        break
        if not greeting_text:
            return
        logger.info(
            json.dumps(
                {
                    "event": "twilio_greeting_synth",
                    "call_id": self.call_id,
                    "chars": len(greeting_text),
                }
            )
        )
        audio = self._safe_synthesize(greeting_text)
        if audio:
            await self._send_audio_to_twilio(audio)
            self._greeting_sent = True

    def _safe_synthesize(self, text: str) -> Optional[bytes]:
        try:
            return self.speech_provider.synthesize_speech(
                text, output_format="pcm_16000"
            )
        except Exception as exc:  # pragma: no cover
            logger.error(
                json.dumps(
                    {
                        "event": "tts_synthesis_failed",
                        "call_id": self.call_id,
                        "error": str(exc),
                    }
                )
            )
            return None

    async def _trigger_non_stream_fallback(self, reason: str) -> None:
        if self._fallback_triggered:
            return
        if not self.call_id or not self.account_sid or not settings.twilio_auth_token:
            return
        if not self.public_base_url:
            return
        self._fallback_triggered = True
        fallback_url = f"{self.public_base_url}{settings.api_prefix}/voice/twilio/inbound"
        twilio_url = (
            f"https://api.twilio.com/2010-04-01/Accounts/{self.account_sid}/Calls/{self.call_id}.json"
        )
        payload = {"Method": "POST", "Url": fallback_url}
        try:
            with httpx.Client(timeout=5.0) as client:
                response = client.post(
                    twilio_url,
                    data=payload,
                    auth=(self.account_sid, settings.twilio_auth_token),
                )
                response.raise_for_status()
            logger.warning(
                json.dumps(
                    {
                        "event": "twilio_stream_fallback_triggered",
                        "call_id": self.call_id,
                        "stream_sid": self.stream_sid,
                        "reason": reason,
                        "fallback_url": fallback_url,
                    }
                )
            )
        except Exception as exc:  # pragma: no cover
            logger.error(
                json.dumps(
                    {
                        "event": "twilio_stream_fallback_failed",
                        "call_id": self.call_id,
                        "stream_sid": self.stream_sid,
                        "reason": reason,
                        "error": str(exc),
                    }
                )
            )

    def _derive_public_base_url(self) -> str:
        parsed = urlparse(str(self.twilio_ws.url))
        if not parsed.netloc:
            return ""
        scheme = "https" if parsed.scheme == "wss" else "http"
        return f"{scheme}://{parsed.netloc}"


def _extract_mulaw_payload(audio_bytes: bytes) -> bytes:
    # Some providers return u-law in a WAV container. Strip headers when present.
    if len(audio_bytes) < 12 or audio_bytes[:4] != b"RIFF" or audio_bytes[8:12] != b"WAVE":
        return audio_bytes

    offset = 12
    total_len = len(audio_bytes)
    while offset + 8 <= total_len:
        chunk_id = audio_bytes[offset : offset + 4]
        chunk_size = struct.unpack("<I", audio_bytes[offset + 4 : offset + 8])[0]
        data_start = offset + 8
        data_end = data_start + chunk_size
        if data_end > total_len:
            break
        if chunk_id == b"data":
            return audio_bytes[data_start:data_end]
        # Chunks are word-aligned.
        offset = data_end + (chunk_size % 2)
    return audio_bytes


def _to_mulaw_8k(audio_bytes: bytes) -> bytes:
    if audio_bytes.startswith(b"ID3") or audio_bytes[:2] in {b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"}:
        raise ValueError("received compressed MP3 audio, expected PCM/WAV for conversion")

    if len(audio_bytes) < 12:
        return audioop.lin2ulaw(audio_bytes, 2)

    if audio_bytes[:4] != b"RIFF":
        # OpenAI pcm is raw mono PCM16LE (24kHz).
        if len(audio_bytes) % 2 == 1:
            audio_bytes = audio_bytes[:-1]
        audio_bytes = _condition_pcm(audio_bytes, sample_width=2)
        pcm_8k, _ = audioop.ratecv(audio_bytes, 2, 1, 24000, 8000, None)
        return audioop.lin2ulaw(pcm_8k, 2)

    fmt_audio_format = 1
    fmt_sample_rate = 16000
    fmt_bits_per_sample = 16
    fmt_channels = 1
    data_chunk = b""

    offset = 12
    total_len = len(audio_bytes)
    while offset + 8 <= total_len:
        chunk_id = audio_bytes[offset : offset + 4]
        chunk_size = struct.unpack("<I", audio_bytes[offset + 4 : offset + 8])[0]
        data_start = offset + 8
        data_end = data_start + chunk_size
        if data_end > total_len:
            break
        if chunk_id == b"fmt " and chunk_size >= 16:
            fmt = audio_bytes[data_start:data_end]
            fmt_audio_format = struct.unpack("<H", fmt[0:2])[0]
            fmt_channels = struct.unpack("<H", fmt[2:4])[0]
            fmt_sample_rate = struct.unpack("<I", fmt[4:8])[0]
            fmt_bits_per_sample = struct.unpack("<H", fmt[14:16])[0]
        elif chunk_id == b"data":
            data_chunk = audio_bytes[data_start:data_end]
        offset = data_end + (chunk_size % 2)

    if not data_chunk:
        return _extract_mulaw_payload(audio_bytes)

    logger.info(
        json.dumps(
            {
                "event": "wav_decode_info",
                "riff_type": audio_bytes[8:12].decode("ascii", errors="replace"),
                "audio_format": fmt_audio_format,
                "sample_rate": fmt_sample_rate,
                "bits_per_sample": fmt_bits_per_sample,
                "channels": fmt_channels,
                "data_chunk_bytes": len(data_chunk),
            }
        )
    )

    if fmt_audio_format != 1 or fmt_bits_per_sample != 16:
        raise ValueError(
            f"unsupported wav format audio_format={fmt_audio_format} bits_per_sample={fmt_bits_per_sample}"
        )

    if fmt_channels != 1:
        data_chunk = audioop.tomono(data_chunk, 2, 0.5, 0.5)

    if len(data_chunk) % 2 == 1:
        data_chunk = data_chunk[:-1]
    data_chunk = _condition_pcm(data_chunk, sample_width=2)

    if fmt_sample_rate != 8000:
        data_chunk, _ = audioop.ratecv(
            data_chunk, 2, 1, fmt_sample_rate, 8000, None
        )
    return audioop.lin2ulaw(data_chunk, 2)


def _condition_pcm(pcm: bytes, sample_width: int) -> bytes:
    if not pcm:
        return pcm
    peak = audioop.max(pcm, sample_width)
    if peak <= 0:
        return pcm

    # Keep headroom before mu-law companding to reduce crackle on sharp words.
    target_peak = 22000.0
    gain = min(1.0, target_peak / float(peak))
    if gain < 0.995:
        pcm = audioop.mul(pcm, sample_width, gain)

    # Apply a short fade-in and fade-out to reduce frame-boundary pops.
    sample_count = len(pcm) // sample_width
    ramp = min(80, sample_count // 2)  # ~5ms at 16kHz, ~10ms at 8kHz
    if ramp <= 1:
        return pcm

    out = bytearray(pcm)
    for i in range(ramp):
        factor = i / float(ramp - 1)
        start = i * sample_width
        end = len(out) - (i + 1) * sample_width

        sample_in = int.from_bytes(out[start : start + sample_width], "little", signed=True)
        sample_out = int.from_bytes(out[end : end + sample_width], "little", signed=True)

        adj_in = int(sample_in * factor)
        adj_out = int(sample_out * factor)

        out[start : start + sample_width] = int(adj_in).to_bytes(sample_width, "little", signed=True)
        out[end : end + sample_width] = int(adj_out).to_bytes(sample_width, "little", signed=True)
    return bytes(out)


def _has_voice_activity(mulaw_bytes: bytes) -> bool:
    if not mulaw_bytes:
        return False
    try:
        pcm = audioop.ulaw2lin(mulaw_bytes, 2)
        rms = audioop.rms(pcm, 2)
        return rms >= 500
    except Exception:
        return False
