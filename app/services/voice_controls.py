from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.models.schemas import VoiceSessionRecord


@dataclass
class ControlEvent:
    type: str
    response_text: Optional[str] = None


class ControlRouter:
    def detect(self, session: VoiceSessionRecord, transcript: str) -> ControlEvent:
        if _wants_to_end(transcript):
            return ControlEvent(type="END_CALL", response_text="Thanks for calling. Goodbye.")
        if _is_repeat_request(transcript):
            last_agent = _last_agent_message(session) or ""
            if last_agent:
                return ControlEvent(type="REPEAT_LAST", response_text=last_agent)
        if _is_low_signal(transcript):
            return ControlEvent(type="LOW_SIGNAL", response_text="Sorry, I did not catch that. Could you repeat?")
        if _is_interruption(transcript):
            return ControlEvent(type="INTERRUPTED", response_text=None)
        return ControlEvent(type="NONE", response_text=None)

    def apply(self, session: VoiceSessionRecord, event: ControlEvent) -> None:
        if event.type == "END_CALL":
            session.meta["end_call_requested"] = True


def _wants_to_end(text: str) -> bool:
    lower = text.lower()
    return (
        "goodbye" in lower
        or "bye" in lower
        or "hang up" in lower
        or "hang the call" in lower
        or "end the call" in lower
    )


def _is_repeat_request(text: str) -> bool:
    lower = text.lower()
    return "repeat" in lower or "say that again" in lower


def _is_interruption(text: str) -> bool:
    lower = text.lower()
    return "wait" in lower or "hold on" in lower or "one second" in lower


def _is_low_signal(text: str) -> bool:
    stripped = text.strip().lower()
    if not stripped:
        return True
    return stripped in {"uh", "um", "hmm", "huh", "...", "noise"}


def _last_agent_message(session: VoiceSessionRecord) -> Optional[str]:
    for turn in reversed(session.turns):
        if turn.get("role") == "agent" and turn.get("text"):
            return str(turn["text"])
    return None
