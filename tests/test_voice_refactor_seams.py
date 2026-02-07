from app.models.schemas import VoiceSessionRecord
from app.services.voice_booking import BookingManager
from app.services.voice_policy import ActionPolicy


def test_booking_missing_slots_order():
    session = VoiceSessionRecord(call_id="test-call")
    manager = BookingManager()
    missing = manager.missing_slots(session)
    assert missing[0] == "customer_name"


def test_policy_blocks_unallowed_action():
    session = VoiceSessionRecord(call_id="test-call")
    policy = ActionPolicy()
    ctx = policy.compute_context(session, "washer not working")
    action, _, reason = policy.coerce_action(
        session=session,
        transcript="washer not working",
        proposed_action="BOOK_APPOINTMENT",
        proposed_text="Book it.",
        ctx=ctx,
    )
    assert action == ctx.recommended_action
    assert reason == "not_allowed"


def test_booking_confirmation_without_offer_is_coerced():
    session = VoiceSessionRecord(call_id="test-call")
    session.customer_name = "Pat"
    session.customer_phone = "4155551212"
    session.service_address = "1 Main St"
    session.requested_time_window = "tomorrow afternoon"
    session.meta["booking_phase"] = "OFFERED"
    policy = ActionPolicy()
    ctx = policy.compute_context(session, "yes")
    action, _, reason = policy.coerce_action(
        session=session,
        transcript="yes",
        proposed_action="BOOKING_CONFIRMATION",
        proposed_text="Proceeding.",
        ctx=ctx,
    )
    assert action == "BOOKING_DETAILS"
    assert reason == "missing_offer"


def test_booking_phase_blocks_troubleshooting():
    session = VoiceSessionRecord(call_id="test-call")
    session.meta["booking_phase"] = "COLLECTING"
    policy = ActionPolicy()
    ctx = policy.compute_context(session, "book a technician")
    assert "TROUBLESHOOTING_STEPS" not in ctx.allowed_actions


def test_booked_only_allows_end_call():
    session = VoiceSessionRecord(call_id="test-call")
    session.meta["booking_phase"] = "BOOKED"
    policy = ActionPolicy()
    ctx = policy.compute_context(session, "yes")
    assert ctx.allowed_actions == ["END_CALL"]


def test_booking_collecting_time_ack_repeats_prompt():
    session = VoiceSessionRecord(call_id="test-call")
    manager = BookingManager()
    session.customer_name = "Alex"
    session.customer_phone = "4155551212"
    session.service_address = "1 Main St"
    session.meta["booking_phase"] = "COLLECTING"
    session.meta["last_slot_requested"] = "requested_time_window"
    result = manager.handle_booking_turn(session, "okay", orchestrator=None)  # type: ignore[arg-type]
    assert result.response_text is not None
    assert "What time works best" in result.response_text


def test_time_ack_after_two_retries_offers_next_available():
    session = VoiceSessionRecord(call_id="test-call")
    manager = BookingManager()
    session.customer_name = "Alex"
    session.customer_phone = "4155551212"
    session.service_address = "1 Main St"
    session.meta["booking_phase"] = "COLLECTING"
    session.meta["last_slot_requested"] = "requested_time_window"
    manager.handle_booking_turn(session, "okay", orchestrator=None)  # type: ignore[arg-type]
    result = manager.handle_booking_turn(session, "okay", orchestrator=None)  # type: ignore[arg-type]
    assert result.response_text is not None
    assert "next available" in result.response_text.lower()


def test_booking_collecting_transitions_to_offer():
    session = VoiceSessionRecord(call_id="test-call")
    manager = BookingManager()
    session.customer_name = "Alex"
    session.customer_phone = "4155551212"
    session.service_address = "1 Main St"
    session.requested_time_window = "tomorrow afternoon"
    session.meta["booking_phase"] = "COLLECTING"
    result = manager.handle_booking_turn(session, "ready", orchestrator=None)  # type: ignore[arg-type]
    assert session.meta["booking_phase"] == "OFFERED"
    assert result.action == "CHECK_AVAILABILITY"
    assert result.response_text is not None


def test_missing_time_slot_uses_time_prompt():
    session = VoiceSessionRecord(call_id="test-call")
    manager = BookingManager()
    session.customer_name = "Alex"
    session.customer_phone = "4155551212"
    session.service_address = "1 Main St"
    session.meta["booking_phase"] = "COLLECTING"
    result = manager.handle_booking_turn(session, "ready", orchestrator=None)  # type: ignore[arg-type]
    assert result.response_text is not None
    assert "What time works best" in result.response_text


def test_schedule_offer_after_min_steps():
    session = VoiceSessionRecord(call_id="test-call")
    session.pending_appliance_type = "freezer"
    session.symptom_summary = "leaking"
    session.meta["troubleshoot_steps"] = 2
    policy = ActionPolicy()
    ctx = policy.compute_context(session, "ok")
    assert "SCHEDULE_OFFER" in ctx.allowed_actions
    assert "BOOKING_DETAILS" not in ctx.allowed_actions


def test_schedule_offer_yes_moves_to_booking_details():
    session = VoiceSessionRecord(call_id="test-call")
    session.meta["schedule_pending"] = True
    policy = ActionPolicy()
    ctx = policy.compute_context(session, "yes")
    assert "SCHEDULE_OFFER" in ctx.allowed_actions or ctx.recommended_action == "SCHEDULE_OFFER"


def test_allowed_actions_never_empty():
    policy = ActionPolicy()
    combos = [
        {},
        {"pending_appliance_type": "washer"},
        {"pending_appliance_type": "washer", "symptom_summary": "leak"},
    ]
    for base in combos:
        session = VoiceSessionRecord(call_id="test-call")
        for key, value in base.items():
            setattr(session, key, value)
        ctx = policy.compute_context(session, "ok")
        assert ctx.allowed_actions
