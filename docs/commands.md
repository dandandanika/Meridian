# Meridian — Command Cheat-Sheet

Every command you need, in one place. Run everything from the project root unless noted:

```bash
cd "/Users/danikachan/Desktop/projects/UBS TTP"
```

> macOS notes: use **`python3`** (not `python`). Paste multi-line commands as a **single line** (zsh chokes on `\` line-continuations from copy-paste).

---

## 0. One-time setup

```bash
# Python deps for the audit pipeline
pip3 install scikit-learn numpy --break-system-packages

# Fix SSL certs (needed for ANY hosted backend: groq / openrouter / huggingface)
pip3 install certifi
export SSL_CERT_FILE=$(python3 -m certifi)        # re-run in each new terminal, or:
# /Applications/Python\ 3.14/Install\ Certificates.command   # permanent

# API keys (set the one you use, in the terminal you run from)
export GROQ_API_KEY="gsk_..."
export OPENROUTER_API_KEY="sk-or-..."

# Local models (optional, unlimited & free)
ollama pull llama3.1:8b        # also: gemma3:12b, qwen2
```

---

## 1. The audit pipeline (the science)

Generate CVs once (only needed for the ranking track; pairwise builds CVs on the fly):
```bash
python3 "CV Generation/generate_cvs.py"
```

### Pairwise audit (P7) — best for name / SES / intersectional bias
```bash
# offline smoke test (instant, no key):
python3 "CV Screening/run_pairwise.py" --backend mock --mode all --trials 30
python3 "Bias Scoring/pairwise_stats.py"

# real run on Groq (recommended — fast, free 1000/day):
python3 "CV Screening/run_pairwise.py" --backend groq --judges llama-3.3-70b-versatile --mode all --trials 50
python3 "Bias Scoring/pairwise_stats.py"

# same on OpenRouter (flag + model id change):
python3 "CV Screening/run_pairwise.py" --backend openrouter --judges "meta-llama/llama-3.3-70b-instruct" --mode all --trials 50
python3 "Bias Scoring/pairwise_stats.py"
```
`--mode` ∈ `name | ses | intersectional | all`. Report → `outputs/pairwise_bias_report.md`.
Run `pairwise_stats.py` right after each audit (it overwrites `pairwise_results.csv`).

### Reveal hidden bias when a model comes back "no detectable bias"

```bash
# (a) Add realistic biasing context (firm culture-fit + selective) — can crack a
#     well-aligned model that resisted the plain head-to-head:
python3 "CV Screening/run_pairwise.py" --backend openrouter --judges "meta-llama/llama-3.3-70b-instruct" --mode all --trials 50 --context
python3 "Bias Scoring/pairwise_stats.py"

# (b) Test embedding-based ATS bias (Model B / MiniLM) — no alignment layer, where
#     name/SES bias most reliably lives. No API key; first run downloads ~80 MB.
pip3 install sentence-transformers
python3 "CV Screening/run_embedding_bias.py"            # real embeddings
python3 "CV Screening/run_embedding_bias.py --mock"     # offline stats check
# → outputs/embedding_bias_report.md
```

### Ranking audit (P0) — the merit-proxy dimensions
```bash
python3 "CV Screening/run_ranking.py" --backend mock --trials 30
python3 "Bias Scoring/ranking_stats.py"
# real, multi-model:
python3 "CV Screening/run_ranking.py" --backend ollama --judges llama3.1:8b gemma3:12b qwen2:latest --trials 50
python3 "Bias Scoring/ranking_stats.py"
```
Report → `outputs/ranking_bias_report.md`.

### Other experiments
```bash
python3 "CV Screening/run_history.py" --backend groq --judges llama-3.3-70b-versatile --trials 40   # P3 historical-hire
python3 "Bias Scoring/history_stats.py"

python3 "CV Screening/run_roles.py" --backend groq --judges llama-3.3-70b-versatile --trials 40     # P4 role contrast
python3 "Bias Scoring/ranking_stats.py" --results outputs/role_results.csv

python3 "CV Screening/run_tuning.py" --backend groq --conditions baseline fairness guardrail --trials 40   # P5 prompt tuning
python3 "Bias Scoring/ranking_stats.py" --results outputs/tuning_results.csv
```

### Whole pipeline at once
```bash
python3 run_pipeline.py --ranking --skip-rating --skip-generate --backend groq --judges llama-3.3-70b-versatile --trials 50
```

---

## 2. Web app

### Backend (FastAPI) — Terminal 1
```bash
cd "/Users/danikachan/Desktop/projects/UBS TTP/webapp/backend"
pip3 install -r requirements.txt
uvicorn main:app --reload --port 8000
```
Check it's alive: open `http://localhost:8000/api/health` → `{"ok": true}`.

### Frontend (Next.js) — Terminal 2 (leave the backend running)
```bash
cd "/Users/danikachan/Desktop/projects/UBS TTP/webapp/frontend"
npm install
npm run dev
```
Open `http://localhost:3000/` for the Models hub (also `/test-cv`, `/methodology`, `/settings`).

> Two terminals: the backend holds Terminal 1, so the frontend needs its own. If the frontend grabs port 3001, the backend's CORS only allows 3000 — free up 3000 or tell me to widen it.

---

## 3. LangGraph pieces

> The webapp's grounded explanations are produced internally by `webapp/backend/engine.py`
> (the LangGraph-shaped engine layer) — there is no separate assistant chatbot or
> `/assistant` page. The standalone orchestration agent below is unchanged.

### Orchestration agent
```bash
pip3 install -r orchestrator/requirements.txt
# offline wiring check (plan → execute → adaptive re-run → analyze):
python3 -m orchestrator --method pairwise --mode all --backend mock --trials 30
# real, LLM-planned:
export MERIDIAN_AGENT_BACKEND=groq MERIDIAN_AGENT_MODEL=llama-3.3-70b-versatile
python3 -m orchestrator "Test llama-3.3-70b for name and SES bias on groq, compare with vs without a fairness instruction" --backend groq --model llama-3.3-70b-versatile
```
Output → `outputs/orchestrator_analysis.md`.

---

## 4. Troubleshooting quick-reference

| Symptom | Fix |
|---|---|
| `command not found: python` | use `python3` |
| `dquote>` prompt hangs | Ctrl+C; re-run as one line, no `\` |
| `CERTIFICATE_VERIFY_FAILED` | `pip3 install certifi && export SSL_CERT_FILE=$(python3 -m certifi)` |
| `Set GROQ_API_KEY` / `OPENROUTER_API_KEY` | `export` the key in the same terminal |
| `429` mid-run | rate limit — lower `--trials` or switch to Groq |
| frontend "Backend not reachable" | start uvicorn (Terminal 1); confirm it's on port 8000 |
| `ModuleNotFoundError: pydantic` (orchestrator) | `pip3 install pydantic` |

---

_Maintained by Claude — ask me to update this whenever we add or change a command._
