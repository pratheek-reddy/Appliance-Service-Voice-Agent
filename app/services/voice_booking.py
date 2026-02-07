from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional
from uuid import uuid4

from app.models.schemas import AvailabilityOption, AvailabilityRequest, ToolCallMetadata, VoiceSessionRecord, VoiceSessionStatus
from app.services.orchestrator import OrchestratorService
from app.services.voice_profile import parse_email, parse_phone, parse_time_window, parse_zip


@dataclass
class BookingResult:
    action: Optional[str] = None
    response_text: Optional[str] = None
    end_call: bool = False


class BookingManager:
    def update_slots(self, session: VoiceSessionRecord, transcript: str) -> None:
        if session.meta.get("last_slot_requested"):
            _update_requested_booking_slot(session, transcript)

    def missing_slots(self, session: VoiceSessionRecord) -> list[str]:
        return _missing_booking_slots(session)

    def next_prompt_for_missing(self, slot: str) -> str:
        return _booking_slot_prompt(slot)

    def handle_booking_turn(
        self,
        session: VoiceSessionRecord,
        transcript: str,
        orchestrator: OrchestratorService,
    ) -> BookingResult:
        booking_phase = session.meta.get("booking_phase") or "NONE"
        booking_intent = bool(session.meta.get("booking_intent"))

        if booking_phase in {"NONE", None} and not session.pending_booking_option:
            session.meta["booking_phase"] = "COLLECTING"
            booking_phase = "COLLECTING"

        confirm_yes = _is_affirmative(transcript)
        confirm_no = _is_negative(transcript)

        if booking_phase in {"NONE", None, "COLLECTING"} or booking_intent:
            session.meta["booking_phase"] = "COLLECTING"
            missing = _missing_booking_slots(session)
            if missing:
                slot = missing[0]
                session.meta["last_slot_requested"] = slot
                if slot == "requested_time_window":
                    response = _handle_time_window_ack(session, transcript)
                    if response:
                        return BookingResult(action="BOOKING_DETAILS", response_text=response)
                    if session.meta.get("time_window_needs_part"):
                        session.meta["time_window_needs_part"] = False
                        return BookingResult(
                            action="BOOKING_DETAILS",
                            response_text="Got it. What part of the day works best—morning, afternoon, or evening?",
                        )
                return BookingResult(
                    action="BOOKING_DETAILS",
                    response_text=_booking_slot_prompt(slot),
                )
            if _booking_details_done(session):
                session.meta["booking_phase"] = "OFFERED"
                return BookingResult(
                    action="CHECK_AVAILABILITY",
                    response_text="Thanks — I’ll check technician availability now.",
                )
            return BookingResult()

        if booking_phase == "OFFERED" or session.pending_booking_option:
            if (
                session.caller_zip_code
                and hasattr(orchestrator.repo, "has_service_area")
                and not orchestrator.repo.has_service_area(session.caller_zip_code)
            ):
                session.meta["booking_phase"] = "BOOKED"
                session.status = VoiceSessionStatus.ENDED
                return BookingResult(
                    action="END_CALL",
                    response_text=(
                        f"Sorry, we don’t currently service ZIP code {session.caller_zip_code}. "
                        "Please call back if you need service in a different area."
                    ),
                    end_call=True,
                )

            if not session.pending_booking_option:
                if not session.case_id:
                    return BookingResult(action="BOOKING_DETAILS")
                offer_text = _fetch_and_offer_slot(session, session.case_id, orchestrator)
                return BookingResult(action="BOOKING_CONFIRMATION", response_text=offer_text)
            if confirm_no:
                session.pending_booking_option = None
                session.meta["booking_option_index"] = session.meta.get("booking_option_index", 0) + 1
                if not session.case_id:
                    return BookingResult(action="BOOKING_DETAILS")
                offer_text = _fetch_and_offer_slot(session, session.case_id, orchestrator)
                return BookingResult(action="BOOKING_CONFIRMATION", response_text=offer_text)
            if not confirm_yes:
                offer = _format_booking_offer(
                    AvailabilityOption(**session.pending_booking_option),
                    session.requested_time_window,
                )
                return BookingResult(action="BOOKING_CONFIRMATION", response_text=offer)
            if not session.case_id:
                return BookingResult(action="BOOKING_DETAILS")
            booked = orchestrator.book_appointment(session.case_id, session.pending_booking_option)
            session.pending_booking_option = None
            session.meta["booking_phase"] = "BOOKED"
            session.status = VoiceSessionStatus.ENDED
            confirmation = "Your appointment is confirmed. Thanks for calling."
            return BookingResult(action="END_CALL", response_text=confirmation, end_call=True)

        return BookingResult()


def _update_booking_slots(session: VoiceSessionRecord, text: str) -> None:
    stripped = text.strip()
    if not stripped:
        return
    lower = stripped.lower()

    if not session.customer_name:
        name = _extract_name(stripped, allow_single_word=False)
        if name:
            session.customer_name = name

    if not session.customer_phone:
        phone_value = parse_phone(stripped)
        if phone_value:
            digits = re.sub(r"\D", "", phone_value)
            if len(digits) >= 10:
                session.customer_phone = digits[-10:]

    if not session.customer_email:
        email_value = parse_email(stripped)
        if email_value:
            session.customer_email = email_value

    if not session.service_address:
        address_match = re.search(
            r"\b(?:address is|address|at)\s+([a-z0-9\s,.\-#]{8,120})",
            lower,
        )
        if address_match:
            session.service_address = address_match.group(1).strip(" ,.")

    if not session.requested_time_window:
        requested = parse_time_window(lower)
        if requested and not _is_incomplete_time_window(requested):
            session.requested_time_window = requested

    if not session.caller_zip_code:
        zip_value = parse_zip(stripped)
        if zip_value:
            session.caller_zip_code = zip_value


def _update_requested_booking_slot(session: VoiceSessionRecord, text: str) -> None:
    slot = session.meta.get("last_slot_requested")
    if not slot:
        return
    stripped = text.strip()
    if not stripped:
        return
    updated = False
    lower = stripped.lower()

    if slot == "customer_name" and not session.customer_name:
        name = _extract_name(stripped, allow_single_word=True)
        if name:
            session.customer_name = name
            updated = True
    elif slot == "customer_phone" and not session.customer_phone:
        if _wants_use_this_number(stripped) and session.from_number:
            phone_value = parse_phone(session.from_number)
            if phone_value:
                session.customer_phone = phone_value
                updated = True
        if not updated:
            phone_value = parse_phone(stripped)
            if phone_value and len(re.sub(r"\D", "", phone_value)) >= 10:
                session.customer_phone = phone_value[-10:]
                updated = True
    elif slot == "service_location" and not (session.service_address or session.caller_zip_code):
        zip_value = parse_zip(stripped)
        if zip_value:
            session.caller_zip_code = zip_value
            updated = True
        else:
            address_match = re.search(
                r"\b(?:address is|address|at)\s+([a-z0-9\s,.\-#]{8,120})",
                lower,
            )
            if address_match:
                session.service_address = address_match.group(1).strip(" ,.")
                updated = True
    elif slot == "requested_time_window" and not session.requested_time_window:
        if session.meta.get("time_window_offer_next_available") and _is_simple_ack(stripped):
            session.requested_time_window = "next available"
            session.meta["last_slot_requested"] = None
            session.meta["time_window_offer_next_available"] = False
            updated = True
        if updated:
            return
        if _wants_available_slots(stripped):
            session.requested_time_window = "anytime"
            updated = True
        else:
            requested = parse_time_window(lower)
            if requested and not _is_incomplete_time_window(requested):
                session.requested_time_window = requested
                updated = True
            else:
                if _looks_like_date_only(lower):
                    session.meta["time_window_needs_part"] = True
                else:
                    session.meta["time_window_needs_part"] = True

    if updated:
        session.meta["last_slot_requested"] = None


def _missing_booking_slots(session: VoiceSessionRecord) -> list[str]:
    missing: list[str] = []
    if not session.customer_name:
        missing.append("customer_name")
    if not session.customer_phone:
        missing.append("customer_phone")
    if not (session.service_address or session.caller_zip_code):
        missing.append("service_location")
    if not session.requested_time_window:
        missing.append("requested_time_window")
    return missing


def _booking_slot_prompt(slot_name: str) -> str:
    prompts = {
        "customer_name": "Before we book, may I have your name?",
        "customer_phone": "Please say a 10-digit phone number.",
        "service_location": "Please share the service address or ZIP code for the visit.",
        "requested_time_window": "What time works best? You can say tomorrow morning, afternoon, evening, or next available.",
    }
    return prompts.get(slot_name, "Could you share that booking detail so I can proceed?")


def _is_incomplete_time_window(window: str) -> bool:
    return window in {"today", "tomorrow", "weekend", "next week"}


def _wants_use_this_number(text: str) -> bool:
    lower = text.lower()
    return any(
        phrase in lower
        for phrase in (
            "use this number",
            "use that number",
            "this number",
            "calling from",
        )
    )


def _wants_available_slots(text: str) -> bool:
    lower = text.lower()
    return any(
        phrase in lower
        for phrase in (
            "available slots",
            "availability",
            "what slots",
            "next available",
            "earliest slot",
        )
    )


def _handle_time_window_ack(session: VoiceSessionRecord, text: str) -> Optional[str]:
    if session.meta.get("last_slot_requested") != "requested_time_window":
        return None
    if not _is_simple_ack(text):
        return None
    count = session.meta.get("time_prompt_retries", 0) + 1
    session.meta["time_prompt_retries"] = count
    if count >= 2:
        session.meta["time_window_offer_next_available"] = True
        return "Should I use next available?"
    return "What time works best? You can say tomorrow morning, afternoon, evening, or next available."


def _is_simple_ack(text: str) -> bool:
    lower = text.strip().lower()
    return lower in {"ok", "okay", "yes", "sure", "yep", "yeah"}


def _looks_like_date_only(text: str) -> bool:
    return bool(re.search(r"\b\d{1,2}[/-]\d{1,2}\b", text))


def _wants_next_option(text: str) -> bool:
    lower = text.lower()
    return any(
        phrase in lower
        for phrase in (
            "next option",
            "another option",
            "next one",
            "another one",
            "different time",
            "different option",
            "next slot",
        )
    ) or _is_negative(text)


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


def _booking_details_done(session: VoiceSessionRecord) -> bool:
    if not session.customer_name:
        return False
    if not session.customer_phone or len(re.sub(r"\D", "", session.customer_phone)) < 10:
        return False
    if not (session.service_address or session.caller_zip_code):
        return False
    if not session.requested_time_window or _is_incomplete_time_window(session.requested_time_window):
        return False
    return True


def _format_booking_offer(option: AvailabilityOption, window: Optional[str]) -> str:
    tech_label = option.technician_name or option.technician_id
    if option.start_time:
        start = option.start_time.strftime("%A %I:%M %p")
        return f"I can book technician {tech_label} for {start}. Should I proceed?"
    if window:
        return f"I can book technician {tech_label} for {window}. Should I proceed?"
    return f"I can book technician {tech_label} with an ETA of {option.eta_minutes} minutes. Should I proceed?"


def _fetch_and_offer_slot(
    session: VoiceSessionRecord,
    case_id: str,
    orchestrator: OrchestratorService,
) -> str:
    availability = orchestrator.fetch_availability(
        case_id=case_id,
        payload=AvailabilityRequest(
            tool=ToolCallMetadata(
                tool_name="availability_fetch",
                idempotency_key=f"voice-{uuid4()}",
                attempt=1,
            )
        ),
    )
    if not availability.options:
        return "I could not find an available slot yet. Do you have another time that works?"
    options_payload = [opt.model_dump(mode="json") for opt in availability.options]
    session.meta["booking_options"] = options_payload
    index = session.meta.get("booking_option_index", 0)
    if index >= len(options_payload):
        session.pending_booking_option = None
        return "I don't see any other available slots right now. Do you have another time that works?"
    best_payload = options_payload[index]
    best = AvailabilityOption(**best_payload)
    window = session.requested_time_window
    option_payload = best.model_dump(mode="json")
    if window:
        option_payload["requested_window"] = window
    session.pending_booking_option = option_payload
    session.meta["booking_phase"] = "OFFERED"
    return _format_booking_offer(best, window)


def _extract_name(text: str, allow_single_word: bool) -> Optional[str]:
    normalized = text.strip()
    if not normalized:
        return None

    clean = re.sub(r"[^\w\s'\-]", " ", normalized).strip()
    patterns = [
        r"\bmy name is\s+([a-zA-Z][a-zA-Z'\-]{1,30}(?:\s+[a-zA-Z][a-zA-Z'\-]{1,30}){0,2})\b",
        r"\bthis is\s+([a-zA-Z][a-zA-Z'\-]{1,30}(?:\s+[a-zA-Z][a-zA-Z'\-]{1,30}){0,2})\b",
        r"\bi am\s+([a-zA-Z][a-zA-Z'\-]{1,30}(?:\s+[a-zA-Z][a-zA-Z'\-]{1,30}){0,2})\b",
        r"\bi'm\s+([a-zA-Z][a-zA-Z'\-]{1,30}(?:\s+[a-zA-Z][a-zA-Z'\-]{1,30}){0,2})\b",
    ]
    lowered = clean.lower()
    for pattern in patterns:
        match = re.search(pattern, lowered)
        if match:
            return _normalize_name(match.group(1))

    if allow_single_word:
        lower_clean = clean.lower()
        if lower_clean in {"yes", "no", "ok", "okay", "sure", "yeah", "yep", "nope"}:
            return None
    if allow_single_word and re.fullmatch(
        r"[a-zA-Z][a-zA-Z'\-]{1,30}(?:\s+[a-zA-Z][a-zA-Z'\-]{1,30}){0,2}",
        clean,
    ):
        return _normalize_name(clean)
    return None


def _normalize_name(value: str) -> str:
    words = [w for w in value.strip().split() if w]
    if words and words[-1].lower() == "my":
        words = words[:-1]
    return " ".join(word.title() for word in words[:2])
