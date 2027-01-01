# SentinelHK — System Architecture

## 1. Overview

SentinelHK is an MCP (Model Context Protocol) safety, approval, and audit gateway positioned between banking AI agents and bank core tools. In the demo wiring, the agent connects to mock-bank tools only through SentinelHK, whose deterministic policy pipeline (up to six layers; applicable checks depend on tool and risk), human-in-the-loop hold workflow, and hash-chained SQLite audit store handle the call. Because `bank/server.py` is independently runnable in this prototype, this is process wiring rather than a hard security boundary.

```
┌─────────────────────────────────────────────────────────────────────────┐
│                       Browser UIs (FastAPI :8700)                       │
│  /demo (Demo Centre) · /customer (ExampleBank AI Wealth Assistant)      │
│  / (Officer Console) · /m (Mobile Prototype) · /report · /receipt/{id}  │
└───────────────────┬─────────────────────────────────┬───────────────────┘
                    │ starts run / polls state        │ reviews holds / reads audit
                    ▼                                 ▼
        ┌───────────────────────┐         ┌────────────────────────┐
        │   agent/run.py        │         │  sentinelhk/store.py   │
        │   Scripted Replay OR  │         │  SQLite WAL + Head     │
        │   Live LLM Provider   │         │  Anchor (.head.json)   │
        │   (SCNet/OpenAI/Anthr)│         │  - audit (SHA-256)     │
        └───────────┬───────────┘         │  - holds + exec status │
                    │ MCP (stdio)         │  - confirmations       │
                    ▼                     │  - transactions        │
        ┌───────────────────────┐         │  - sessions + vault    │
        │   sentinelhk/proxy.py │◀───────▶│  - agents + settings   │
        │   Gateway.check():    │         └────────────────────────┘
        │   up to 6 layers      │
        │   (applicable by tool)│
        │   L0 Normalise        │
        │   L1 Identity & Rules │
        │   L2 Provenance       │
        │   L3 Session Checks   │
        │   L4 Optional Judge   │
        │   L5 PII Masking      │
        └───────────┬───────────┘
                    │ MCP (stdio, ALLOW / MASK / APPROVED holds only)
                    ▼
        ┌───────────────────────┐
        │   bank/server.py      │
        │   Mock ExampleBank    │
        │   (Synthetic data.json│
        │    + FT26xxxx refs)   │
        └───────────────────────┘
```

## 2. Core Components

| Module | Responsibility |
|---|---|
| `sentinelhk/engine.py` | Deterministic policy engine (`Gateway.check`) applying layers L0–L5 as applicable to the tool and risk (early return on `BLOCK`). Produces `ALLOW`, `MASK`, `HOLD`, or `BLOCK` with structured rule IDs (`R01–R41`, `R99`, `P01–P09`, `S01–S06`, `J00–J01`). |
| `sentinelhk/normalize.py` | Unicode canonicalisation, invisible tag-character detection, Chinese/spelled-out digit normalisation, and multi-encoding decoding (Base64, hex, URL, ROT13). |
| `sentinelhk/pii.py` | HKID, HK bank account, and Luhn-validated card detection; reversible token vault (`[ACCT_1]`) for the tokenised live-model request view and tool-call round trip; irreversible partial masking (`012-***-**5432`) for outbound text and audit/log payloads. Raw values remain in server-side session state in this prototype. |
| `sentinelhk/injection.py` | Prompt-injection pattern scanning across English, Traditional/Simplified Chinese, and Cantonese over decoded text views. |
| `sentinelhk/proxy.py` | MCP stdio proxy that validates tool schemas, enforces verdicts, blocks `BLOCK` calls, holds `HOLD` calls with progress updates, routes `check_approval` through an audited control path, executes approved holds at most once (`claim_hold`) after re-checking agent status, tool scope, forbidden-tool status and client binding, and records structured mock-bank outcomes (`SUCCESS`, `FAILED`, `NOT EXECUTED`, `UNKNOWN`). |
| `sentinelhk/store.py` | SQLite WAL persistence for SHA-256 hash-chained `audit` rows (head anchor in the local `<db>.head.json` file; missing anchor or rows beyond the anchor fail verification), `holds`, server-side customer `confirmations`, structured `transactions`, `sessions`, `agents` registry, and `settings` (enforce vs shadow mode). Audit payloads mask identifier patterns; raw session and held-call data remain server-side without encryption-at-rest or retention purge in this prototype. |
| `sentinelhk/llm.py` | Swappable LLM adapter (`scnet`, `openai`, `anthropic`, `off`), non-sensitive `readiness()` check, and optional Layer 4 judge (explicitly gated by `SENTINEL_JUDGE_ENABLED`, default OFF; fails closed when unavailable; prompt masks request/untrusted/argument text and withholds known-payee names). |
| `sentinelhk/regmap.py` | Display-time illustrative mapping from rule IDs to Hong Kong guidance (HKMA Oct 2026 Supervisory Guidance, HKMA Nov 2026 Discussion Paper, PCPD Aug 2026 guidance, PDPO DPPs). |
| `sentinelhk/report.py` | Printable HTML audit report (`GET /report`, optional `?session_id=...`) and 1-page A4 Transaction Evidence Receipt (`GET /receipt/{hold_id}`). |
| `sentinelhk/dashboard/` | FastAPI application serving `/demo`, `/customer`, `/`, `/m`, `/login`, `/report`, `/receipt/{hold_id}`, and JSON APIs. |
| `agent/run.py` & `agent/scenarios.py` | Bounded banking assistant runner supporting both **Deterministic Replay** (`scripted`) and **Live AI Agent** (`llm`) modes, with no silent fallback from live to scripted on failure. |
| `bank/server.py` & `bank/data.json` | Synthetic ExampleBank MCP tool server generating mock `FT26xxxx` transaction references. |

## 3. Separation of Transaction Lifecycle States

SentinelHK explicitly separates four distinct governance records so presentation text never substitutes for verified execution:
1. **Customer Confirmation** (`confirmations` table): recorded server-side via CSRF-protected `/customer/confirm/{run_id}` with integer minor units (`Decimal` at display boundary); the AI model cannot create or alter it.
2. **Gateway Policy Verdict** (`audit` + `holds` tables): deterministic decision (`ALLOW`, `MASK`, `HOLD`, `BLOCK`).
3. **Human Officer Decision** (`holds.status`, `holds.officer`, `holds.note`): recorded by an authenticated 1LoD Operations Supervisor (`operations` role); 2LoD Compliance Reviewers (`compliance` role) are strictly read-only (`403`).
4. **Mock-Bank Execution Outcome** (`holds.exec_status`, `holds.exec_ref`, `transactions` table): classified from the actual mock-bank response (`SUCCESS` with `FT...` reference, `FAILED`, `NOT EXECUTED`, or `UNKNOWN`). A completed payment receipt is shown to the customer **only** when mock-bank execution returns `SUCCESS`.
