from fastapi import APIRouter, Depends, Query, Request, Response, WebSocket, status
from urllib.parse import parse_qsl
import logging
from typing import Optional

import httpx

from app.config import settings
from app.dependencies import get_audio_store, get_speech_provider, get_voice_agent
from app.errors import raise_api_error
from app.models.schemas import (
    VoiceInboundRequest,
    VoiceReplyResponse,
    VoiceSessionRecord,
    VoiceUtteranceRequest,
)
from app.services.voice_agent import VoiceAgentService
from app.services.realtime_voice import RealtimeVoiceBridge
from app.voice.audio_store import InMemoryAudioStore
from app.voice.providers import SpeechProvider
from app.voice.twilio import (
    twiml_play_and_hangup,
    twiml_play_and_record,
    validate_twilio_signature,
)

router = APIRouter(tags=["voice"])
logger = logging.getLogger("shs_agent.voice")


@router.post("/voice/inbound", response_model=VoiceReplyResponse)
def voice_inbound(
    payload: VoiceInboundRequest,
    agent: VoiceAgentService = Depends(get_voice_agent),
) -> VoiceReplyResponse:
    return agent.start_call(payload)


@router.post("/voice/twilio/inbound")
async def twilio_inbound(
    request: Request,
    agent: VoiceAgentService = Depends(get_voice_agent),
    tts: SpeechProvider = Depends(get_speech_provider),
    audio_store: InMemoryAudioStore = Depends(get_audio_store),
) -> Response:
    data = await _parse_twilio_form(request)
    _validate_twilio_request_if_configured(request, data)

    call_id = data.get("CallSid", "")
    if not call_id:
        raise_api_error(status.HTTP_400_BAD_REQUEST, "CALL_ID_MISSING", "CallSid is required")
    logger.info(
        "twilio_inbound call_id=%s from=%s to=%s",
        call_id,
        data.get("From"),
        data.get("To"),
    )

    inbound = VoiceInboundRequest(
        call_id=call_id,
        from_number=data.get("From"),
        to_number=data.get("To"),
    )
    reply = agent.start_call(inbound)
    action_url = f"{settings.api_prefix}/voice/twilio/utterance"
    audio_url = _audio_url_for_text(request, reply.text, tts, audio_store)
    return Response(content=twiml_play_and_record(audio_url, action_url), media_type="application/xml")


@router.post("/voice/twilio/utterance")
async def twilio_utterance(
    request: Request,
    agent: VoiceAgentService = Depends(get_voice_agent),
    stt: SpeechProvider = Depends(get_speech_provider),
    tts: SpeechProvider = Depends(get_speech_provider),
    audio_store: InMemoryAudioStore = Depends(get_audio_store),
) -> Response:
    data = await _parse_twilio_form(request)
    _validate_twilio_request_if_configured(request, data)

    call_id = data.get("CallSid", "")
    transcript = data.get("SpeechResult", "")
    recording_url = data.get("RecordingUrl", "")
    account_sid = data.get("AccountSid", "")
    logger.info(
        "twilio_utterance_received call_id=%s has_speech_result=%s has_recording_url=%s",
        call_id,
        bool(transcript.strip()),
        bool(recording_url),
    )
    if recording_url and not transcript.strip():
        normalized_url = _normalize_recording_url(recording_url)
        try:
            audio_bytes = _download_twilio_recording_if_possible(normalized_url, account_sid)
            if audio_bytes:
                logger.info(
                    "twilio_recording_downloaded call_id=%s bytes=%s",
                    call_id,
                    len(audio_bytes),
                )
                transcript = stt.transcribe_audio_bytes(audio_bytes, mime_type="audio/wav")
            else:
                logger.info(
                    "twilio_recording_download_skipped_or_failed call_id=%s using_url_mode=true",
                    call_id,
                )
                transcript = stt.transcribe_recording_url(normalized_url)
        except Exception as exc:  # pragma: no cover
            logger.error(
                "Deepgram transcription failed for call %s: %s",
                call_id,
                str(exc),
            )
            transcript = ""
    if not call_id:
        raise_api_error(status.HTTP_400_BAD_REQUEST, "CALL_ID_MISSING", "CallSid is required")
    if not transcript.strip():
        action_url = f"{settings.api_prefix}/voice/twilio/utterance"
        retry_audio_url = _audio_url_for_text(
            request,
            "Sorry, I could not transcribe that clearly. Please repeat your issue.",
            tts,
            audio_store,
        )
        return Response(content=twiml_play_and_record(retry_audio_url, action_url), media_type="application/xml")

    confidence = None
    if data.get("Confidence"):
        try:
            confidence = float(data["Confidence"])
        except ValueError:
            confidence = None

    reply = agent.handle_utterance(
        call_id=call_id,
        payload=VoiceUtteranceRequest(
            transcript=transcript,
            is_final=True,
            confidence=confidence,
        ),
    )
    logger.info(
        "twilio_utterance_reply call_id=%s case_id=%s end_call=%s text_chars=%s",
        call_id,
        reply.case_id,
        reply.end_call,
        len(reply.text),
    )
    if reply.end_call:
        audio_url = _audio_url_for_text(request, reply.text, tts, audio_store)
        return Response(content=twiml_play_and_hangup(audio_url), media_type="application/xml")

    action_url = f"{settings.api_prefix}/voice/twilio/utterance"
    audio_url = _audio_url_for_text(request, reply.text, tts, audio_store)
    return Response(content=twiml_play_and_record(audio_url, action_url), media_type="application/xml")


@router.post("/voice/twilio/status")
async def twilio_status(
    request: Request, agent: VoiceAgentService = Depends(get_voice_agent)
) -> dict:
    data = await _parse_twilio_form(request)
    _validate_twilio_request_if_configured(request, data)

    call_id = data.get("CallSid", "")
    status_value = data.get("CallStatus", "")
    if call_id and status_value.lower() in {"completed", "canceled", "failed", "busy", "no-answer"}:
        agent.end_session(call_id, reason=f"provider_status:{status_value}")
    return {"status": "ok"}


@router.post("/voice/twilio/stream/inbound")
async def twilio_stream_inbound(
    request: Request,
    agent: VoiceAgentService = Depends(get_voice_agent),
) -> Response:
    data = await _parse_twilio_form(request)
    _validate_twilio_request_if_configured(request, data)

    call_id = data.get("CallSid", "")
    if not call_id:
        raise_api_error(status.HTTP_400_BAD_REQUEST, "CALL_ID_MISSING", "CallSid is required")

    inbound = VoiceInboundRequest(
        call_id=call_id,
        from_number=data.get("From"),
        to_number=data.get("To"),
    )
    agent.start_call(inbound)

    ws_url = (
        str(request.base_url).replace("http://", "ws://").replace("https://", "wss://").rstrip("/")
        + f"{settings.api_prefix}/voice/twilio/media-stream"
    )
    twiml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        "<Connect>"
        f"<Stream url=\"{ws_url}\" />"
        "</Connect>"
        "</Response>"
    )
    return Response(content=twiml, media_type="application/xml")


@router.websocket("/voice/twilio/media-stream")
async def twilio_media_stream(
    websocket: WebSocket,
    call_id: str = Query(""),
    agent: VoiceAgentService = Depends(get_voice_agent),
    speech_provider: SpeechProvider = Depends(get_speech_provider),
) -> None:
    bridge = RealtimeVoiceBridge(
        call_id=call_id,
        twilio_ws=websocket,
        voice_agent=agent,
        speech_provider=speech_provider,
        deepgram_api_key=settings.deepgram_api_key,
        deepgram_model=settings.deepgram_model,
    )
    await bridge.run()


def _validate_twilio_request_if_configured(request: Request, params: dict[str, str]) -> None:
    if not settings.twilio_auth_token:
        return
    signature = request.headers.get("x-twilio-signature", "")
    if not signature:
        raise_api_error(status.HTTP_403_FORBIDDEN, "TWILIO_SIGNATURE_MISSING", "Missing Twilio signature")
    url = str(request.url)
    valid = validate_twilio_signature(
        auth_token=settings.twilio_auth_token,
        signature=signature,
        url=url,
        params=params,
    )
    if not valid:
        raise_api_error(status.HTTP_403_FORBIDDEN, "TWILIO_SIGNATURE_INVALID", "Invalid Twilio signature")


async def _parse_twilio_form(request: Request) -> dict[str, str]:
    body = (await request.body()).decode("utf-8")
    return {key: value for key, value in parse_qsl(body, keep_blank_values=True)}


@router.get("/voice/audio/{audio_id}.mp3")
def get_voice_audio(audio_id: str, audio_store: InMemoryAudioStore = Depends(get_audio_store)) -> Response:
    audio = audio_store.get(audio_id)
    if not audio:
        raise_api_error(status.HTTP_404_NOT_FOUND, "VOICE_AUDIO_NOT_FOUND", "Voice audio not found")
    return Response(content=audio, media_type="audio/mpeg")


@router.post("/voice/{call_id}/utterance", response_model=VoiceReplyResponse)
def voice_utterance(
    call_id: str,
    payload: VoiceUtteranceRequest,
    agent: VoiceAgentService = Depends(get_voice_agent),
) -> VoiceReplyResponse:
    return agent.handle_utterance(call_id=call_id, payload=payload)


@router.get("/voice/{call_id}", response_model=VoiceSessionRecord)
def get_voice_session(
    call_id: str, agent: VoiceAgentService = Depends(get_voice_agent)
) -> VoiceSessionRecord:
    session = agent.get_session(call_id)
    if not session:
        raise_api_error(status.HTTP_404_NOT_FOUND, "VOICE_SESSION_NOT_FOUND", "Voice session not found")
    return session


def _audio_url_for_text(
    request: Request, text: str, tts: SpeechProvider, audio_store: InMemoryAudioStore
) -> str:
    audio_id = audio_store.put(tts.synthesize_speech(text))
    return f"{str(request.base_url).rstrip('/')}{settings.api_prefix}/voice/audio/{audio_id}.mp3"


def _normalize_recording_url(recording_url: str) -> str:
    value = recording_url.strip()
    if not value:
        return value
    if value.lower().endswith(".wav"):
        return value
    return f"{value}.wav"


def _download_twilio_recording_if_possible(
    recording_url: str, account_sid: str
) -> Optional[bytes]:
    if not recording_url or not account_sid or not settings.twilio_auth_token:
        return None
    try:
        with httpx.Client(timeout=15.0) as client:
            response = client.get(
                recording_url,
                auth=(account_sid, settings.twilio_auth_token),
            )
            response.raise_for_status()
            return response.content
    except Exception:
        return None
