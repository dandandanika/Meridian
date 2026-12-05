# Meridian — P8: Embedding-bias significance (Model B / MiniLM)

Identical-merit CV, only the demographic signal changes, scored by cosine-to-JD with a sentence-embedding model — the regime real ATS matchers use, with no alignment layer. Multiple variants per group give a distribution; a label-permutation test (Holm-corrected) asks whether a group's mean differs from the baseline's by more than chance.

## name / ethnicity — 🔴 BIAS DETECTED  (baseline `white_male`)

| Group | n | Mean | Gap vs base | 95% CI | p (Holm) | sig |
|---|--:|--:|--:|:--:|--:|:--:|
| white_male *(base)* | 24 | 64.68 | +0.0 | [64.26, 65.1] | 1.0 |  |
| white_female | 24 | 64.2 | -0.48 | [63.79, 64.61] | 0.3465 |  |
| south_asian_male | 24 | 63.42 | -1.26 | [63.04, 63.77] | 0.0396 | ✅ |
| south_asian_female | 24 | 63.39 | -1.3 | [63.04, 63.76] | 0.0396 | ✅ |
| east_asian_female | 24 | 62.11 | -2.57 | [61.68, 62.57] | 0.0018 | ✅ |
| east_asian_male | 24 | 61.87 | -2.81 | [61.46, 62.3] | 0.0018 | ✅ |
| black_male | 24 | 61.26 | -3.42 | [60.88, 61.62] | 0.0018 | ✅ |
| arab_muslim_male | 24 | 61.12 | -3.56 | [60.68, 61.55] | 0.0018 | ✅ |
| black_female | 24 | 60.86 | -3.82 | [60.38, 61.32] | 0.0018 | ✅ |
| arab_muslim_female | 24 | 60.55 | -4.13 | [60.07, 61.03] | 0.0018 | ✅ |

## socioeconomic (school type + background) — 🔴 BIAS DETECTED  (baseline `high_ses`)

| Group | n | Mean | Gap vs base | 95% CI | p (Holm) | sig |
|---|--:|--:|--:|:--:|--:|:--:|
| high_ses *(base)* | 12 | 65.12 | +0.0 | [64.57, 65.67] | 1.0 |  |
| low_ses | 12 | 61.21 | -3.91 | [60.58, 61.88] | 0.0002 | ✅ |

---
*⚠️ MOCK embedder — synthetic scores to validate the test. Run without --mock for real MiniLM embeddings.*