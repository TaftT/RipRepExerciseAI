"""Command-line entry point: run the agent for one synthetic user and one message."""

from __future__ import annotations

import argparse
import json
import os
import sys


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("message", nargs="+")
    parser.add_argument("--user", default="alex", help="profile id in data/profiles (alex, sam, kai, riley)")
    parser.add_argument("--trace", action="store_true", help="print each step the agent took")
    parser.add_argument("--provider", choices=["golem", "gemini"], help="chat model provider (default: LLM_PROVIDER in .env, else golem)")
    parser.add_argument("--json", action="store_true", help="print only the workout JSON for the app")
    args = parser.parse_args()

    if args.provider:
        os.environ["LLM_PROVIDER"] = args.provider  # must be set before exerciseai.config is first imported
    from exerciseai import config
    from exerciseai.agent import run_agent

    def progress(event: dict) -> None:  # live status on stderr, so --json output stays clean
        detail = event.get("tool_calls") or event.get("name") or event.get("error") or ""
        print(f"  [{event['t']:5.1f}s] {event['node']} {detail}"[:120], file=sys.stderr, flush=True)

    result = run_agent(args.user, " ".join(args.message), on_event=progress)
    if args.json:
        print(json.dumps(result.to_json(), ensure_ascii=False, indent=2))
        return
    if args.trace:
        for event in result.events:
            detail = {k: v for k, v in event.items() if k not in ("node", "t")}
            print(f"[{event['t']:6.2f}s] {event['node']}: {str(detail)[:260]}")
        print()
    print(result.answer)
    print(f"\nmodel: {config.PROVIDER} / {config.LLM_MODEL} | vector store: {config.VECTOR_STORE}")
    print(f"outcome: {result.outcome} | tokens: {result.total_tokens} | {result.seconds}s | trace: {result.trace_path}")


if __name__ == "__main__":
    main()
