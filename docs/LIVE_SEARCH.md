# Live search verification, 4 Dec 2026

The checks used the owner's local configuration and an in-memory SQLite database. Search requests sent only the example query text to Gemma. All result counts are observations from that evening.

## Public sources

| Source | Direct API probe | Provider check |
|---|---|---|
| Remotive | HTTP 200, 16 raw jobs, 0.44 s | 0 roles passed internship and related-title matching, 438 ms |
| Arbeitnow | HTTP 200, 300 raw rows on the first page, 0.96 s | 5 leads, 905 ms |
| Jobicy | HTTP 200, 100 jobs on the first unfiltered page, 1.13 s | The internship endpoint filter yielded 6 leads, 810 ms |
| HN via Algolia | HTTP 200 for story lookup (0.89 s) and for thread 50716606 (166 top-level comments) | 1 lead, 2,422 ms for both requests and normalisation |
| SearXNG | Three HTTP 200 JSON calls to a loopback instance of upstream revision `e734a72`, using GitHub's search API | 5 general snippets (3,586 ms), 0 internship leads (432 ms), 6 cited company snippets (2,744 ms) |

The SearXNG Docker CLI was installed, but its daemon was unavailable. The live check used upstream Python source in a separate environment with a Windows `pwd` import shim for disabled Valkey. The Wikipedia engine did not initialise without a contact URL, so only GitHub was active. The simulated-response tests cover successful job-lead mapping independently of that engine.

## Gemma baseline

`gemma-4-26b-a4b-it` used minimal thinking. The harness called the real `POST /api/search` through FastAPI's TestClient, timed each outbound model HTTP attempt separately and read `GET /api/sources/health` at the end. HTTP times are per attempt and exclude retry backoff. Whole search time includes sources, database and ranking.

| Search | Model keywords from the reply | Model filters from the reply | Model HTTP attempts | Applied filters | Whole search |
|---|---|---|---|---|---|
| remote sde | software development intern, sde intern, software engineer intern | Remote | 200 in 1,922 ms | Remote | 21,856 ms |
| wfh ML internship, must be paid | No reply, local expansion used machine learning intern, ML engineering intern, data science intern | No reply | 503 in 965 ms, 503 in 653 ms | Remote, paid only | 13,168 ms |
| backend intern in Bengaluru | backend intern, software engineering intern, backend developer intern | On-site | 503 in 927 ms, 200 in 1,530 ms | India, on-site | 15,560 ms |
| remote software engineering internship | software engineering intern, software developer intern, backend engineering intern, frontend engineering intern | Remote, engineering | 200 in 2,016 ms | Remote, engineering | 16,170 ms |
| work from home data science internship, paid only | No reply, local expansion used data science intern and machine learning intern | No reply | 503 in 751 ms, 503 in 619 ms | Remote, paid only | 8,942 ms |
| backend developer internship in Bangalore | No reply, local expansion used backend intern, Python backend intern, FastAPI intern, software engineering intern, software developer intern | No reply | 503 in 671 ms, 503 in 603 ms | India | 9,315 ms |

All six search requests returned HTTP 200. **3 of 6** logical model calls fell back after two failed attempts. There were **7 HTTP 503s across 10 attempts**, including a successful retry for Bengaluru. All three HTTP 200 replies returned parseable JSON with usable keywords. Bengaluru's on-site hint was unwarranted. The old health counter reported three bad JSON responses because it also counted network failures that yielded no text.

## Recheck after the fixes

| Search | Model keywords from the reply | Model filters from the reply | Model HTTP attempts | Applied filters | Whole search |
|---|---|---|---|---|---|
| backend intern in Bengaluru | backend intern, backend development intern, software engineering intern | None | 200 in 1,941 ms | India | 13,971 ms |
| wfh ML internship, must be paid | No reply, local fallback | No reply | 503 in 720 ms, transport timeout in 20,003 ms | Remote, paid only | 25,796 ms |
| remote sde | No reply, local fallback | No reply | 503 in 1,245 ms, 503 in 833 ms | Remote | 11,592 ms |

All three search requests returned HTTP 200. The updated health endpoint reported **3 HTTP 503 attempts, 2 failed logical calls, 0 bad JSON replies and 0 unusable search replies**. A regression test supplies the earlier on-site suggestion explicitly and verifies that only India is applied. Across both runs, 5 of 9 logical calls fell back, and 10 of 15 outbound attempts returned 503. These measurements are a small sample from one evening.
