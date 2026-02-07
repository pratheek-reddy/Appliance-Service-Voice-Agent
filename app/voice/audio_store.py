from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import uuid4


class InMemoryAudioStore:
    def __init__(self, ttl_seconds: int = 600) -> None:
        self.ttl_seconds = ttl_seconds
        self._items: dict[str, tuple[bytes, datetime]] = {}

    def put(self, audio_bytes: bytes) -> str:
        audio_id = str(uuid4())
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=self.ttl_seconds)
        self._items[audio_id] = (audio_bytes, expires_at)
        self._cleanup()
        return audio_id

    def get(self, audio_id: str) -> Optional[bytes]:
        item = self._items.get(audio_id)
        if not item:
            return None
        data, expires_at = item
        if expires_at < datetime.now(timezone.utc):
            self._items.pop(audio_id, None)
            return None
        return data

    def _cleanup(self) -> None:
        now = datetime.now(timezone.utc)
        expired = [key for key, (_, expires_at) in self._items.items() if expires_at < now]
        for key in expired:
            self._items.pop(key, None)
