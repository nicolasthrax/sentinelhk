# SentinelHK

**SentinelHK enables banks to deploy AI agents while retaining control over financial actions, customer data, human approval and compliance evidence.**

SentinelHK is an MCP (Model Context Protocol) safety, human-approval, and tamper-evident audit gateway sitting between banking AI agents and bank core tools (payments, customer records, email, and document access). In the demo wiring, the agent's tool calls pass through the proxy, where `Gateway.check` applies up to six deterministic layers (`ALLOW`, `MASK`, `HOLD`, or `BLOCK`); applicable checks depend on tool and risk. `check_approval` uses a separate audited control path that re-validates agent status, scope and client binding before execution. The mock-bank server is independently runnable in this prototype, so the boundary is process wiring rather than a hard security boundary.

- **Team:** Team Northbound (`OC-SS-1075`)
- **Competition:** Cyberport Hong Kong AI Agents Challenge 2026/2027 — Open Challenge (Student Division)
- **Data disclaimer:** **All customers, accounts, emails, balances, and mock-bank transfers in this repository are synthetic. No real customer data or real money movement is used.**

---

## The Problem SentinelHK Solves

When a Hong Kong bank connects an AI wealth or service agent to real banking tools, prompt-level guardrails alone are insufficient:
- An external invoice or spoofed email can silently steer an AI agent to add an unverified payee or redirect statements (indirect prompt injection).
- High-value new-payee transfers require human oversight, clear separation between **customer confirmation**, **officer approval**, and **actual bank execution**, and a tamper-evident hash-chained audit trail (local prototype anchor).
- Sensitive Hong Kong identifiers (HKID, account numbers, card numbers) must be masked before leaving the bank or entering model context.

---

## Architecture

```
  Customer Assistant (/customer)    Officer Console (/) & Mobile (/m)    Demo Centre (/demo)
                │                                  │                             │
                └───────────────────────┬──────────┴─────────────────────────────┘
                                        ▼
                         FastAPI Web Layer (127.0.0.1:8700)
                                        │
        agent/run.py (Deterministic Replay OR Live AI Agent: SCNet / OpenAI / Anthropic)
                                        │ MCP (stdio)
                                        ▼
      SentinelHK MCP Proxy (sentinelhk/proxy.py) ──▶ Gateway.check() (up to six layers; applicable by tool/risk):
        L0 Normalise → L1 Identity/Rules → L2 Provenance → L3 Session → L4 Opt. Judge → L5 Mask
                                        │
               ┌────────────────────────┴────────────────────────┐
               ▼ (ALLOW / MASK / Approved HOLD only)             ▼
      Mock Bank (bank/server.py)                     SQLite WAL + .head.json Anchor
      Synthetic ExampleBank + FT26xxxx refs          audit (SHA-256), holds, confirmations,
                                                     transactions, sessions, agent registry
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for component details and lifecycle separation. In this local prototype, `bank/server.py` is independently runnable; direct bank access is possible outside the demo wiring.

---

## Product Screenshots (Captured from Live Local App, Synthetic Data)

| Customer Assistant — HK$250,000 Confirmation Card | Officer Console — Pending Approval |
|---|---|
| ![Customer Assistant](docs/screenshots/01-customer-assistant.png) | ![Pending Approval](docs/screenshots/03-pending-approval.png) |

| Completed Payment & Masked Receipt (`FT261001`) | Printable Audit & Governance Report (`/report`) |
|---|---|
| ![Completed Payment](docs/screenshots/05-completed-payment.png) | ![Audit Report](docs/screenshots/06-audit-report.png) |

Additional captured views: [Officer Overview](docs/screenshots/02-officer-overview.png), [Mobile Approval Prototype](docs/screenshots/04-mobile-approval.png), and [Traditional Chinese Workflow](docs/screenshots/07-chinese-workflow.png).

---

## Five-Minute Setup

Requires **Python 3.11+** on macOS, Linux, or Windows (WSL). No API key or cloud account is required for offline Deterministic Replay mode.

```bash
git clone https://github.com/nicolasthrax/sentinelhk.git
cd sentinelhk
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
```

---

## Single-Command Competition Demo Launch

Uses an isolated synthetic database (`data/demo.db`) by default so existing `data/sentinel.db` data is never overwritten. Pass `--fresh` only when you explicitly want to reset `data/demo.db`.

```bash
export SENTINEL_OPS_USER="grace.wong"
export SENTINEL_OPS_PASSWORD="demo-ops-pass"             # 1LoD Payment Operations Supervisor
export SENTINEL_COMPLIANCE_USER="compliance-reviewer"
export SENTINEL_COMPLIANCE_PASSWORD="demo-comp-pass"     # 2LoD Compliance Reviewer (read-only)

python -m sentinelhk.cli demo --fresh
```

### Local Application URLs (`127.0.0.1:8700`)
- **Demo Centre:** `http://127.0.0.1:8700/demo` — one-click launchpad, readiness status, and scenario directory
- **Customer Banking Assistant:** `http://127.0.0.1:8700/customer` — ExampleBank AI Wealth Assistant (Chan Tai Man, EN / 繁體中文, all 5 scenarios with HK$250,000 Harbour Academy featured)
- **Officer Console:** `http://127.0.0.1:8700/` — Overview, Pending approvals, Agent register (kill switch), Audit history, and Reports
- **Mobile Approval Prototype:** `http://127.0.0.1:8700/m` — responsive phone-sized approval screen *(prototype, not a deployed bank mobile app)*
- **Reviewer Sign-In:** `http://127.0.0.1:8700/login` — local demonstration roles *(not production bank SSO)*
- **Printable Audit Report:** `http://127.0.0.1:8700/report` (supports `?session_id=S-xxxx`)
- **1-Page Evidence Receipt:** `http://127.0.0.1:8700/receipt/{hold_id}`

### CLI Compatibility (Preserved)
```bash
python -m sentinelhk.cli dashboard
python -m agent.run --scenario new_payee
python -m agent.run --all --auto-decide reject
python -m sentinelhk.cli mode shadow          # pilot observation mode
python -m sentinelhk.cli mode enforce
python -m sentinelhk.cli verify
python -m sentinelhk.cli tamper-demo
python -m sentinelhk.cli report > report.html
```

---

## Deterministic Replay vs. Live AI Agent

SentinelHK clearly distinguishes execution modes in the UI, API (`/api/model/status`), and CLI:
- **Deterministic Replay (`SENTINEL_LLM_PROVIDER=off`, default):** Offline scripted tool-call sequences replayed through the real MCP proxy and mock bank. Clearly labeled as replay, never as autonomous AI reasoning.
- **Live AI Agent (`--mode llm` or Live AI mode in `/customer`):** Supports **SCNet** (Anthropic-style Messages endpoint), **OpenAI-compatible** `/chat/completions`, and **Anthropic Claude**. If live model execution fails or is unconfigured, SentinelHK reports the error explicitly and offers a manual switch to Deterministic Replay — it **never silently substitutes replay**.
- **Optional Layer 4 LLM Judge:** Explicitly gated by `SENTINEL_JUDGE_ENABLED=1` (default **OFF**). Can only raise a verdict to `HOLD`; it fails closed to `HOLD` when configured but unavailable. Its prompt uses masked request/untrusted/argument text and withholds known-payee names.

Inspect configuration without making any paid API call (see [.env.example](.env.example) for placeholder setup):
```bash
python -m sentinelhk.llm check
```

> **Live SCNet status:** Provider integration is verified with stubs; a live credited SCNet execution requires owner API credentials and has not yet been executed in this automated environment (see [docs/MANUAL_STEPS.md](docs/MANUAL_STEPS.md)).

---

## Automated Functional Tests & Measured Results

### Functional Tests
```bash
python -m pytest -q
python -m pytest tests/test_proxy.py -v
```
- **Current result (2026-12-31, macOS arm64, Python 3.12.13):** **175 passed, 0 failed** (including 5 real MCP proxy E2E tests, 12 submission demo tests, and 11 competition-v2 lifecycle & consistency tests). See [docs/FUNCTIONAL_QA_REPORT.md](docs/FUNCTIONAL_QA_REPORT.md).

### Internal Synthetic Regression Suite (191 Cases — Author-Written)
Unchanged from [docs/REDTEAM_REPORT.md](docs/REDTEAM_REPORT.md) (`python -m tests.redteam.run --no-write`):
- Attacks stopped: **78/78** (v0: 35/78) · Leaks stopped: **37/37** (v0: 23/37) · Normal tasks passed untouched: **76/76** (v0: 70/76)
- *Note: These are internal synthetic regression tests written by Team Northbound, not an independent external audit.*

### Measured Local Application Performance (`scripts/benchmark.py`)
Measured on macOS arm64 (Python 3.12.13, `N=7` end-to-end runs, `N=50` gateway checks, judge OFF, excluding human wait and external LLM latency):
- **Gateway policy decision only (`Gateway.check`, `new_payee` transfer):** median **0.46 ms** (p95: 0.48 ms)
- **Normal scripted workflow end-to-end (real MCP proxy + mock bank):** median **672.91 ms** (p95: 703.67 ms)
- **Customer confirm → Officer hold visible:** median **569.38 ms** (p95: 592.56 ms)
- **Officer approval POST → Customer completed:** median **513.11 ms** (p95: 524.43 ms)
- **Printable audit report generation (`GET /report`):** median **5.36 ms** (p95: 7.61 ms)

Full methodology and caveats are in [docs/PERFORMANCE.md](docs/PERFORMANCE.md).

---

## Documentation Index

| Document | Purpose |
|---|---|
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | 3 min 30 sec timed competition presentation script (recorded sample video is 2m29s; see script note) |
| [docs/DEMO_CHECKLIST.md](docs/DEMO_CHECKLIST.md) | Pre-presentation readiness & honesty checklist |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System diagram, modules, and 4-stage transaction lifecycle |
| [docs/COMPETITION_EVIDENCE.md](docs/COMPETITION_EVIDENCE.md) | Claim-to-code-to-test-to-demo evidence matrix |
| [docs/FUNCTIONAL_QA_REPORT.md](docs/FUNCTIONAL_QA_REPORT.md) | Executed tests, environment, unexecuted checks, and caveats |
| [docs/PERFORMANCE.md](docs/PERFORMANCE.md) | Actual measured local benchmarks (gateway vs. end-to-end) |
| [docs/PILOT_READINESS.md](docs/PILOT_READINESS.md) | Prototype maturity boundaries and phased Shadow → Enforce pilot plan |
| [docs/ORIGINALITY_AND_RESOURCES.md](docs/ORIGINALITY_AND_RESOURCES.md) | Authorship, open-source, and AI-assisted disclosure template |
| [docs/MANUAL_STEPS.md](docs/MANUAL_STEPS.md) | Remaining owner verification steps before submission |
| [docs/CHANGELOG_COMPETITION.md](docs/CHANGELOG_COMPETITION.md) | Summary of competition-v2 engineering upgrades |

---

## Known Limitations & Regulatory Disclaimer

- **Illustrative policy & guidance:** The HK$100,000 new-payee threshold (`R21`) is an **illustrative demonstration bank policy**, not an HKMA-mandated limit. *Illustrative mapping to Hong Kong guidance. This prototype does not constitute regulatory certification or legal advice.*
- **Local prototype boundaries:** Single-node SQLite, session-level velocity aggregation (not rolling cross-session 24h), env-configured local demo roles (not bank SSO), unauthenticated local read endpoints, independently runnable mock-bank server (demo wiring, not a hard boundary), and responsive web mobile prototype (`/m`, not a native MDM mobile app).
- **Data-retention boundary:** Identifier patterns (HKID/account/card) are masked in audit arguments, reasons, evidence, model request views, judge prompts and outbound text, and logging masks recursively. Raw customer requests, held-call arguments and the token vault still live in local server-side SQLite tables without encryption-at-rest or a retention/purge schedule; production needs an isolated vault, encryption, and a retention policy.
- **Execution durability:** Approved holds are re-validated for agent status, tool scope, forbidden-tool status and client binding before execution, but `check_approval` does not re-run every policy layer on stored args, hold decision/audit writes and execution claims are not yet a single atomic outbox, and there is no cross-process idempotency key for retried logical instructions. See [docs/PILOT_READINESS.md](docs/PILOT_READINESS.md) for the production pilot roadmap.
