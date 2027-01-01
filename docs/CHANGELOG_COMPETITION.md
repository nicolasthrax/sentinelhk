# SentinelHK — Competition Readiness Changelog (v2)

Branch: `feature/competition-ready-v2` · Date: 24 December 2026

## P0 — Workflow Reliability & Structured Transaction Outcomes
- **Fixed `if_approved` safety gap in `agent/run.py`:** Follow-up proof-of-payment emails and "Done" replies are now skipped not only on officer `REJECTED`, but also on hold timeout (`HELD for bank officer review`), `BLOCKED`, `Transfer failed`, and bank execution failures (`NOT EXECUTED` / `EXEC_FAILED`).
- **Added structured `transactions` table in `sentinelhk/store.py` & `sentinelhk/proxy.py`:** Both direct `ALLOW`/`MASK` banking actions (e.g., Scenario 1 HK$18,000 rent) and approved holds now persist structured `exec_status` (`SUCCESS`, `FAILED`, `NOT EXECUTED`, `UNKNOWN`) and mock-bank references (`FT26xxxx`) in SQLite.
- **Explicit customer-visible transaction states:** `customer.py` now derives structured `tx_status` (`processing`, `awaiting_confirmation`, `awaiting_approval`, `approved`, `completed`, `rejected`, `pending_review`, `failed`, `cancelled`, `error`) strictly from authoritative SQLite records, and generates a masked payment receipt **only** when mock-bank execution returns `SUCCESS`.
- **Cross-view reference consistency:** Consistent `Session ID`, `Hold #`, and `Bank Ref (FT...)` across Customer Assistant, Officer Console (`/api/holds`), 1-page Evidence Receipt (`/receipt/{hold_id}`), and Printable Audit Report (`/report`).
- **Fixed `requirements.txt`:** Added missing `Jinja2==3.1.6` and `python-multipart==0.0.34` required by FastAPI templates and forms.

## P0 — Polished Customer-Facing Banking Assistant (`/customer`)
- Rebuilt `/customer` as a Hong Kong digital wealth banking experience (**ExampleBank · AI Wealth Assistant**, synthetic customer **Chan Tai Man**) with chat bubbles, structured status banner, Transaction Summary & Confirmation Card, masked Completed Payment Receipt, collapsible internal technical trace, and New Demo Session control.
- Added all 5 demo scenarios (`new_payee` featured flagship HK$250,000, `normal`, `poisoned_email`, `chinese`, `hidden`).
- Removed external `unpkg.com` HTMX CDN dependency so `/customer` works 100% offline using lightweight local JS while preserving polling and CSRF contracts.
- Added unmistakable **Live AI Agent** vs. **Deterministic Replay** labelling, explicit error reporting on LLM failure, and a one-click **Switch explicitly to Deterministic Replay** recovery button (no silent fallback).
- Added English / Traditional Chinese (`EN` / `繁體中文`) switch.

## P0 — Officer Console (`/`) & Mobile Approval Prototype (`/m`)
- Restyled Officer Console and Mobile view with a restrained Hong Kong enterprise banking palette (deep navy `#0B1B34`, emerald/teal accent `#0F7A5A`, amber pending `#A85A00`, red rejected/blocked `#B42318`, light `#F5F7FA` canvas; removed external font CDN dependency).
- Updated navigation to `Overview`, `Pending approvals`, `Agent register`, `Audit history`, `Reports`, plus direct links to `Demo centre`, `Customer assistant`, `Mobile preview`, and `EN / 繁中` toggle.
- Added 5-second executive summary strip on hold cards (Action, Amount & Currency, Payee, Customer Confirmation status, Time Waiting), explicit illustrative HK$100,000 bank policy callout, and separated 1LoD Officer Decision from Mock-Bank Execution in decided history.
- Enriched `/api/overview` with real `decided_total`, `approved_total`, and `rejected_total` counts; clearly labeled `/m` as a responsive mobile approval prototype.

## P0/P1 — Model Readiness, Competition Demo Centre (`/demo`), & Single-Command Launch
- Added non-sensitive `llm.readiness()` check, `GET /api/model/status`, `python -m sentinelhk.llm check`, and placeholder-only `.env.example`.
- Created Competition Demo Centre at `GET /demo` showing live readiness, gateway mode, model mode, audit chain status, one-click view links, all 5 scenarios, and non-destructive startup instructions.
- Added `python -m sentinelhk.cli demo [--port 8700] [--db PATH] [--fresh] [--check-only]`, defaulting to isolated `data/demo.db` so `data/sentinel.db` is never overwritten.

## P1 — Enhanced Printable Audit Report, Benchmarks, Tests, & Docs
- Upgraded `GET /report` with optional `?session_id=...` filtering, Report Reference (`RPT-...`), Hong Kong Time (`HKT`), Chronological Action Timeline, Mock-Bank Transaction Outcomes table, illustrative bank policy descriptions, and required non-certification disclaimer.
- Added 10 new functional regression tests in `tests/test_competition_v2.py`; with later audit-fix regressions the suite now has 11 competition-v2 tests and **175 passing tests** in total, 0 failures (2026-12-31).
- Added reproducible local benchmark `scripts/benchmark.py` and documented actual measurements in `docs/PERFORMANCE.md`.
- Created/updated full competition documentation suite under `docs/` and polished `README.md`.
