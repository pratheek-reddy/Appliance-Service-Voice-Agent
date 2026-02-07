from __future__ import annotations

import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from datetime import datetime, timezone
from typing import Optional

from app.config import settings
from app.models.schemas import (
    CaseCreateRequest,
    CaseState,
    VoiceInboundRequest,
    VoiceReplyResponse,
    VoiceSessionRecord,
    VoiceSessionStatus,
    VoiceUtteranceRequest,
)
from app.services.llm_rewriter import ResponseRewriter
from app.services.orchestrator import OrchestratorService
from app.services.handoff import HandoffService
from app.services.voice_booking import BookingManager
from app.services.voice_controls import ControlRouter
from app.services.voice_policy import ActionPolicy
from app.services.voice_profile import (
    parse_phone,
    parse_zip,
    derive_capabilities,
    extract_profile_rules,
    merge_profile,
    normalize_profile_candidate,
    is_subtype_compatible,
    is_type_compatible_with_current_profile,
)
from app.voice.base import VoiceSessionStore

logger = logging.getLogger("shs_agent.voice_agent")
_REWRITE_TIMEOUT_SECONDS = 2.2
_REWRITE_EXECUTOR = ThreadPoolExecutor(max_workers=8)


class VoiceAgentService:
    def __init__(
        self,
        store: VoiceSessionStore,
        orchestrator: OrchestratorService,
        response_rewriter: Optional[ResponseRewriter] = None,
        handoff_service: Optional[HandoffService] = None,
    ) -> None:
        self.store = store
        self.orchestrator = orchestrator
        self.response_rewriter = response_rewriter
        self.handoff_service = handoff_service
        self.booking = BookingManager()
        self.policy = ActionPolicy()
        self.controls = ControlRouter()

    def start_call(self, payload: VoiceInboundRequest) -> VoiceReplyResponse:
        session = self.store.get(payload.call_id)
        if not session:
            session = VoiceSessionRecord(
                call_id=payload.call_id,
                from_number=payload.from_number,
                to_number=payload.to_number,
            )
            greeting = self._generate_agent_text(
                session=session,
                user_text="",
                case_id=None,
                case_state="NO_CASE",
                directive=(
                    "Greet the caller as SHS service agent and ask how you can assist today."
                ),
                fallback=_welcome_text(),
            )
            session.turns.append({"role": "agent", "text": greeting})
            self.store.save(session)
        latest = _last_agent_message(session) or _welcome_text()
        return VoiceReplyResponse(call_id=session.call_id, text=latest)

    def handle_utterance(
        self, call_id: str, payload: VoiceUtteranceRequest
    ) -> VoiceReplyResponse:
        session = self.store.get(call_id)
        if not session:
            session = VoiceSessionRecord(call_id=call_id)

        if session.status == VoiceSessionStatus.ENDED:
            return VoiceReplyResponse(
                call_id=call_id,
                text="This call session has ended. Please start a new call.",
                end_call=True,
                case_id=session.case_id,
            )
        if session.meta.get("booking_phase") == "BOOKED":
            confirmation = "Your appointment is confirmed. Thanks for calling."
            session.status = VoiceSessionStatus.ENDED
            session.updated_at = datetime.now(timezone.utc)
            session.turns.append({"role": "agent", "text": confirmation})
            self.store.save(session)
            return VoiceReplyResponse(
                call_id=call_id,
                text=confirmation,
                end_call=True,
                case_id=session.case_id,
            )

        session.turns.append(
            {
                "role": "caller",
                "text": payload.transcript,
                "is_final": payload.is_final,
                "confidence": payload.confidence,
            }
        )
        if session.meta.get("schedule_pending"):
            if _is_affirmative(payload.transcript):
                session.meta["schedule_confirmed"] = True
                session.meta["schedule_pending"] = False
                if session.meta.get("booking_phase") in {None, "NONE"}:
                    session.meta["booking_phase"] = "COLLECTING"
            elif _is_negative(payload.transcript):
                session.meta["schedule_pending"] = False
        control = self.controls.detect(session, payload.transcript)
        if control.type != "NONE" and control.response_text:
            if control.type == "END_CALL":
                session.status = VoiceSessionStatus.ENDED
            self.controls.apply(session, control)
            self._record_agent_turn(call_id, session, control.response_text)
            self.store.save(session)
            return VoiceReplyResponse(
                call_id=call_id,
                text=control.response_text,
                end_call=control.type == "END_CALL",
                case_id=session.case_id,
            )

        self._update_conversation_slots(session, payload.transcript)
        self.booking.update_slots(session, payload.transcript)
        ctx = self.policy.compute_context(session, payload.transcript)
        if ctx.booking_intent:
            session.meta["booking_intent"] = True

        if ctx.booking_confirmed:
            confirmation = "Your appointment is confirmed. Thanks for calling."
            session.status = VoiceSessionStatus.ENDED
            self._record_agent_turn(call_id, session, confirmation)
            self.store.save(session)
            return VoiceReplyResponse(
                call_id=call_id,
                text=confirmation,
                end_call=True,
                case_id=session.case_id,
            )

        allowed_actions = self.policy.allowed_actions(ctx)
        ranked_actions = ctx.ranked_actions
        recommended_action = ctx.recommended_action

        decision = self._llm_decide_action(
            session=session,
            transcript=payload.transcript,
            allowed_actions=ranked_actions[:3],
            recommended_action=recommended_action,
            flags={
                "booking_intent": ctx.booking_intent,
                "troubleshoot_intent": ctx.troubleshoot_intent,
                "provide_info_intent": ctx.provide_info_intent,
            },
        )
        if decision:
            self._apply_decision_slot_updates(session, decision.get("slot_updates", {}))
            self._log_agent_decision(call_id, decision)

        proposed_action = decision.get("next_action") if decision else recommended_action
        proposed_text = decision.get("assistant_text") if decision else ""
        action, response_text, firewall_reason = self.policy.coerce_action(
            session=session,
            transcript=payload.transcript,
            proposed_action=proposed_action,
            proposed_text=proposed_text,
            ctx=ctx,
        )
        logger.info(
            json.dumps(
                {
                    "event": "action_firewall",
                    "call_id": call_id,
                    "proposed_action": proposed_action,
                    "final_action": action,
                    "reason": firewall_reason,
                }
            )
        )

        if action == "APPLIANCE_IDENTIFICATION":
            response_text = response_text or "What appliance are you having trouble with?"
            return self._emit_agent_reply(call_id, session, response_text)

        if action == "ISSUE_IDENTIFICATION":
            response_text = response_text or f"What issue are you experiencing with your {session.pending_appliance_type or 'appliance'}?"
            return self._emit_agent_reply(call_id, session, response_text)

        if action == "TROUBLESHOOTING_STEPS":
            session.meta["troubleshoot_steps"] = session.meta.get("troubleshoot_steps", 0) + 1
            return self._emit_agent_reply(call_id, session, response_text)

        if action == "SCHEDULE_OFFER":
            session.meta["schedule_pending"] = True
            response_text = response_text or "Would you like me to schedule a technician visit?"
            return self._emit_agent_reply(call_id, session, response_text)

        if action in {"BOOKING_DETAILS", "BOOKING_CONFIRMATION"}:
            prev_phase = session.meta.get("booking_phase")
            if (
                session.meta.get("booking_phase") in {None, "NONE", "COLLECTING"}
                and not session.pending_booking_option
                and not self.booking.missing_slots(session)
                and not session.case_id
            ):
                session.case_id = self._ensure_case_ready(session, payload.transcript, call_id)
            booking_result = self.booking.handle_booking_turn(
                session=session,
                transcript=payload.transcript,
                orchestrator=self.orchestrator,
            )
            new_phase = session.meta.get("booking_phase")
            if new_phase != prev_phase:
                logger.info(
                    json.dumps(
                        {
                            "event": "booking_phase_transition",
                            "call_id": call_id,
                            "from": prev_phase,
                            "to": new_phase,
                        }
                    )
                )
            if booking_result.response_text:
                if booking_result.end_call:
                    self._record_agent_turn(call_id, session, booking_result.response_text)
                    self.store.save(session)
                    return VoiceReplyResponse(
                        call_id=call_id,
                        text=booking_result.response_text,
                        end_call=True,
                        case_id=session.case_id,
                    )
                return self._emit_agent_reply(call_id, session, booking_result.response_text)
            return self._emit_agent_reply(call_id, session, response_text)

        if action == "END_CALL":
            session.status = VoiceSessionStatus.ENDED
            self._record_agent_turn(call_id, session, response_text)
            self.store.save(session)
            return VoiceReplyResponse(
                call_id=call_id,
                text=response_text,
                end_call=True,
                case_id=session.case_id,
            )

        recorder = getattr(self, "_record_agent_turn", None)
        if callable(recorder):
            recorder(call_id, session, response_text)
        else:
            session.turns.append({"role": "agent", "text": response_text})
        session.updated_at = datetime.now(timezone.utc)
        self.store.save(session)
        return VoiceReplyResponse(
            call_id=call_id,
            text=response_text,
            case_id=session.case_id,
        )

    def _llm_decide_action(
        self,
        session: VoiceSessionRecord,
        transcript: str,
        allowed_actions: list[str],
        recommended_action: str,
        flags: dict,
    ) -> dict:
        if not self.response_rewriter:
            return {}
        decide = getattr(self.response_rewriter, "decide_next_action", None)
        if not callable(decide):
            return {}
        session_state = {
            "call_id": session.call_id,
            "case_id": session.case_id,
            "slots": self._current_slots(session),
            "booking_phase": session.meta.get("booking_phase") or "NONE",
            "flags": flags,
            "allowed_actions": allowed_actions,
            "recommended_action": recommended_action,
            "recent_turns": session.turns[-6:],
        }
        try:
            decision = decide(transcript, session_state, allowed_actions) or {}
        except Exception:
            return {}
        if not isinstance(decision, dict):
            return {}
        return {
            "next_action": decision.get("next_action") or decision.get("action"),
            "assistant_text": decision.get("assistant_text") or decision.get("response_text"),
            "slot_updates": decision.get("slot_updates", {}),
        }

    def _emit_agent_reply(
        self,
        call_id: str,
        session: VoiceSessionRecord,
        response_text: str,
    ) -> VoiceReplyResponse:
        recorder = getattr(self, "_record_agent_turn", None)
        if callable(recorder):
            recorder(call_id, session, response_text)
        else:
            session.turns.append({"role": "agent", "text": response_text})
        session.updated_at = datetime.now(timezone.utc)
        self.store.save(session)
        return VoiceReplyResponse(
            call_id=call_id,
            text=response_text,
            case_id=session.case_id,
        )

    def _ensure_case_ready(self, session: VoiceSessionRecord, transcript: str, call_id: str) -> str:
        if session.case_id:
            return session.case_id
        created = self.orchestrator.create_case(
            CaseCreateRequest(
                appliance_type=session.pending_appliance_type or "appliance",
                issue_description=_ensure_issue_description(session, transcript),
                zip_code=session.caller_zip_code or "00000",
                appliance_subtype=session.pending_appliance_subtype,
                control_type=session.pending_control_type,
                has_display=session.pending_has_display,
            )
        )
        created = self.orchestrator.mark_ready_to_book(created.id)
        session.case_id = created.id
        logger.info(
            json.dumps(
                {
                    "event": "case_created",
                    "call_id": call_id,
                    "case_id": str(created.id),
                    "reason": "booking_details_complete",
                }
            )
        )
        return created.id

    def _log_agent_decision(self, call_id: str, decision: dict) -> None:
        logger.info(
            json.dumps(
                {
                    "event": "agent_decision",
                    "call_id": call_id,
                    "action": decision.get("action"),
                    "slot_updates": decision.get("slot_updates"),
                    "response_text": decision.get("response_text"),
                }
            )
        )

    def get_session(self, call_id: str) -> Optional[VoiceSessionRecord]:
        return self.store.get(call_id)

    def end_session(self, call_id: str, reason: str) -> Optional[VoiceSessionRecord]:
        session = self.store.get(call_id)
        if not session:
            return None
        session.status = VoiceSessionStatus.ENDED
        session.updated_at = datetime.now(timezone.utc)
        session.turns.append({"role": "system", "text": f"Call ended: {reason}"})
        self.store.save(session)
        return session

    def _rewrite_response(
        self,
        response_text: str,
        user_text: str,
        case_id: str,
        case_state: str,
        session: Optional[VoiceSessionRecord] = None,
    ) -> str:
        skip_states = {
            "TRIAGE",
            "READY_TO_BOOK",
            "BOOKING",
            "LOW_SIGNAL",
            "REPEAT",
            "INTERRUPTED",
            "ENDING",
            "ENDED",
        }
        if case_state in skip_states:
            return response_text
        if case_state == "DIAGNOSTIC" and len(response_text) <= 120:
            return response_text
        if not self.response_rewriter:
            return response_text
        started_at = time.perf_counter()
        try:
            context = {}
            if session:
                context = {
                    "customer_name": session.customer_name,
                    "awaiting_name": session.awaiting_name,
                    "diagnostic_step": session.diagnostic_step,
                    "has_case": bool(session.case_id),
                    "has_pending_booking": bool(session.pending_booking_option),
                    "pending_appliance_type": session.pending_appliance_type,
                    "pending_appliance_subtype": session.pending_appliance_subtype,
                    "pending_control_type": session.pending_control_type,
                    "pending_has_display": session.pending_has_display,
                    "customer_phone": session.customer_phone,
                    "customer_email": session.customer_email,
                    "service_address": session.service_address,
                    "requested_time_window": session.requested_time_window,
                    "pending_issue_description": session.pending_issue_description,
                    "symptom_summary": session.symptom_summary,
                    "symptom_onset": session.symptom_onset,
                    "symptom_error_code": session.symptom_error_code,
                    "symptom_noise": session.symptom_noise,
                    "capability_flags": derive_capabilities(session),
                    "missing_slots": _missing_slots(session),
                    "conversation_phase": _conversation_phase(session, case_state),
                }
            if hasattr(self.response_rewriter, "_client"):
                future = _REWRITE_EXECUTOR.submit(
                    self.response_rewriter.rewrite,
                    response_text,
                    user_text,
                    case_state,
                    case_id,
                    session.turns if session else None,
                    context,
                )
                rewritten = future.result(timeout=_REWRITE_TIMEOUT_SECONDS).strip()
            else:
                rewritten = self.response_rewriter.rewrite(
                    response_text,
                    user_text,
                    case_state,
                    case_id,
                    session.turns if session else None,
                    context,
                ).strip()
            if not rewritten:
                raise ValueError("empty_rewrite")
            if _violates_state_contract(case_state, rewritten):
                strict_context = dict(context)
                strict_context["state_contract"] = _state_contract(case_state)
                strict_future = _REWRITE_EXECUTOR.submit(
                    self.response_rewriter.rewrite,
                    response_text,
                    user_text,
                    case_state,
                    case_id,
                    session.turns if session else None,
                    strict_context,
                )
                rewritten = strict_future.result(timeout=_REWRITE_TIMEOUT_SECONDS).strip()
                if not rewritten or _violates_state_contract(case_state, rewritten):
                    raise ValueError("state_contract_violation")
            latency_ms = round((time.perf_counter() - started_at) * 1000.0, 2)
            logger.info(
                json.dumps(
                    {
                        "event": "rewrite_metrics",
                        "case_state": case_state,
                        "latency_ms": latency_ms,
                        "timed_out": False,
                        "validation_failed": False,
                    }
                )
            )
            return rewritten
        except FutureTimeoutError:
            latency_ms = round((time.perf_counter() - started_at) * 1000.0, 2)
            logger.warning(
                json.dumps(
                    {
                        "event": "rewrite_metrics",
                        "case_state": case_state,
                        "latency_ms": latency_ms,
                        "timed_out": True,
                        "validation_failed": False,
                    }
                )
            )
            return response_text
        except Exception as exc:
            latency_ms = round((time.perf_counter() - started_at) * 1000.0, 2)
            logger.warning(
                json.dumps(
                    {
                        "event": "rewrite_metrics",
                        "case_state": case_state,
                        "latency_ms": latency_ms,
                        "timed_out": False,
                        "validation_failed": True,
                        "error": str(exc),
                    }
                )
            )
            return response_text

    def _generate_agent_text(
        self,
        session: VoiceSessionRecord,
        user_text: str,
        case_id: Optional[str],
        case_state: str,
        directive: str,
        fallback: str,
    ) -> str:
        return self._rewrite_response(
            response_text=fallback,
            user_text=user_text,
            case_id=case_id or "no-case",
            case_state=case_state,
            session=self._session_with_directive(session, directive),
        )

    def _maybe_policy_text(
        self,
        session: VoiceSessionRecord,
        user_text: str,
        case_id: Optional[str],
        case_state: str,
        directive: str,
        fallback: str,
        allowed_actions: list[str],
    ) -> str:
        if case_state not in {"TRIAGE", "DIAGNOSTIC"}:
            return self._generate_agent_text(
                session=session,
                user_text=user_text,
                case_id=case_id,
                case_state=case_state,
                directive=directive,
                fallback=fallback,
            )
        snapshot = self._build_state_snapshot(
            session=session,
            case_state=case_state,
            allowed_actions=allowed_actions,
        )
        policy = self._llm_policy_step(snapshot)
        if policy:
            applied = self._apply_policy_slot_updates(session, policy.get("slot_updates", {}))
            if applied:
                snapshot["slots"] = self._current_slots(session)
            if (
                policy.get("proposed_action") in allowed_actions
                and isinstance(policy.get("assistant_text"), str)
                and policy["assistant_text"].strip()
            ):
                return str(policy["assistant_text"]).strip()
        return fallback


    def _apply_decision_slot_updates(self, session: VoiceSessionRecord, slot_updates: dict) -> None:
        if not isinstance(slot_updates, dict):
            return
        for key, value in slot_updates.items():
            if value is None:
                continue
            if key == "appliance_type" and isinstance(value, str):
                normalized = _normalize_appliance_type(value)
                if normalized:
                    session.pending_appliance_type = normalized
            elif key == "appliance_subtype" and isinstance(value, str):
                session.pending_appliance_subtype = value.strip().lower()
            elif key == "control_type" and isinstance(value, str):
                session.pending_control_type = value.strip().lower()
            elif key == "has_display" and isinstance(value, bool):
                session.pending_has_display = value
            elif key == "symptom_summary" and isinstance(value, str):
                session.symptom_summary = value.strip()
            elif key == "symptom_onset" and isinstance(value, str):
                session.symptom_onset = value.strip()
            elif key == "symptom_error_code" and isinstance(value, str):
                session.symptom_error_code = value.strip()
            elif key == "symptom_noise" and isinstance(value, str):
                session.symptom_noise = value.strip()
            elif key in {"customer_name", "name"} and isinstance(value, str):
                session.customer_name = value.strip()
            elif key in {"customer_phone", "phone", "phone_number"} and isinstance(value, str):
                normalized = parse_phone(value.strip())
                if normalized:
                    session.customer_phone = normalized
            elif key in {"service_address", "address"} and isinstance(value, str):
                session.service_address = value.strip()
            elif key in {"caller_zip_code", "zip"} and isinstance(value, str):
                session.caller_zip_code = value.strip()
            elif key in {"requested_time_window", "time_window"} and isinstance(value, str):
                session.requested_time_window = value.strip()
            elif key == "pending_issue_description" and isinstance(value, str):
                session.pending_issue_description = value.strip()

    def _current_slots(self, session: VoiceSessionRecord) -> dict:
        return {
            "appliance_type": session.pending_appliance_type,
            "appliance_subtype": session.pending_appliance_subtype,
            "control_type": session.pending_control_type,
            "has_display": session.pending_has_display,
            "symptom_summary": session.symptom_summary,
            "symptom_onset": session.symptom_onset,
            "symptom_error_code": session.symptom_error_code,
            "symptom_noise": session.symptom_noise,
            "caller_zip_code": session.caller_zip_code,
            "customer_name": session.customer_name,
            "customer_phone": session.customer_phone,
            "service_address": session.service_address,
            "requested_time_window": session.requested_time_window,
        }

    @staticmethod
    def _session_with_directive(
        session: VoiceSessionRecord, directive: str
    ) -> VoiceSessionRecord:
        clone = session.model_copy(deep=True)
        clone.turns.append({"role": "system", "text": f"directive:{directive}"})
        return clone

    def _maybe_extract_symptom(self, session: VoiceSessionRecord, transcript: str) -> None:
        if session.symptom_category is not None:
            return
        if not _should_call_symptom_llm(transcript):
            return
        if not self.response_rewriter:
            return
        extractor = getattr(self.response_rewriter, "extract_symptom", None)
        if not callable(extractor):
            return
        try:
            candidate = extractor(transcript, session.pending_appliance_type or "appliance")
        except Exception:
            return
        if not isinstance(candidate, dict):
            return
        category = candidate.get("symptom_category")
        confidence = candidate.get("confidence")
        if not isinstance(category, str) or not isinstance(confidence, (float, int)):
            return
        if confidence < 0.7:
            return
        allowed = {
            "not_starting",
            "leaking",
            "noisy",
            "not_cooling",
            "not_heating",
            "unknown",
        }
        if category not in allowed:
            return
        session.symptom_category = category

    def _llm_policy_step(self, state_snapshot: dict) -> dict:
        if not self.response_rewriter:
            return {}
        stepper = getattr(self.response_rewriter, "policy_step", None)
        if not callable(stepper):
            return {}
        try:
            return stepper(state_snapshot) or {}
        except Exception:
            return {}

    def _build_state_snapshot(
        self,
        session: VoiceSessionRecord,
        case_state: str,
        allowed_actions: list[str],
    ) -> dict:
        return {
            "session_flow_state": case_state,
            "case_state": case_state,
            "slots": self._current_slots(session),
            "locked_slots": self._locked_slots(session),
            "missing_slots": _missing_identification_slots(session),
            "allowed_actions": allowed_actions,
            "last_agent_question_key": _last_agent_question_key(session),
        }

    def _locked_slots(self, session: VoiceSessionRecord) -> list[str]:
        locked = []
        if session.pending_appliance_type and session.pending_appliance_type != "appliance":
            locked.append("appliance_type")
        if session.pending_appliance_subtype:
            locked.append("appliance_subtype")
        if session.pending_control_type:
            locked.append("control_type")
        if session.pending_has_display is not None:
            locked.append("has_display")
        return locked

    def _apply_policy_slot_updates(self, session: VoiceSessionRecord, slot_updates: dict) -> bool:
        if not isinstance(slot_updates, dict):
            return False
        locked = set(self._locked_slots(session))
        allowed = {
            "appliance_type",
            "appliance_subtype",
            "control_type",
            "has_display",
            "symptom_summary",
            "symptom_onset",
            "symptom_error_code",
            "symptom_noise",
            "caller_zip_code",
        }
        updates_applied = False
        for key, value in slot_updates.items():
            if key not in allowed:
                continue
            if key in locked:
                continue
            if key == "appliance_type":
                if isinstance(value, str) and is_type_compatible_with_current_profile(session, value):
                    session.pending_appliance_type = value
                    updates_applied = True
                continue
            if key == "appliance_subtype":
                if isinstance(value, str) and is_subtype_compatible(value, session.pending_appliance_type):
                    session.pending_appliance_subtype = value
                    updates_applied = True
                continue
            if key == "control_type" and isinstance(value, str):
                session.pending_control_type = value
                updates_applied = True
                continue
            if key == "has_display" and isinstance(value, bool):
                session.pending_has_display = value
                updates_applied = True
                continue
            if key == "symptom_summary" and isinstance(value, str):
                session.symptom_summary = value
                updates_applied = True
                continue
            if key == "symptom_onset" and isinstance(value, str):
                session.symptom_onset = value
                updates_applied = True
                continue
            if key == "symptom_error_code" and isinstance(value, str):
                session.symptom_error_code = value
                updates_applied = True
                continue
            if key == "symptom_noise" and isinstance(value, str):
                session.symptom_noise = value
                updates_applied = True
                continue
            if key == "caller_zip_code" and isinstance(value, str):
                session.caller_zip_code = value
                updates_applied = True
                continue
        return updates_applied

    def _record_agent_turn(
        self, call_id: str, session: VoiceSessionRecord, response_text: str
    ) -> None:
        response_text = _sanitize_agent_text(response_text)
        session.turns.append({"role": "agent", "text": response_text})
        logger.info(
            json.dumps(
                {
                    "event": "voice_agent_response",
                    "call_id": call_id,
                    "text": response_text,
                }
            )
        )

    def _resolve_case_state(self, session: VoiceSessionRecord) -> Optional[CaseState]:
        if not session.case_id:
            return None
        try:
            case = self.orchestrator.get_case(session.case_id)
            return case.state
        except Exception:
            return None

    def _update_conversation_slots(
        self, session: VoiceSessionRecord, transcript: str
    ) -> None:
        # 1) deterministic rules extraction
        rule_candidate = extract_profile_rules(
            transcript, session.pending_appliance_type
        )
        merge_profile(
            session=session,
            candidate=rule_candidate,
            source="rules",
        )
        _update_non_profile_slots(session, transcript)

        # 2) optional LLM extraction
        should_call, reasons = self._should_call_llm_profile(
            session=session,
            transcript=transcript,
            rule_candidate=rule_candidate,
        )
        logger.info(
            json.dumps(
                {
                    "event": "profile_llm_gate",
                    "called": should_call,
                    "reason": reasons,
                }
            )
        )
        if should_call:
            llm_candidate = self._extract_profile_with_llm(session, transcript)
            # 3) merge pending profile + llm + rules with confidence policy
            merge_profile(
                session=session,
                candidate=llm_candidate,
                source="llm",
            )

    def _apply_yes_no_context(self, session: VoiceSessionRecord, transcript: str) -> None:
        lower = transcript.strip().lower()
        if lower not in {"yes", "no", "yep", "nope", "yeah", "nah"}:
            return
        last_agent = _last_agent_message(session) or ""
        if "noise" in last_agent or "noises" in last_agent or "sound" in last_agent:
            session.symptom_noise = "none" if "no" in lower or "nah" in lower else "present"
            session.meta["answered_diag"] = True
            return
        if "plugged" in last_agent or "power" in last_agent or "outlet" in last_agent:
            session.meta["answered_diag"] = True
            return

    def _extract_profile_with_llm(
        self, session: VoiceSessionRecord, transcript: str
    ) -> dict:
        if not self.response_rewriter:
            return {}
        extractor = getattr(self.response_rewriter, "extract_profile", None)
        if not callable(extractor):
            return {}
        try:
            candidate = extractor(
                transcript,
                session.turns[-6:],
                {
                    "pending_appliance_type": session.pending_appliance_type,
                    "pending_appliance_subtype": session.pending_appliance_subtype,
                    "pending_control_type": session.pending_control_type,
                    "pending_has_display": session.pending_has_display,
                },
            )
            return normalize_profile_candidate(candidate)
        except Exception:
            return {}

    def _should_call_llm_profile(
        self,
        session: VoiceSessionRecord,
        transcript: str,
        rule_candidate: dict,
    ) -> tuple[bool, list[str]]:
        reasons: list[str] = []
        lower = transcript.lower()

        pending_type = session.pending_appliance_type or rule_candidate.get("appliance_type")
        if not pending_type or pending_type == "appliance":
            reasons.append("missing_appliance_type")

        correction_re = re.compile(r"\b(actually|sorry|i mean|not a|no it'?s|it'?s a)\b")
        if correction_re.search(lower):
            reasons.append("correction_intent")

        if (
            session.pending_has_display is None
            and any(token in lower for token in ("screen", "display", "led", "error code", "code"))
        ):
            reasons.append("display_signal")

        if session.pending_appliance_subtype is None and any(
            token in lower
            for token in (
                "front load",
                "top load",
                "french door",
                "side by side",
                "dual fuel",
                "smooth top",
                "induction",
                "heat pump",
            )
        ):
            reasons.append("subtype_signal")

        rule_conf = rule_candidate.get("confidence", {})
        if (
            rule_conf.get("appliance_type") == "weak"
            or "stove" in lower
            or "appliance" in lower
        ):
            reasons.append("weak_rule_match")

        return (len(reasons) > 0, reasons)


def _normalize_appliance_type(value: str) -> Optional[str]:
    if not value:
        return None
    cleaned = value.strip().lower().replace(" ", "_")
    synonyms = {
        "stove": "range",
        "washing_machine": "washer",
        "fridge": "refrigerator",
        "garbage_disposal": "garbage_disposal",
    }
    if cleaned in synonyms:
        cleaned = synonyms[cleaned]
    allowed = {
        "refrigerator",
        "washer",
        "dryer",
        "dishwasher",
        "oven",
        "microwave",
        "range",
        "cooktop",
        "freezer",
        "garbage_disposal",
        "appliance",
    }
    return cleaned if cleaned in allowed else None


def _welcome_text() -> str:
    return "Hi, this is SHS service agent. How can I help you today?"


def _last_agent_message(session: VoiceSessionRecord) -> Optional[str]:
    for turn in reversed(session.turns):
        if turn.get("role") == "agent" and turn.get("text"):
            return str(turn["text"])
    return None


def _update_non_profile_slots(session: VoiceSessionRecord, text: str) -> None:
    lower = text.lower()

    if _contains_symptom_marker(lower) or _contains_generic_symptom_marker(lower):
        current = session.symptom_summary or ""
        session.symptom_summary = (f"{current} {text}".strip() if current else text).strip()

    session.pending_issue_description = _merge_issue_description(
        session.pending_issue_description,
        text,
    )

    if not session.caller_zip_code:
        zip_value = parse_zip(text)
        if zip_value:
            session.caller_zip_code = zip_value

    if not session.symptom_error_code:
        code_match = re.search(r"\b(?:error|code)\s*[:#-]?\s*([a-z0-9]{2,10})\b", lower)
        if code_match:
            session.symptom_error_code = code_match.group(1).upper()

    if not session.symptom_onset:
        onset_match = re.search(
            r"\b(today|yesterday|last night|this morning|\d+\s+(?:hours?|days?|weeks?)\s+ago)\b",
            lower,
        )
        if onset_match:
            session.symptom_onset = onset_match.group(1)

    if not session.symptom_noise:
        noise_match = re.search(
            r"\b(buzzing|grinding|clicking|rattling|humming|squealing|knocking|loud noise)\b",
            lower,
        )
        if noise_match:
            session.symptom_noise = noise_match.group(1)


def _contains_symptom_marker(lower: str) -> bool:
    markers = (
        "not cooling",
        "not draining",
        "not heating",
        "not spinning",
        "not starting",
        "not running",
        "cycle not running",
        "wash cycle not running",
        "won't run",
        "not turning on",
        "not powering on",
        "won't start",
        "won’t start",
        "no power",
        "leak",
        "noise",
        "smell",
        "error",
        "code",
        "warm",
        "vibration",
        "tripped",
    )
    return any(marker in lower for marker in markers)


def _sanitize_agent_text(text: str) -> str:
    if not text:
        return text
    sanitized = text.replace("symptoms", "issues").replace("symptom", "issue")
    return sanitized


def _contains_generic_symptom_marker(lower: str) -> bool:
    generic = ("broken", "issue", "problem", "not working", "malfunction", "acting up")
    return any(marker in lower for marker in generic)


def _has_actionable_symptom(session: VoiceSessionRecord) -> bool:
    summary = (session.symptom_summary or "").lower()
    return _contains_symptom_marker(summary)


def _missing_identification_slots(session: VoiceSessionRecord) -> list[str]:
    missing: list[str] = []
    if not session.pending_appliance_type or session.pending_appliance_type == "appliance":
        missing.append("appliance_type")
    if not _has_actionable_symptom(session):
        missing.append("specific_symptom")
    return missing


def _missing_slots(session: VoiceSessionRecord) -> list[str]:
    missing = []
    if not session.pending_appliance_type or session.pending_appliance_type == "appliance":
        missing.append("appliance_type")
    if not session.symptom_summary:
        missing.append("symptom_summary")
    if not session.symptom_onset:
        missing.append("symptom_onset")
    if not session.symptom_error_code:
        missing.append("symptom_error_code")
    return missing


def _diagnostic_fallback(session: VoiceSessionRecord, step: int) -> str:
    appliance = session.pending_appliance_type or "appliance"
    flags = derive_capabilities(session)
    if step == 1 and flags["is_gas"]:
        return (
            f"For your {appliance}, first confirm there is no gas smell and ventilation is clear. "
            "Then power-cycle the unit and tell me what changed."
        )
    if step == 1 and flags["supports_error_codes"]:
        return (
            f"For your {appliance}, please read any error code shown on the display and share it. "
            "If no code appears, restart once and tell me what happens."
        )
    if step == 2 and flags["needs_venting"]:
        return (
            "Please check the vent path for blockage and ensure airflow is clear. "
            "Run a short cycle and tell me if performance improves."
        )
    if step == 2 and flags["is_front_load"]:
        return (
            "Please check the door seal and drain filter for blockage, then run a quick cycle. "
            "Tell me if water drains normally now."
        )
    return (
        f"Let us do one safe check for your {appliance}. "
        "Please restart it once, then tell me exactly what you observe."
    )


def _merge_issue_description(current: Optional[str], new_text: str) -> str:
    cur = (current or "").strip()
    new = (new_text or "").strip()
    if not cur:
        return new
    if not new:
        return cur
    if new.lower() in cur.lower():
        return cur
    merged = f"{cur}. {new}"
    return merged[-1500:]


def _ensure_issue_description(session: VoiceSessionRecord, latest_text: str) -> str:
    candidate = (session.pending_issue_description or "").strip()
    if len(candidate) >= 5:
        return candidate
    symptom = (session.symptom_summary or "").strip()
    if len(symptom) >= 5:
        return symptom
    latest = latest_text.strip()
    if len(latest) >= 5:
        return latest
    appliance = session.pending_appliance_type or "appliance"
    return f"{appliance} issue reported by caller"


def _state_contract(case_state: str) -> str:
    contracts = {
        "TRIAGE": "Ask a clarifying issue question first. Do not provide troubleshooting steps yet.",
        "TROUBLESHOOTING": "Do not claim booking is complete.",
        "READY_TO_BOOK": "Offer scheduling and confirmation language.",
        "BOOKED": "Confirm booking details.",
        "ESCALATED": "State that specialist follow-up is required.",
    }
    return contracts.get(case_state, "Stay consistent with current state.")


def _violates_state_contract(case_state: str, text: str) -> bool:
    lower = text.lower()
    if case_state == "TRIAGE":
        troubleshooting_verbs = (
            "power off",
            "turn it back on",
            "check",
            "reset",
            "unplug",
            "breaker",
        )
        asks_question = "?" in text
        gives_step = any(token in lower for token in troubleshooting_verbs)
        return gives_step or not asks_question
    if case_state == "TROUBLESHOOTING":
        return any(token in lower for token in ("booked", "scheduled", "appointment confirmed"))
    if case_state == "READY_TO_BOOK":
        return "booked" in lower and "confirm" not in lower
    if case_state == "BOOKED":
        return any(token in lower for token in ("still troubleshooting", "cannot schedule"))
    if case_state == "ESCALATED":
        return "booked" in lower
    return False


def _conversation_phase(session: VoiceSessionRecord, case_state: str) -> str:
    if session.pending_booking_option or case_state in {"READY_TO_BOOK", "BOOKED"}:
        return "BOOKING_DETAILS"
    if not session.case_id or case_state in {"TRIAGE", "DIAGNOSTIC", "TROUBLESHOOTING"}:
        return "IDENTIFY_DIAGNOSE"
    return "GENERAL"


def _ensure_issue_description(session: VoiceSessionRecord, latest_text: str) -> str:
    candidate = (session.pending_issue_description or "").strip()
    if len(candidate) >= 5:
        return candidate
    symptom = (session.symptom_summary or "").strip()
    if len(symptom) >= 5:
        return symptom
    latest = latest_text.strip()
    if len(latest) >= 5:
        return latest
    appliance = session.pending_appliance_type or "appliance"
    return f"{appliance} issue reported by caller"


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
            "ok",
            "okay",
            "correct",
            "please do",
            "go ahead",
        )
    )


def _is_negative(text: str) -> bool:
    lower = text.strip().lower()
    return any(
        token in lower
        for token in (
            "no",
            "nope",
            "not now",
            "don't",
            "do not",
            "later",
        )
    )
