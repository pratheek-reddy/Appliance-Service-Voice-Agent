from __future__ import annotations

import json
import logging
from typing import Optional

import httpx

logger = logging.getLogger("shs_agent.handoff")


class HandoffService:
    def __init__(self, webhook_url: Optional[str] = None) -> None:
        self.webhook_url = webhook_url

    def escalate(self, *, case_id: str, call_id: str, transcript: str) -> None:
        payload = {
            "event": "human_handoff_requested",
            "case_id": case_id,
            "call_id": call_id,
            "transcript": transcript,
        }
        if self.webhook_url:
            with httpx.Client(timeout=5.0) as client:
                response = client.post(self.webhook_url, json=payload)
                response.raise_for_status()
        logger.warning(json.dumps(payload))
