from __future__ import annotations

from typing import Optional, Protocol, Literal, Any

import httpx
from pydantic import BaseModel, Field


class ResponseRewriter(Protocol):
    def rewrite(
        self,
        fallback_text: str,
        user_text: str,
        case_state: Optional[str],
        case_id: Optional[str],
        recent_turns: Optional[list[dict]] = None,
        context: Optional[dict] = None,
    ) -> str:
        ...

    def policy_step(self, state_snapshot: dict) -> dict:
        ...

    def extract_symptom(self, transcript: str, appliance_type: str) -> dict:
        ...

    def decide_next_action(
        self,
        transcript: str,
        session_state: dict,
        available_tools: list[str],
    ) -> dict:
        ...


class AgentDecision(BaseModel):
    thought: str = Field(default="")
    slot_updates: dict[str, Any] = Field(default_factory=dict)
    next_action: Literal[
        "APPLIANCE_IDENTIFICATION",
        "ISSUE_IDENTIFICATION",
        "TROUBLESHOOTING_STEPS",
        "BOOKING_DETAILS",
        "BOOKING_CONFIRMATION",
        "END_CALL",
    ]
    assistant_text: str


class OpenAIResponseRewriter(ResponseRewriter):
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str = "https://api.openai.com",
        timeout_seconds: float = 10.0,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self._client = httpx.Client(timeout=self.timeout_seconds)

    def rewrite(
        self,
        fallback_text: str,
        user_text: str,
        case_state: Optional[str],
        case_id: Optional[str],
        recent_turns: Optional[list[dict]] = None,
        context: Optional[dict] = None,
    ) -> str:
        phase = str((context or {}).get("conversation_phase", "GENERAL"))
        system_prompt = self._system_prompt_for_phase(phase)
        recent = (recent_turns or [])[-6:]
        user_prompt = (
            f"Caller text: {user_text}\n"
            f"Case state: {case_state or 'unknown'}\n"
            f"Case id: {case_id or 'unknown'}\n"
            f"Session context: {context or {}}\n"
            f"Recent turns: {recent}\n"
            f"Draft response: {fallback_text}\n"
            "Return only the assistant response."
        )
        payload = {
            "model": self.model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        response = self._client.post(
            f"{self.base_url}/v1/chat/completions",
            headers=headers,
            json=payload,
        )
        response.raise_for_status()
        data = response.json()

        content = (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
        return content or fallback_text

    def extract_profile(
        self,
        user_text: str,
        recent_turns: Optional[list[dict]] = None,
        context: Optional[dict] = None,
    ) -> dict:
        recent = (recent_turns or [])[-6:]
        system_prompt = (
            "Extract appliance profile fields from a caller utterance for home-appliance support. "
            "Return strict JSON only with keys: appliance_type, appliance_subtype, control_type, has_display, confidence. "
            "Use null when unknown. "
            "Allowed appliance_type: refrigerator, washer, dryer, dishwasher, oven, microwave, range, cooktop, freezer, garbage_disposal, appliance. "
            "Allowed control_type: analog_knob, button_led, touch_panel, hybrid_knob_digital. "
            "confidence must be an object with keys appliance_type, appliance_subtype, control_type, has_display and values low|medium|high."
        )
        user_prompt = (
            f"Caller text: {user_text}\n"
            f"Recent turns: {recent}\n"
            f"Context: {context or {}}\n"
            "Return only JSON object."
        )
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        response = self._client.post(
            f"{self.base_url}/v1/chat/completions",
            headers=headers,
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
        content = (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
        if not content:
            return {}
        try:
            import json

            return json.loads(content)
        except Exception:
            return {}

    def policy_step(self, state_snapshot: dict) -> dict:
        system_prompt = (
            "You are a policy engine for a voice appliance support agent. "
            "Given a state snapshot, return strict JSON with keys: assistant_text, proposed_action, slot_updates. "
            "assistant_text is what the agent should say next. "
            "proposed_action must be one of allowed_actions in the snapshot. "
            "slot_updates is an object with any slot values inferred from the caller, or empty object. "
            "Return JSON only."
        )
        user_prompt = f"State snapshot: {state_snapshot}"
        payload = {
            "model": self.model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        response = self._client.post(
            f"{self.base_url}/v1/chat/completions",
            headers=headers,
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
        content = (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
        if not content:
            return {}
        try:
            import json

            return json.loads(content)
        except Exception:
            return {}

    def extract_symptom(self, transcript: str, appliance_type: str) -> dict:
        system_prompt = (
            "Extract an issue category for appliance issues. "
            "Return strict JSON only with keys: symptom_category, confidence, evidence. "
            "symptom_category must be one of: not_starting, leaking, noisy, not_cooling, not_heating, unknown. "
            "confidence must be 0-1. evidence should be a short phrase from the transcript."
        )
        user_prompt = f"Appliance: {appliance_type}\nCaller: {transcript}"
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        response = self._client.post(
            f"{self.base_url}/v1/chat/completions",
            headers=headers,
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
        content = (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
        if not content:
            return {}
        try:
            import json

            return json.loads(content)
        except Exception:
            return {}

    def decide_next_action(
        self,
        transcript: str,
        session_state: dict,
        available_tools: list[str],
    ) -> dict:
        system_prompt = (
            "You are an appliance repair voice agent. Choose the next action from allowed_actions only.\n"
            "Actions:\n"
            "- APPLIANCE_IDENTIFICATION: ask for appliance type.\n"
            "- ISSUE_IDENTIFICATION: ask for the specific issue.\n"
            "- TROUBLESHOOTING_STEPS: provide one short diagnostic step.\n"
            "- VISUAL_OFFER: offer a photo upload before troubleshooting.\n"
            "- VISUAL_COLLECT_EMAIL: ask for email to send upload link.\n"
            "- VISUAL_WAIT: wait for photo upload and prompt user to say uploaded.\n"
            "- BOOKING_DETAILS: collect booking details in order.\n"
            "- BOOKING_CONFIRMATION: confirm an offered slot.\n"
            "- END_CALL: close the call.\n"
            "Rules:\n"
            "- You MUST choose from allowed_actions only.\n"
            "- Do not repeat completed stages.\n"
            "- Never claim a booking is complete unless the system booked it.\n"
            "- Do not claim you sent an email unless the system has done so.\n"
            "- If caller provides name/phone/address/zip/time preference, include those in slot_updates.\n"
            "- If caller says 'my name is X', set slot_updates.customer_name.\n"
            "- If caller asks for available slots, set requested_time_window='anytime'.\n"
            "Allowed appliance_type values: refrigerator, washer, dryer, dishwasher, oven, microwave, range, cooktop, freezer, garbage_disposal, appliance.\n"
            "Return strict JSON only matching this schema:\n"
            "{thought:str, slot_updates:object, next_action:enum, assistant_text:str}\n"
            f"Allowed actions: {available_tools}\n"
        )
        user_prompt = (
            f"Caller transcript: {transcript}\n"
            f"Session state: {session_state}\n"
            "Return JSON only."
        )
        payload = {
            "model": self.model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        response = self._client.post(
            f"{self.base_url}/v1/chat/completions",
            headers=headers,
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
        content = (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
        if not content:
            return {}
        try:
            return AgentDecision.model_validate_json(content).model_dump()
        except Exception:
            return {}

    @staticmethod
    def _system_prompt_for_phase(phase: str) -> str:
        if phase == "IDENTIFY_DIAGNOSE":
            return (
                "You are an appliance support voice agent in issue-identification mode. "
                "Prioritize appliance confirmation, issue clarification, onset/error/noise details, "
                "and safe troubleshooting guidance. Ask only one focused question at a time. "
                "Do not jump to booking unless instructed by context. Keep under 30 words."
            )
        if phase == "BOOKING_DETAILS":
            return (
                "You are an appliance support voice agent in booking mode. "
                "Collect missing booking details (name, phone, address/zip, preferred time), "
                "confirm technician/ETA, and request explicit confirmation. "
                "Do not re-ask issue details already present in context. Keep under 30 words."
            )
        return (
            "You are an appliance support voice agent. Generate the next assistant response "
            "from state, context, and recent conversation. Keep required action intact, concise, "
            "natural, no markdown, under 30 words."
        )
