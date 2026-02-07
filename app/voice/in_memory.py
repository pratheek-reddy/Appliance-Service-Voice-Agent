from __future__ import annotations

from typing import Optional

from app.models.schemas import VoiceSessionRecord
from app.voice.base import VoiceSessionStore


class InMemoryVoiceSessionStore(VoiceSessionStore):
    def __init__(self) -> None:
        self._sessions: dict[str, VoiceSessionRecord] = {}

    def get(self, call_id: str) -> Optional[VoiceSessionRecord]:
        return self._sessions.get(call_id)

    def save(self, session: VoiceSessionRecord) -> VoiceSessionRecord:
        self._sessions[session.call_id] = session
        return session
