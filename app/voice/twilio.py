from __future__ import annotations

import base64
import hashlib
import hmac
from html import escape
from typing import Mapping


def validate_twilio_signature(
    auth_token: str, signature: str, url: str, params: Mapping[str, str]
) -> bool:
    expected = _build_signature(auth_token=auth_token, url=url, params=params)
    return hmac.compare_digest(signature or "", expected)


def _build_signature(auth_token: str, url: str, params: Mapping[str, str]) -> str:
    payload = [url]
    for key in sorted(params.keys()):
        payload.append(key)
        payload.append(params[key])
    data = "".join(payload).encode("utf-8")
    digest = hmac.new(auth_token.encode("utf-8"), data, hashlib.sha1).digest()
    return base64.b64encode(digest).decode("utf-8")


def twiml_gather(message: str, action_url: str) -> str:
    safe_message = escape(message)
    safe_action = escape(action_url, quote=True)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f"<Gather input=\"speech\" speechTimeout=\"auto\" method=\"POST\" action=\"{safe_action}\">"
        f"<Say>{safe_message}</Say>"
        "</Gather>"
        "<Say>I did not hear anything. Goodbye.</Say>"
        "<Hangup/>"
        "</Response>"
    )


def twiml_say_and_hangup(message: str) -> str:
    safe_message = escape(message)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f"<Say>{safe_message}</Say>"
        "<Hangup/>"
        "</Response>"
    )


def twiml_play_and_record(audio_url: str, action_url: str) -> str:
    safe_audio = escape(audio_url, quote=True)
    safe_action = escape(action_url, quote=True)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f"<Play>{safe_audio}</Play>"
        f"<Record action=\"{safe_action}\" method=\"POST\" maxLength=\"15\" trim=\"trim-silence\" playBeep=\"false\"/>"
        "<Say>I did not catch that. Goodbye.</Say>"
        "<Hangup/>"
        "</Response>"
    )


def twiml_play_and_hangup(audio_url: str) -> str:
    safe_audio = escape(audio_url, quote=True)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f"<Play>{safe_audio}</Play>"
        "<Hangup/>"
        "</Response>"
    )
