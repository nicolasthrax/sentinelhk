# SentinelHK — Measured Local Application Performance

This report documents **actual measured performance** collected on the local prototype using `scripts/benchmark.py` (`docs/benchmark_results.json`), clearly separating **gateway policy evaluation latency** from **total local application response time**.

---

## 1. Test Environment & Method

- **Measured at:** 2026-12-24 14:51:41 HKT
- **Operating System:** macOS (`Darwin 25.5.0`, `arm64`)
- **CPU:** 8 cores
- **Python:** 3.12.13 (`.venv`)
- **Execution Mode:** Offline Deterministic Replay (`SENTINEL_LLM_PROVIDER=off`, `SENTINEL_JUDGE_ENABLED=0`)
- **Reproducible command:**
  ```bash
  .venv/bin/python scripts/benchmark.py --runs 7 --json docs/benchmark_results.json
  ```
- **Method:** For each of `N = 7` isolated SQLite databases, the script initializes FastAPI via `TestClient`, measures `/healthz` readiness, executes Scenario 1 (`normal`) end-to-end through the real MCP stdio proxy and mock bank server, executes Scenario 5 (`new_payee`, HK$250,000) from customer confirmation to pending hold visibility in `/api/holds`, posts a real 1LoD officer approval (`POST /api/holds/{id}/decide`) and polls `/api/customer/status/{run_id}` until mock-bank execution completes (`tx_status == "completed"`), and measures printable audit report rendering (`GET /report`). Separately, `Gateway.check()` is timed directly over `N = 50` calls to measure deterministic policy-engine latency alone.

---

## 2. Actual Measured Results

| Metric | Sample Size (`N`) | Min (ms) | Median / p50 (ms) | p95 (ms) | Max (ms) |
|---|---:|---:|---:|---:|---:|
| **Gateway policy decision only** (`Gateway.check`, judge OFF, `new_payee` transfer) | 50 | 0.46 | **0.46** | **0.48** | 1.63 |
| **Local app startup / `/healthz` readiness** (`TestClient` init + GET `/healthz`) | 7 | 1.29 | **1.45** | **5.41** | 7.05 |
| **Printable audit report generation** (`GET /report`) | 7 | 3.09 | **5.36** | **7.61** | 8.21 |
| **Customer confirm → Officer hold visible** (`/customer/confirm` → `/api/holds?status=pending`) | 7 | 558.03 | **569.38** | **592.56** | 599.01 |
| **Officer decision → Customer completed** (`POST /decide` → mock bank `FT...` → customer `completed`) | 7 | 500.90 | **513.11** | **524.43** | 525.47 |
| **Normal scripted workflow end-to-end** (3 tool calls via real MCP proxy + mock bank) | 7 | 664.68 | **672.91** | **703.67** | 707.25 |

---

## 3. Separating Gateway Processing vs. Application & External Latency

1. **Gateway policy evaluation (`< 0.5 ms` p50/p95):** Deterministic rules (applicable layers by tool/risk) add sub-millisecond overhead per tool call. (The stored 2026-12-24 red-team run in `docs/redteam_results.json` recorded `0.170 ms / 0.443 ms` median/p95 across 214 calls; an audit rerun in a different environment measured `0.461 ms / 1.574 ms` p50/p95, so treat both as environment-dependent prototype measurements. The `0.46 ms` benchmark figure above reflects the heavier `new_payee` transfer check specifically.)
2. **MCP stdio subprocess spawn (`~550–670 ms`):** In the local demo architecture, each customer run spawns fresh Python stdio subprocesses (`sentinelhk.proxy` and `bank.server`). In a persistent server deployment (e.g., long-lived MCP streamable HTTP / pooled service), per-session process startup would not recur on every request.
3. **Hold-poll interval (`~500 ms`):** `sentinelhk/proxy.py` polls SQLite every `0.5 s` (`await anyio.sleep(0.5)`) while waiting for an officer decision, which explains why `officer_decision_to_customer_completed` clusters around `513 ms` median.
4. **Excluded latencies:**
   - **Human review waiting time** (seconds to minutes depending on the bank officer) is excluded.
   - **External LLM inference latency** (for Live AI Agent mode or optional Layer 4 judge) is excluded because no paid external API calls were made during automated benchmarking.

## 4. Limitations

- Measurements reflect single-user local execution on Apple Silicon macOS with SQLite WAL; they are not multi-tenant load-test results or production banking SLAs.
- Existing synthetic red-team evaluation figures in `docs/REDTEAM_REPORT.md` remain untouched and are author-written regression tests, not independent external validation.
