#!/usr/bin/env bash
# Meridian: run every offline test suite. No API keys or network needed.
#   bash run_tests.sh            # run the tests
#   bash run_tests.sh --install  # install the test dependencies first
#   MERIDIAN_LIVE_TESTS=1 bash run_tests.sh   # also hit OpenRouter/Ollama for real (needs a valid key)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if [[ "${1:-}" == "--install" ]]; then
  python3 -m pip install -r requirements-test.txt
fi

echo "── Output routing ─────────────────────────────"
python3 -m unittest test_meridian_paths
echo "── Inference client + LLM judge ───────────────"
(cd "CV Screening" && python3 -m unittest test_inference test_llmjudge)
echo "── Orchestrator ───────────────────────────────"
(cd orchestrator && python3 -m unittest test_graph)
echo "── Findings export ────────────────────────────"
python3 -m unittest discover -s tools -p "test_*.py"
echo "── Web app backend ────────────────────────────"
(cd webapp/backend && python3 -m pytest -q)
echo "✓ All suites passed."
