"""
CV Screening/find_model.py
──────────────────────────
Probe which OpenRouter models your key + region can actually use, so you can pick a working
one for MERIDIAN_EXPLAIN_MODEL instead of guessing. Sends a 1-token completion to each
candidate and reports OK / blocked (with the reason: 403 = region/policy, 404 = retired slug).

Reads OPENROUTER_API_KEY from the repo-root .env automatically.

Run:
    cd "CV Screening"
    PYTHONPATH="$PWD" python3 find_model.py
"""

from __future__ import annotations

import inference

# Cheap, generally-HK-available candidates first; add your own to test.
CANDIDATES = [
    "deepseek/deepseek-chat",
    "deepseek/deepseek-chat-v3.1",
    "google/gemini-2.0-flash-001",
    "google/gemini-flash-1.5-8b",
    "meta-llama/llama-3.1-8b-instruct",
    "meta-llama/llama-3.3-70b-instruct",
    "qwen/qwen-2.5-7b-instruct",
    "mistralai/mistral-7b-instruct",
    # region-restricted in HK — included so you can see the 403 for yourself:
    "openai/gpt-4o-mini",
    "anthropic/claude-3.5-haiku",
]


def main() -> None:
    if not inference.openrouter_configured():
        print("No OPENROUTER_API_KEY found. Add it to the repo-root .env and re-run.")
        return

    h = inference.health_check("openrouter")
    print(f"Key check: {h['detail']}\n")
    if not h["reachable"]:
        return

    print(f"{'MODEL':42}  RESULT")
    print("-" * 64)
    working = []
    for m in CANDIDATES:
        try:
            out = inference.complete("Reply with the single word: ok",
                                     backend="openrouter", model=m)
            ok = bool(out and out.strip())
            print(f"{m:42}  ✓ OK" if ok else f"{m:42}  ✗ empty response")
            if ok:
                working.append(m)
        except inference.AuthError:
            print(f"{m:42}  ✗ 403 blocked (region/policy)")
        except inference.ModelNotFound:
            print(f"{m:42}  ✗ 404 not found (retired/renamed)")
        except inference.InferenceError as e:
            print(f"{m:42}  ✗ {type(e).__name__}: {str(e)[:40]}")

    print("\nWorking models:", ", ".join(working) or "(none)")
    if working:
        print(f"\nRecommended → put this in .env:\n  MERIDIAN_EXPLAIN_MODEL={working[0]}")


if __name__ == "__main__":
    main()
