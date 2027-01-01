# SentinelHK — Functional QA Report

## 1. Test Execution Metadata

- **Execution date:** 2026-12-31 (Hong Kong Time, UTC+08:00)
- **Operating system:** macOS (`Darwin 25.5.0`, `arm64`, 8 CPU cores)
- **Python version:** `3.12.13` (`.venv/bin/python`, uv-managed virtual environment)
- **Git branch & base commit:** `submission-fixes` (based on backup commit `f32e552` of the competition-v2 work on `main` at `61db5f0`)
- **LLM execution mode during automated tests:** Offline Deterministic Replay (`SENTINEL_LLM_PROVIDER=off`, `SENTINEL_JUDGE_ENABLED=0`); zero paid external API calls executed.

---

## 2. Baseline Check (Before Changes)

| Command | Outcome | Notes |
|---|---|---|
| `.venv/bin/python -m pip check` | **Not executed** | `.venv` was created with `uv` and does not include the `pip` module (`No module named pip`). Installed distributions were inspected via `importlib.metadata`, revealing that `requirements.txt` was missing `Jinja2==3.1.6` and `python-multipart==0.0.34` (fixed in v2). |
| `.venv/bin/python -m pytest -q` | **154 passed, 0 failed** (10.95 s) | Pre-existing unit, feature, proxy E2E, and submission demo tests. |
| `.venv/bin/python -m pytest tests/test_proxy.py -v` | **4 passed, 0 failed** (7.63 s) | End-to-end real MCP client → SentinelHK proxy → mock bank stdio tests. |

---

## 3. Post-Implementation Functional Test Results

| Command | Passed | Failed | Skipped | Duration |
|---|---:|---:|---:|---:|
| `.venv/bin/python -m pytest -q` | **175** | **0** | **0** | 15.3 s |
| `.venv/bin/python -m pytest tests/test_proxy.py -v` | **5** | **0** | **0** | latest run included above |
| `.venv/bin/python -m pytest tests/test_submission_demo.py -v` | **12** | **0** | **0** | latest run included above |
| `.venv/bin/python -m pytest tests/test_competition_v2.py -v` | **11** | **0** | **0** | latest run included above |
| `.venv/bin/python -m sentinelhk.llm check` | **Passed** | **0** | — | < 1 s |
| `.venv/bin/python -m sentinelhk.cli demo --check-only --port 0` | **Passed** | **0** | — | < 1 s |
| `.venv/bin/python scripts/benchmark.py --runs 7 --json docs/benchmark_results.json` | **Passed** | **0** | — | 14 s |
| `.venv/bin/python scripts/capture_screenshots.py` (live uvicorn + headless Chrome) | **7/7 PNGs** | **0** | — | 16 s |

### New Functional Regression Coverage (`tests/test_competition_v2.py`)
1. Customer interface loading (`/customer`) in EN and Traditional Chinese (`?lang=zh-HK`), all 5 scenarios selectable, `new_payee` featured, clear Deterministic Replay vs. Live AI Agent labelling.
2. Normal banking workflow (`normal`): completes through real MCP proxy + mock bank, consistent `FT...` bank reference across customer status, masked payment receipt, and printable report.
3. Flagship HK$250,000 new-payee workflow (`new_payee`): confirmation card → customer confirmation → SentinelHK `HOLD` (`R21`/`R22`) → customer sees `awaiting_approval` (no receipt yet) → 1LoD officer approval (`grace.wong`) → mock bank completes (`FT...`) → cross-view consistency verified across Customer UI, Officer API, 1-page Evidence Receipt (`/receipt/{id}`), Printable Audit Report (`/report?session_id=...`), and intact SHA-256 chain.
4. Human rejection workflow: officer rejects → customer sees `rejected`, `NOT EXECUTED`, no payment receipt, proof-of-payment email skipped.
5. Hold timeout / pending-review workflow (`SENTINEL_HOLD_TIMEOUT=1`): hold times out → customer sees `pending_review` (never auto-approves, never shows `completed`), no payment receipt, proof-of-payment email skipped.
6. Approved hold with mock-bank failure: officer sees `APPROVED`, bank outcome shows `FAILED`, customer sees `failed` with no payment receipt.
7. Demo Centre (`/demo`) and `cli.demo_readiness()` non-destructive startup checks.
8. Model readiness check (`/api/model/status`): `off`, incomplete `scnet`, configured `scnet` (secret key never leaked, `live_verified` remains `False`), unsupported provider.
9. Live model unavailable error in `/customer`: reports explicit error with no silent fallback and presents explicit **Switch explicitly to Deterministic Replay** control.
10. Mobile approval prototype labelling (`/m`) and real `/api/overview` completed-decision KPIs.

---

## 4. Tests Not Executed (Honest Disclosure)

| Check | Status | Reason |
|---|---|---|
| Clean-machine `python -m pip install -r requirements.txt && python -m pip check` | **Not executed** | Existing `.venv` is uv-managed without `pip`, and this automated environment does not have outbound PyPI network access. |
| Live LLM execution against SCNet (`--mode llm`), OpenAI-compatible API, or Anthropic Claude | **Not executed** | Requires owner API credentials and explicit approval for paid/credited external API calls. Provider client wiring is verified via stubs (`test_features.py`, `test_submission_demo.py`, `test_competition_v2.py`). |
| Automated Playwright / interactive browser click-through suite | **Not executed** | Playwright is not installed in `.venv`. Live browser rendering was visually verified across 7 headless Google Chrome screenshots captured from a live local `uvicorn` instance (`scripts/capture_screenshots.py`). |
| Independent held-out adversarial red-team evaluation | **Not executed** | Planned next step; see `tests/redteam/heldout_template.py`. |

---

## 5. Known Limitations & Remaining Manual Verification

- **Clean install verification:** Run `python -m pip install -r requirements.txt && python -m pip check && python -m pytest -q` on a fresh Python 3.11+ venv with internet access.
- **Live SCNet verification:** Owner must run `python -m sentinelhk.llm models` (free) and an authorised `python -m agent.run --scenario new_payee --mode llm` test before claiming live SCNet verification.
- **Local prototype boundaries:** Single-node SQLite, session-level (not rolling 24-hour cross-session) velocity aggregation, local env-based demonstration reviewer roles (not bank SSO), and responsive web mobile prototype (`/m`, not native MDM banking app).
- **See also:** `docs/MANUAL_STEPS.md` for step-by-step owner verification instructions.
