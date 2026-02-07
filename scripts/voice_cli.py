#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from uuid import uuid4

from app.dependencies import get_voice_agent
from app.models.schemas import VoiceInboundRequest, VoiceUtteranceRequest


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Interactive terminal simulator for SHS voice agent."
    )
    parser.add_argument(
        "--call-id",
        default=f"cli-{uuid4()}",
        help="Optional call id to resume a prior session.",
    )
    parser.add_argument(
        "--from-number",
        default="+15550000000",
        help="Caller number to attach to this simulated call.",
    )
    parser.add_argument(
        "--to-number",
        default="+15551111111",
        help="Destination number to attach to this simulated call.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    agent = get_voice_agent()
    inbound = VoiceInboundRequest(
        call_id=args.call_id,
        from_number=args.from_number,
        to_number=args.to_number,
    )
    start = agent.start_call(inbound)

    print(f"\nCall started: {args.call_id}")
    print(f"AGENT: {start.text}")
    print("Type your utterance. Use '/end' to exit.\n")

    while True:
        try:
            user_text = input("CALLER: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nEnding session.")
            agent.end_session(args.call_id, reason="cli_exit")
            return 0

        if not user_text:
            continue

        if user_text.lower() in {"/end", "end", "quit", "exit"}:
            reply = agent.handle_utterance(
                call_id=args.call_id,
                payload=VoiceUtteranceRequest(transcript="goodbye", is_final=True),
            )
            print(f"AGENT: {reply.text}")
            return 0

        reply = agent.handle_utterance(
            call_id=args.call_id,
            payload=VoiceUtteranceRequest(transcript=user_text, is_final=True),
        )
        print(f"AGENT: {reply.text}")
        if reply.case_id:
            case_state = reply.case_state.value if reply.case_state else "unknown"
            print(f"      case_id={reply.case_id} state={case_state}")
        if reply.end_call:
            print("Session ended by agent.")
            return 0


if __name__ == "__main__":
    sys.exit(main())
