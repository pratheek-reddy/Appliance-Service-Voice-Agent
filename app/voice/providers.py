from __future__ import annotations

import logging
from typing import Protocol

import httpx

logger = logging.getLogger("shs_agent.voice.providers")


class SpeechProvider(Protocol):
    def transcribe_recording_url(self, recording_url: str) -> str:
        ...

    def transcribe_audio_bytes(self, audio_bytes: bytes, mime_type: str = "audio/wav") -> str:
        ...

    def synthesize_speech(self, text: str, output_format: str = "mp3_44100_128") -> bytes:
        ...


class MockSpeechProvider(SpeechProvider):
    def transcribe_recording_url(self, recording_url: str) -> str:
        return "I need appliance service."

    def transcribe_audio_bytes(self, audio_bytes: bytes, mime_type: str = "audio/wav") -> str:
        return "I need appliance service."

    def synthesize_speech(self, text: str, output_format: str = "mp3_44100_128") -> bytes:
        return f"MOCK_MP3:{text}".encode("utf-8")


class BaseDeepgramProvider:
    def __init__(self, deepgram_api_key: str, deepgram_model: str) -> None:
        self.deepgram_api_key = deepgram_api_key
        self.deepgram_model = deepgram_model

    def transcribe_recording_url(self, recording_url: str) -> str:
        url = f"https://api.deepgram.com/v1/listen?model={self.deepgram_model}&smart_format=true"
        headers = {
            "Authorization": f"Token {self.deepgram_api_key}",
            "Content-Type": "application/json",
        }
        payload = {"url": recording_url}
        logger.info(
            "deepgram_prerecorded_request model=%s mode=url url=%s",
            self.deepgram_model,
            recording_url,
        )
        with httpx.Client(timeout=20.0) as client:
            try:
                response = client.post(url, headers=headers, json=payload)
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                body = exc.response.text[:300] if exc.response is not None else ""
                logger.error(
                    "deepgram_prerecorded_error status=%s body=%s",
                    exc.response.status_code if exc.response is not None else "unknown",
                    body,
                )
                raise
            transcript = self._extract_transcript(response.json())
            logger.info(
                "deepgram_prerecorded_success status=%s transcript_chars=%s",
                response.status_code,
                len(transcript),
            )
            return transcript

    def transcribe_audio_bytes(self, audio_bytes: bytes, mime_type: str = "audio/wav") -> str:
        url = f"https://api.deepgram.com/v1/listen?model={self.deepgram_model}&smart_format=true"
        headers = {
            "Authorization": f"Token {self.deepgram_api_key}",
            "Content-Type": mime_type,
        }
        logger.info(
            "deepgram_prerecorded_request model=%s mode=bytes content_type=%s bytes=%s",
            self.deepgram_model,
            mime_type,
            len(audio_bytes),
        )
        with httpx.Client(timeout=20.0) as client:
            try:
                response = client.post(url, headers=headers, content=audio_bytes)
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                body = exc.response.text[:300] if exc.response is not None else ""
                logger.error(
                    "deepgram_prerecorded_error status=%s body=%s",
                    exc.response.status_code if exc.response is not None else "unknown",
                    body,
                )
                raise
            transcript = self._extract_transcript(response.json())
            logger.info(
                "deepgram_prerecorded_success status=%s transcript_chars=%s",
                response.status_code,
                len(transcript),
            )
            return transcript

    @staticmethod
    def _extract_transcript(data: dict) -> str:
        return (
            data.get("results", {})
            .get("channels", [{}])[0]
            .get("alternatives", [{}])[0]
            .get("transcript", "")
            .strip()
        )


class DeepgramElevenLabsProvider(BaseDeepgramProvider, SpeechProvider):
    def __init__(
        self,
        deepgram_api_key: str,
        deepgram_model: str,
        elevenlabs_api_key: str,
        elevenlabs_voice_id: str,
        elevenlabs_model_id: str,
    ) -> None:
        super().__init__(deepgram_api_key, deepgram_model)
        self.elevenlabs_api_key = elevenlabs_api_key
        self.elevenlabs_voice_id = elevenlabs_voice_id
        self.elevenlabs_model_id = elevenlabs_model_id

    def synthesize_speech(self, text: str, output_format: str = "mp3_44100_128") -> bytes:
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{self.elevenlabs_voice_id}"
        headers = {
            "xi-api-key": self.elevenlabs_api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        }
        payload = {
            "text": text,
            "model_id": self.elevenlabs_model_id,
        }
        logger.info(
            "elevenlabs_tts_request voice_id=%s model_id=%s output_format=%s text_chars=%s",
            self.elevenlabs_voice_id,
            self.elevenlabs_model_id,
            output_format,
            len(text),
        )
        with httpx.Client(timeout=30.0) as client:
            try:
                response = client.post(url, headers=headers, json=payload)
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                body = exc.response.text[:300] if exc.response is not None else ""
                logger.error(
                    "elevenlabs_tts_error status=%s body=%s",
                    exc.response.status_code if exc.response is not None else "unknown",
                    body,
                )
                raise
            logger.info(
                "elevenlabs_tts_success status=%s bytes=%s content_type=%s magic=%s",
                response.status_code,
                len(response.content),
                response.headers.get("content-type", ""),
                response.content[:8].hex(),
            )
            return response.content

class DeepgramOpenAIProvider(BaseDeepgramProvider, SpeechProvider):
    def __init__(
        self,
        deepgram_api_key: str,
        deepgram_model: str,
        openai_api_key: str,
        openai_base_url: str,
        openai_tts_model: str,
        openai_tts_voice: str,
    ) -> None:
        super().__init__(deepgram_api_key, deepgram_model)
        self.openai_api_key = openai_api_key
        self.openai_base_url = openai_base_url.rstrip("/")
        self.openai_tts_model = openai_tts_model
        self.openai_tts_voice = openai_tts_voice

    def synthesize_speech(self, text: str, output_format: str = "mp3_44100_128") -> bytes:
        response_format = self._response_format_for_output(output_format)
        payload = {
            "model": self.openai_tts_model,
            "voice": self.openai_tts_voice,
            "input": text,
            "response_format": response_format,
        }
        headers = {
            "Authorization": f"Bearer {self.openai_api_key}",
            "Content-Type": "application/json",
        }
        logger.info(
            "openai_tts_request model=%s voice=%s response_format=%s text_chars=%s",
            self.openai_tts_model,
            self.openai_tts_voice,
            response_format,
            len(text),
        )
        with httpx.Client(timeout=30.0) as client:
            try:
                response = client.post(
                    f"{self.openai_base_url}/v1/audio/speech",
                    headers=headers,
                    json=payload,
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                body = exc.response.text[:300] if exc.response is not None else ""
                logger.error(
                    "openai_tts_error status=%s body=%s",
                    exc.response.status_code if exc.response is not None else "unknown",
                    body,
                )
                raise
            logger.info(
                "openai_tts_success status=%s bytes=%s content_type=%s magic=%s",
                response.status_code,
                len(response.content),
                response.headers.get("content-type", ""),
                response.content[:8].hex(),
            )
            return response.content

    @staticmethod
    def _response_format_for_output(output_format: str) -> str:
        normalized = (output_format or "").lower()
        if normalized.startswith("pcm") or normalized.startswith("ulaw"):
            return "pcm"
        return "mp3"

    @staticmethod
    def _extract_transcript(data: dict) -> str:
        return (
            data.get("results", {})
            .get("channels", [{}])[0]
            .get("alternatives", [{}])[0]
            .get("transcript", "")
            .strip()
        )
