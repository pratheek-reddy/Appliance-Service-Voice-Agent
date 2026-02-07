from __future__ import annotations

import os
import time
from typing import Optional

import requests
from twilio.rest import Client


def _get_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise SystemExit(f"Missing required env var: {name}")
    return value


def _fetch_ngrok_public_url(retries: int = 60, delay: float = 2.0) -> str:
    url = "http://ngrok:4040/api/tunnels"
    last_error: Optional[str] = None
    for _ in range(retries):
        try:
            response = requests.get(url, timeout=2)
            response.raise_for_status()
            data = response.json()
            tunnels = data.get("tunnels", [])
            for tunnel in tunnels:
                public_url = tunnel.get("public_url")
                if public_url and public_url.startswith("https://"):
                    return public_url.rstrip("/")
            last_error = "No HTTPS tunnel found yet."
        except Exception as exc:  # pragma: no cover - retry loop
            last_error = str(exc)
        time.sleep(delay)
    raise SystemExit(f"Failed to get ngrok URL: {last_error}")


def main() -> None:
    account_sid = _get_env("TWILIO_ACCOUNT_SID")
    auth_token = _get_env("TWILIO_AUTH_TOKEN")
    phone_sid = _get_env("TWILIO_PHONE_NUMBER_SID")

    public_url = _fetch_ngrok_public_url()
    voice_url = f"{public_url}/v1/voice/twilio/inbound"

    client = Client(account_sid, auth_token)
    client.incoming_phone_numbers(phone_sid).update(
        voice_url=voice_url,
        voice_method="POST",
    )
    print(f"✅ Twilio Webhook Updated: {voice_url}")


if __name__ == "__main__":
    main()
