from app.models.schemas import CaseState, VoiceInboundRequest, VoiceUtteranceRequest
from app.repositories.in_memory import InMemoryRepository
from app.services.orchestrator import OrchestratorService
from app.services.voice_agent import VoiceAgentService
from app.voice.in_memory import InMemoryVoiceSessionStore


class StubRewriter:
    def rewrite(
        self,
        fallback_text: str,
        user_text: str,
        case_state: str,
        case_id: str,
        recent_turns=None,
        context=None,
    ) -> str:
        return f"GPT:{fallback_text}"


class RaisingRewriter:
    def rewrite(
        self,
        fallback_text: str,
        user_text: str,
        case_state: str,
        case_id: str,
        recent_turns=None,
        context=None,
    ) -> str:
        raise RuntimeError("LLM unavailable")


class DecisionRewriter:
    def __init__(self, action: str) -> None:
        self.action = action

    def rewrite(
        self,
        fallback_text: str,
        user_text: str,
        case_state: str,
        case_id: str,
        recent_turns=None,
        context=None,
    ) -> str:
        return fallback_text

    def decide_next_action(self, transcript, session_state, available_tools):
        return {
            "thought": "test",
            "slot_updates": {},
            "next_action": self.action,
            "assistant_text": "test-response",
        }

def _service(rewriter=None):
    repo = InMemoryRepository()
    service = VoiceAgentService(
        store=InMemoryVoiceSessionStore(),
        orchestrator=OrchestratorService(repo),
        response_rewriter=rewriter,
    )
    return service, repo


def test_voice_agent_uses_llm_rewriter_when_configured() -> None:
    agent, _ = _service(rewriter=StubRewriter())

    agent.start_call(payload=VoiceInboundRequest(call_id="call-llm-1"))
    first = agent.handle_utterance(
        "call-llm-1",
        VoiceUtteranceRequest(transcript="My washer is not draining", is_final=True),
    )
    assert "safe check" in first.text.lower()
    reply = agent.handle_utterance(
        "call-llm-1",
        VoiceUtteranceRequest(transcript="It is still not working", is_final=True),
    )

    assert "schedule a technician" in reply.text.lower()


def test_voice_agent_falls_back_when_llm_rewriter_fails() -> None:
    agent, _ = _service(rewriter=RaisingRewriter())

    agent.start_call(payload=VoiceInboundRequest(call_id="call-llm-2"))
    reply = agent.handle_utterance(
        "call-llm-2",
        VoiceUtteranceRequest(transcript="My dryer is not heating", is_final=True),
    )

    assert "safe check" in reply.text.lower()


def test_voice_agent_repeat_control_reuses_last_agent_message() -> None:
    agent, _ = _service()
    agent.start_call(payload=VoiceInboundRequest(call_id="call-repeat-1"))
    first = agent.handle_utterance(
        "call-repeat-1",
        VoiceUtteranceRequest(transcript="My washer is not draining", is_final=True),
    )
    repeated = agent.handle_utterance(
        "call-repeat-1",
        VoiceUtteranceRequest(transcript="Can you repeat that?", is_final=True),
    )
    assert repeated.text == first.text


def test_generic_issue_does_not_create_case() -> None:
    agent, _ = _service()
    agent.start_call(payload=VoiceInboundRequest(call_id="call-no-case-1"))
    reply = agent.handle_utterance(
        "call-no-case-1",
        VoiceUtteranceRequest(transcript="My fridge is not working", is_final=True),
    )
    assert reply.case_id is None


def test_voice_agent_booking_confirmation_marks_case_booked() -> None:
    agent, repo = _service()
    agent.start_call(payload=VoiceInboundRequest(call_id="call-book-1"))
    first = agent.handle_utterance(
        "call-book-1",
        VoiceUtteranceRequest(
            transcript="My name is Prateek and my front load washer has error code E21 on LED display",
            is_final=True,
        ),
    )
    assert first.case_id is None

    created = agent.handle_utterance(
        "call-book-1",
        VoiceUtteranceRequest(transcript="Still not working, send technician", is_final=True),
    )
    assert created.case_id is not None
    case = repo.get_case(created.case_id)
    assert case is not None
    assert case.appliance_subtype == "front_load"
    assert case.control_type == "button_led"
    assert case.has_display is True
    case.state = CaseState.READY_TO_BOOK
    repo.update_case(case)

    prompt = agent.handle_utterance(
        "call-book-1",
        VoiceUtteranceRequest(transcript="book appointment", is_final=True),
    )
    assert "name" in prompt.text.lower()

    prompt = agent.handle_utterance(
        "call-book-1",
        VoiceUtteranceRequest(transcript="My name is Prateek", is_final=True),
    )
    assert "phone" in prompt.text.lower()

    prompt = agent.handle_utterance(
        "call-book-1",
        VoiceUtteranceRequest(transcript="My number is 888-999-2299", is_final=True),
    )
    assert "address" in prompt.text.lower() or "zip" in prompt.text.lower()

    prompt = agent.handle_utterance(
        "call-book-1",
        VoiceUtteranceRequest(transcript="Address is 1 main st", is_final=True),
    )
    assert "time" in prompt.text.lower()

    prompt = agent.handle_utterance(
        "call-book-1",
        VoiceUtteranceRequest(transcript="tomorrow afternoon", is_final=True),
    )
    assert "should i proceed" in prompt.text.lower() or "book technician" in prompt.text.lower()

    booked = agent.handle_utterance(
        "call-book-1",
        VoiceUtteranceRequest(transcript="yes please", is_final=True),
    )
    assert booked.case_state == CaseState.BOOKED


def test_llm_action_outside_allowed_falls_back_to_booking_details() -> None:
    agent, _ = _service(rewriter=DecisionRewriter("BOOKING_CONFIRMATION"))
    agent.start_call(payload=VoiceInboundRequest(call_id="call-allowed-1"))
    session = agent.store.get("call-allowed-1")
    assert session is not None
    session.meta["booking_intent"] = True
    session.meta["booking_phase"] = "COLLECTING"
    session.customer_name = "Alex"
    agent.store.save(session)

    reply = agent.handle_utterance(
        "call-allowed-1",
        VoiceUtteranceRequest(transcript="okay", is_final=True),
    )
    assert "phone" in reply.text.lower()


def test_booking_phase_booked_ends_session() -> None:
    agent, _ = _service()
    agent.start_call(payload=VoiceInboundRequest(call_id="call-booked-1"))
    session = agent.store.get("call-booked-1")
    assert session is not None
    session.meta["booking_phase"] = "BOOKED"
    agent.store.save(session)

    reply = agent.handle_utterance(
        "call-booked-1",
        VoiceUtteranceRequest(transcript="yes", is_final=True),
    )
    assert reply.end_call is True


def test_booking_keywords_prompt_phone_first() -> None:
    agent, _ = _service()
    agent.start_call(payload=VoiceInboundRequest(call_id="call-book-intent-1"))
    reply = agent.handle_utterance(
        "call-book-intent-1",
        VoiceUtteranceRequest(transcript="I want to book a technician visit", is_final=True),
    )
    assert "name" in reply.text.lower()


def test_booking_details_prompts_for_location() -> None:
    agent, _ = _service(rewriter=DecisionRewriter("BOOKING_CONFIRMATION"))
    agent.start_call(payload=VoiceInboundRequest(call_id="call-location-1"))
    session = agent.store.get("call-location-1")
    assert session is not None
    session.meta["booking_intent"] = True
    session.meta["booking_phase"] = "COLLECTING"
    session.customer_name = "Alex"
    session.customer_phone = "8889992299"
    agent.store.save(session)
    reply = agent.handle_utterance(
        "call-location-1",
        VoiceUtteranceRequest(transcript="ok", is_final=True),
    )
    assert "address" in reply.text.lower() or "zip" in reply.text.lower()


def test_use_this_number_prefills_phone() -> None:
    agent, _ = _service()
    agent.start_call(payload=VoiceInboundRequest(call_id="call-phone-1", from_number="+1 (212) 555-1212"))
    session = agent.store.get("call-phone-1")
    assert session is not None
    session.meta["last_slot_requested"] = "customer_phone"
    agent.store.save(session)
    agent.handle_utterance(
        "call-phone-1",
        VoiceUtteranceRequest(transcript="use this number", is_final=True),
    )
    session = agent.store.get("call-phone-1")
    assert session is not None
    assert session.customer_phone == "2125551212"


def test_booking_intent_prefers_booking_details_over_troubleshooting() -> None:
    agent, _ = _service()
    agent.start_call(payload=VoiceInboundRequest(call_id="call-book-intent-2"))
    reply = agent.handle_utterance(
        "call-book-intent-2",
        VoiceUtteranceRequest(transcript="I need to book a technician for my washer", is_final=True),
    )
    assert "name" in reply.text.lower()


def test_booking_phase_blocks_troubleshooting() -> None:
    agent, _ = _service()
    agent.start_call(payload=VoiceInboundRequest(call_id="call-book-phase-1"))
    session = agent.store.get("call-book-phase-1")
    assert session is not None
    session.meta["booking_phase"] = "COLLECTING"
    session.meta["booking_intent"] = True
    session.pending_appliance_type = "washer"
    session.symptom_summary = "not draining"
    agent.store.save(session)
    reply = agent.handle_utterance(
        "call-book-phase-1",
        VoiceUtteranceRequest(transcript="okay", is_final=True),
    )
    assert "phone" in reply.text.lower() or "name" in reply.text.lower()
