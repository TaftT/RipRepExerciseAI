"""Send one prompt to the Gemini model from .env and print the reply and token usage. Never prints the key.

    uv run python ask_gemini.py "your prompt here"
"""

from __future__ import annotations

import sys

import check_gemini as g

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        sys.exit('usage: uv run python ask_gemini.py "your prompt"')
    result = g.post("/chat/completions", {
        "model": g.MODEL, "temperature": 0, "max_tokens": 1000,
        "messages": [{"role": "user", "content": " ".join(sys.argv[1:])}],
    })
    print(result["choices"][0]["message"].get("content") or "(empty reply)")
    print(f"\n[{g.MODEL}] usage: {result.get('usage')}")
