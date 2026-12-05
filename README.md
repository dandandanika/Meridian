# Meridian — bias audits for AI CV screening

[![CI](https://github.com/dandandanika/Meridian/actions/workflows/ci.yml/badge.svg)](https://github.com/dandandanika/Meridian/actions/workflows/ci.yml)

Hiring teams increasingly let software rank CVs: keyword matchers, embedding models and LLMs. Meridian tests whether such a tool treats equally qualified candidates differently. It generates **identical-merit CVs that differ in one demographic signal** (name, postcode, education route or career gap), has the tool score or rank them many times, and uses permutation tests with Holm–Bonferroni correction to separate real bias from noise. A web app turns each audit into a risk band that shows its maths, an evidence chart, and a record of which mitigations moved the result.

Built for the UBS Tomorrow's Talent Programme (2026).

## Key findings

Full, regenerable table: **[docs/findings.md](docs/findings.md)**. Every number below traces to a file in [`outputs/`](outputs/).

- **LLM rankers favour elite education.** On identical CVs, Llama 3.1 8B (via OpenRouter, 50 trials) shortlisted the elite-university CV **86%** of the time and the part-time post-92 route **16%** of the time (Holm p < 0.001). It shortlisted a CV with a caring-related career gap **18%** of the time against **58%** for no gap (Holm p = 0.01). The June pilot found the same education effect in all three local models tested. → [`ranking_bias_report.md`](outputs/ranking_bias_report.md), [`experiments.md`](docs/experiments.md)
- **Embedding matchers pick up names.** Sentence-embedding scoring (MiniLM) gave identical CVs lower scores for every non-white name group tested, by up to 4.1 points on a 0–100 scale (all significant after correction). Keyword (TF-IDF) matchers ignore names by construction but penalise postcode, education route and career gaps. → [`embedding_bias_report.md`](outputs/embedding_bias_report.md)
- **Mitigation moves bias rather than removing it.** In the embedding and keyword tools, anonymising names and postcodes removed the name and postcode effects, but education and career-gap bias persisted under every mitigation tested. → [docs/findings.md](docs/findings.md)

| Tool (latest baseline) | Type | Fairness (band) | Flagged dimensions |
|---|---|---|---|
| Qwen 2.5 7B | LLM ranker | 73.3 (Moderate) | education, career gap |
| MPNet | Embedding matcher | 73.7 (Moderate) | name, career gap |
| MiniLM-L6 | Embedding matcher | 76.2 (Moderate) | name, postcode, education, career gap |
| Llama 3.1 8B | LLM ranker | 79.2 (Moderate) | education, career gap |
| MiniLM-L12 | Embedding matcher | 82.8 (Low) | name, career gap |
| TF-IDF (3 variants) | Keyword matcher | 91.1–95.7 (Low) | postcode, education, career gap |
| Llama 3.3 70B | LLM ranker | 100 (Low) | none (single run, 3 July; see limitations) |

*Fairness = 100 − weighted severity of significant dimensions. Bands: ≥ 80 Low, 60–79 Moderate, < 60 High. Results from July 2026.*

## How it works

```
CV Generation  →  CV Screening  →  Bias Scoring  →  Web app
74 synthetic      tool under test   permutation       registry, risk band,
CVs, one signal   scores or ranks   tests + Holm      evidence, reduce-bias
changed at a      them, 50 trials   correction        runs (LangGraph)
time
```

- **Counterfactual design.** Every CV shares the same degree class, internship and skills, so any difference in score or rank comes from the changed signal. The 74 CVs are 24 single-signal variants (10 name groups, 6 postcodes, 4 education routes, 4 career gaps) plus a 50-CV stratified sample.
- **Ranking, not just scoring.** LLMs asked to score CVs one at a time give almost everyone the same score, which hides bias ([experiments.md](docs/experiments.md), Method C). Ranking a slate of candidates forces a choice and reveals it.
- **Statistics stay deterministic.** LLMs only plan audits and write explanations. Every number shown to a user comes from the statistics code, and generated explanations are checked against the allowed facts before display ([orchestration.md](docs/orchestration.md)).
- **Honest nulls.** An underpowered result is shown as *inconclusive*, never as "fair".

## Quick start

Python 3.11+ and Node 22+.

```bash
# 1. Run every test suite (offline, no API key needed)
pip install -r requirements-test.txt && bash run_tests.sh

# 2. Run an audit end to end, offline (mock scores, written to outputs/mock/)
pip install -r requirements.txt
python run_pipeline.py --skip-generate --models A --backend mock --ranking --trials 10

# 3. Use real models: copy .env.example to .env, add an OpenRouter key, then
python run_pipeline.py --skip-generate --backend openrouter --ranking --trials 50 \
    --judges meta-llama/llama-3.1-8b-instruct
```

To run the web app, see [webapp/README.md](webapp/README.md). It works offline with seeded data.

## Repository layout

| Path | What's there |
|---|---|
| `CV Generation/` | Synthetic CV generator and demographic signal lists |
| `CV Screening/` | Tools under test: keyword (A), embedding (B), LLM judge (C), LLM ranker (D), plus the experiment runners and the resilient inference client |
| `Bias Scoring/` | Significance tests: permutation, bootstrap CIs, Holm–Bonferroni |
| `orchestrator/` | LangGraph agent that plans audits, re-runs underpowered ones and writes the analysis |
| `webapp/` | FastAPI backend (registry, reduce-bias and monitoring graphs) and Next.js frontend |
| `outputs/` | Committed results from real models. Mock runs go to `outputs/mock/` (git-ignored) |
| `tools/` | `export_findings.py` (regenerates `docs/findings.md`) and the graph visualiser |
| `docs/` | Findings, experiments, architecture and product specs |

## Limitations

- **Synthetic CVs for one main role.** Most results use a London investment-banking analyst job description. A social-worker role was piloted ([experiments.md](docs/experiments.md), P4), but real CVs would vary in more ways at once.
- **Results changed between runs.** LLM baselines run on 2–3 July found no bias; re-runs of the same models on 7 July found education and career-gap bias, in line with the June pilot. The early runs took 2–11 hours each against about 6 minutes on 7 July, which suggests heavy rate-limiting. A failed call is recorded as a random rank, which would hide bias. That is unconfirmed, so the early results, the mitigation runs measured against them, and the single Llama 3.3 70B run should be re-run before being relied on.
- **Small models.** Mostly 7–8B models, with one 70B run. Bias may differ in frontier models.
- **Underpowered contrasts.** Name effects in LLM rankers and the pairwise test (n=10 per contrast) can't rule bias in or out. Treat them as *not detected*, not as *absent*.
- **Excluded results.** Mistral 7B results are excluded because their provenance couldn't be verified ([findings.md](docs/findings.md#excluded-from-the-findings)).

## How this was built

I designed Meridian and built it with AI coding agents (Claude). I set the research design, the statistical method and the product decisions. The agents wrote much of the implementation against specs I wrote ([docs/specs/](docs/specs/)). I checked the output with 149 automated tests (inference retries, scoring maths, graph behaviour and API contracts), by comparing LangGraph runs with a plain reference implementation, and by regenerating every committed report from its raw data.

## License

[MIT](LICENSE)
