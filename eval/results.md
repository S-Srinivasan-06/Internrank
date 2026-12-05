# Literal vs expanded keyword search

Demo fixtures, full pipeline, local synonym map (no LLM), today = 2026-12-04.

| Query | Relevant & eligible (max 5) | Literal: relevant in top 5 | Expanded: relevant in top 5 | Literal top 5 | Expanded top 5 |
|---|---|---|---|---|---|
| AI agent intern | 4 | 2 | 4 | f32 f27 | f32 f03 f27 f17 |
| computer vision | 5 | 5 | 5 | f21 f04 f05 f23 f16 | f23 f21 f04 f05 f16 |
| backend developer | 4 | 1 | 4 | f28 | f28 f31 f06 f14 f03 |
| LLM application | 4 | 1 | 4 | f03 | f03 f32 f17 f27 |
| machine learning | 3 | 2 | 2 | f02 f26 f07 | f02 f26 f07 |
| research internship | 5 | 5 | 5 | f24 f23 f11 f04 f07 | f07 f24 f23 f11 f04 |
| EEG time series | 1 | 1 | 1 | f26 | f26 |
| FastAPI | 3 | 2 | 3 | f31 f03 | f31 f06 f14 f03 f28 |
| quant | 1 | 0 | 1 | (none) | f24 |
| text classification small models | 2 | 1 | 2 | f11 | f11 f02 f26 f07 |
| **Total** | **32** | **20** | **31** | | |

Relevant results in the top 5: literal 20/32, expanded 31/32. Hard-constraint violations in any top 5 (ineligible fixture or rejected status): 0. Measured with the benchmark's explicit filters (eval/eligibility_fixture.py); by default no filter is on.
