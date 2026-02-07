from __future__ import annotations

from typing import Optional, Protocol

from app.models.schemas import VoiceSessionRecord


class VoiceSessionStore(Protocol):
    def get(self, call_id: str) -> Optional[VoiceSessionRecord]:
        ...

    def save(self, session: VoiceSessionRecord) -> VoiceSessionRecord:
        ...
