from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from app.models.schemas import VoiceSessionRecord
from app.services.voice_booking import _booking_details_done, _extract_name
from app.services.voice_profile import parse_phone, parse_time_window, parse_zip

MIN_TROUBLESHOOT_STEPS = 2


@dataclass
class PolicyContext:
    booking_intent: bool
    troubleshoot_intent: bool
    provide_info_intent: bool
    confirm_yes: bool
    confirm_no: bool
    end_call_intent: bool
    correction_intent: bool
    schedule_pending: bool
    schedule_confirmed: bool
    appliance_done: bool
    issue_done: bool
    troubleshooting_done: bool
    booking_details_done: bool
    booking_confirmed: bool
    booking_phase: str
    allowed_actions: list[str]
    recommended_action: str
    ranked_actions: list[str]


class ActionPolicy:
    def compute_context(self, session: VoiceSessionRecord, transcript: str) -> PolicyContext:
        booking_intent = _has_booking_intent(transcript)
        troubleshoot_intent = _has_troubleshoot_intent(transcript)
        provide_info_intent = _has_provide_info_intent(session, transcript)
        correction_intent = _has_correction_intent(transcript)
        confirm_yes = _is_affirmative(transcript)
        confirm_no = _is_negative(transcript)
        end_call_intent = _wants_to_end(transcript)
        schedule_pending = bool(session.meta.get("schedule_pending"))
        schedule_confirmed = bool(session.meta.get("schedule_confirmed"))

        appliance_done = bool(
            session.pending_appliance_type and session.pending_appliance_type != "appliance"
        )
        issue_done = bool(session.symptom_summary or session.symptom_category)
        troubleshooting_done = session.meta.get("troubleshoot_steps", 0) >= MIN_TROUBLESHOOT_STEPS or _is_issue_resolved(
            transcript
        )
        booking_details_done = _booking_details_done(session)
        booking_confirmed = session.meta.get("booking_phase") == "BOOKED"
        booking_phase = session.meta.get("booking_phase") or "NONE"
        booking_intent_effective = booking_intent or bool(session.meta.get("booking_intent"))
        allowed = _build_allowed_actions(
            appliance_done=appliance_done,
            issue_done=issue_done,
            troubleshooting_done=troubleshooting_done,
            booking_details_done=booking_details_done,
            booking_phase=booking_phase,
            booking_confirmed=booking_confirmed,
            booking_intent=booking_intent_effective,
            correction_intent=correction_intent,
            schedule_pending=schedule_pending,
            schedule_confirmed=schedule_confirmed,
            end_call_intent=end_call_intent,
        )
        ranked = _rank_actions(
            allowed_actions=allowed,
            booking_intent=booking_intent,
            troubleshoot_intent=troubleshoot_intent,
            provide_info_intent=provide_info_intent,
            booking_phase=booking_phase,
            last_slot_requested=session.meta.get("last_slot_requested"),
            last_agent=_last_agent_message(session),
            schedule_pending=schedule_pending,
        )
        if not ranked:
            ranked = ["APPLIANCE_IDENTIFICATION"]
        recommended = ranked[0]

        return PolicyContext(
            booking_intent=booking_intent,
            troubleshoot_intent=troubleshoot_intent,
            provide_info_intent=provide_info_intent,
            confirm_yes=confirm_yes,
            confirm_no=confirm_no,
            end_call_intent=end_call_intent,
            correction_intent=correction_intent,
            schedule_pending=schedule_pending,
            schedule_confirmed=schedule_confirmed,
            appliance_done=appliance_done,
            issue_done=issue_done,
            troubleshooting_done=troubleshooting_done,
            booking_details_done=booking_details_done,
            booking_confirmed=booking_confirmed,
            booking_phase=booking_phase,
            allowed_actions=allowed,
            recommended_action=recommended,
            ranked_actions=ranked,
        )

    def allowed_actions(self, ctx: PolicyContext) -> list[str]:
        return ctx.allowed_actions

    def recommended_action(self, ctx: PolicyContext) -> str:
        return ctx.recommended_action

    def coerce_action(
        self,
        session: VoiceSessionRecord,
        transcript: str,
        proposed_action: str,
        proposed_text: Optional[str],
        ctx: PolicyContext,
    ) -> tuple[str, str, str]:
        if proposed_action not in ctx.allowed_actions:
            return ctx.recommended_action, _default_prompt_for_action(ctx.recommended_action, session), "not_allowed"
        if proposed_action == "BOOKING_CONFIRMATION" and not session.pending_booking_option:
            fallback_action = "BOOKING_DETAILS" if "BOOKING_DETAILS" in ctx.allowed_actions else ctx.recommended_action
            return (
                fallback_action,
                _default_prompt_for_action(fallback_action, session),
                "missing_offer",
            )
        if not proposed_text:
            return proposed_action, _default_prompt_for_action(proposed_action, session), "empty_text"
        return proposed_action, proposed_text, "ok"


def _build_allowed_actions(
    appliance_done: bool,
    issue_done: bool,
    troubleshooting_done: bool,
    booking_details_done: bool,
    booking_phase: str,
    booking_confirmed: bool,
    booking_intent: bool,
    correction_intent: bool,
    schedule_pending: bool,
    schedule_confirmed: bool,
    end_call_intent: bool,
) -> list[str]:
    if booking_confirmed or booking_phase == "BOOKED":
        return ["END_CALL"]
    if not appliance_done:
        return ["APPLIANCE_IDENTIFICATION"]
    allowed: list[str] = []
    if not issue_done:
        allowed.append("ISSUE_IDENTIFICATION")
    if not troubleshooting_done and booking_phase in {"NONE", None} and not schedule_pending:
        allowed.append("TROUBLESHOOTING_STEPS")
    if schedule_pending:
        allowed.append("SCHEDULE_OFFER")
    elif troubleshooting_done and not booking_intent and booking_phase in {"NONE", None}:
        allowed.append("SCHEDULE_OFFER")
    if (booking_intent or schedule_confirmed or booking_phase in {"COLLECTING", "OFFERED"}) and (
        not booking_details_done or correction_intent or booking_phase == "COLLECTING"
    ):
        allowed.append("BOOKING_DETAILS")
    if booking_details_done and booking_phase == "OFFERED":
        allowed.append("BOOKING_CONFIRMATION")
    if booking_confirmed or end_call_intent:
        allowed.append("END_CALL")
    if not allowed:
        return ["SCHEDULE_OFFER"] if troubleshooting_done else ["ISSUE_IDENTIFICATION"]
    return allowed


def _rank_actions(
    allowed_actions: list[str],
    booking_intent: bool,
    troubleshoot_intent: bool,
    provide_info_intent: bool,
    booking_phase: str,
    last_slot_requested: Optional[str],
    last_agent: Optional[str],
    schedule_pending: bool,
) -> list[str]:
    scores = {action: 0 for action in allowed_actions}
    if schedule_pending and "SCHEDULE_OFFER" in scores:
        scores["SCHEDULE_OFFER"] += 1000
    if booking_phase == "COLLECTING" and "BOOKING_DETAILS" in scores:
        scores["BOOKING_DETAILS"] += 900
    if booking_phase == "OFFERED" and "BOOKING_CONFIRMATION" in scores:
        scores["BOOKING_CONFIRMATION"] += 900
    if booking_intent and "BOOKING_DETAILS" in scores:
        scores["BOOKING_DETAILS"] += 100
    if troubleshoot_intent and "TROUBLESHOOTING_STEPS" in scores:
        scores["TROUBLESHOOTING_STEPS"] += 100
        if "SCHEDULE_OFFER" in scores:
            scores["SCHEDULE_OFFER"] -= 50
    if provide_info_intent and last_slot_requested and "BOOKING_DETAILS" in scores:
        scores["BOOKING_DETAILS"] += 120
    if "SCHEDULE_OFFER" in scores:
        scores["SCHEDULE_OFFER"] += 150
    if schedule_pending and "SCHEDULE_OFFER" in scores:
        scores["SCHEDULE_OFFER"] += 200
    if booking_phase in {"COLLECTING", "OFFERED"}:
        if "BOOKING_DETAILS" in scores:
            scores["BOOKING_DETAILS"] += 200
        if "BOOKING_CONFIRMATION" in scores:
            scores["BOOKING_CONFIRMATION"] += 200
        if "TROUBLESHOOTING_STEPS" in scores:
            scores["TROUBLESHOOTING_STEPS"] -= 200
    if last_agent:
        for action in scores:
            if action.replace("_", " ").lower() in last_agent.lower():
                scores[action] -= 50
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    return [action for action, _ in ranked]


def _default_prompt_for_action(action: str, session: VoiceSessionRecord) -> str:
    if action == "APPLIANCE_IDENTIFICATION":
        return "What appliance are you having trouble with?"
    if action == "ISSUE_IDENTIFICATION":
        appliance = session.pending_appliance_type or "appliance"
        return f"What issue are you experiencing with your {appliance}?"
    if action == "TROUBLESHOOTING_STEPS":
        appliance = session.pending_appliance_type or "appliance"
        return f"Let’s try a quick check for your {appliance}."
    if action == "SCHEDULE_OFFER":
        return "Would you like me to schedule a technician visit?"
    if action == "BOOKING_DETAILS":
        return "I can help schedule a technician visit. What is your name?"
    if action == "BOOKING_CONFIRMATION":
        return "Would you like me to proceed with this appointment?"
    if action == "END_CALL":
        return "Thanks for calling. Goodbye."
    return "How can I help you today?"


def _has_booking_intent(text: str) -> bool:
    lower = text.lower()
    return any(
        token in lower
        for token in (
            "book",
            "schedule",
            "appointment",
            "technician",
            "send someone",
            "come out",
            "repair visit",
        )
    )


def _has_troubleshoot_intent(text: str) -> bool:
    lower = text.lower()
    return any(token in lower for token in ("fix", "troubleshoot", "try", "what can i do", "what should i do"))


def _has_correction_intent(text: str) -> bool:
    lower = text.lower()
    return any(
        token in lower
        for token in (
            "actually",
            "sorry",
            "i mean",
            "not a",
            "no it's",
            "its not",
            "it is not",
            "change",
            "update",
            "wrong",
        )
    )


def _has_provide_info_intent(session: VoiceSessionRecord, text: str) -> bool:
    if session.meta.get("last_slot_requested"):
        return True
    if parse_phone(text) or parse_zip(text) or parse_time_window(text):
        return True
    name = _extract_name(text, allow_single_word=True)
    return name is not None


def _is_issue_resolved(text: str) -> bool:
    lower = text.lower()
    return any(
        token in lower
        for token in (
            "fixed",
            "resolved",
            "working now",
            "it works now",
            "all good now",
            "never mind",
        )
    )


def _is_affirmative(text: str) -> bool:
    lower = text.strip().lower()
    return any(
        token in lower
        for token in (
            "yes",
            "ys",
            "yeah",
            "yep",
            "sure",
            "okay",
            "ok",
            "please do",
            "go ahead",
            "proceed",
            "book",
            "schedule",
            "appointment",
        )
    )


def _is_negative(text: str) -> bool:
    lower = text.strip().lower()
    return lower in {"no", "nope", "nah"} or "not" in lower or "don't" in lower or "do not" in lower


def _wants_to_end(text: str) -> bool:
    lower = text.lower()
    return (
        "goodbye" in lower
        or "bye" in lower
        or "hang up" in lower
        or "hang the call" in lower
        or "end the call" in lower
    )


def _last_agent_message(session: VoiceSessionRecord) -> Optional[str]:
    for turn in reversed(session.turns):
        if turn.get("role") == "agent" and turn.get("text"):
            return str(turn["text"])
    return None
