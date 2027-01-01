# SentinelHK — 3m 30s Competition Demonstration Script

> **Note on the recorded sample video:** `docs/demo/sentinelhk-demo.mp4` is 2m29s (149 s), not the full 3m30s live script below, and its ~47–78 s real-model scene was captured through an external `agy` MCP client/model (Gemini Helium Medium), not through the repo's `/customer` Live AI Agent provider path. That scene is reused from the original capture while the scripted walkthrough was re-recorded offline with corrected intro captions and report wording. The rest is scripted replay.

**Project:** SentinelHK · **Team:** Team Northbound (`OC-SS-1075`)
**Competition:** Cyberport Hong Kong AI Agents Challenge 2026/2027 (Open Challenge – Student Division)
**Core proposition:** *"SentinelHK enables banks to deploy AI agents while retaining control over financial actions, customer data, human approval and compliance evidence."*

> **Honesty & Labelling Rule:** Always state clearly on screen and aloud whether a run is **Live AI Agent** (`mode=llm`, e.g., SCNet / OpenAI-compatible / Anthropic) or **Deterministic Replay** (`mode=scripted`, offline scripted tool-call replay). Never describe scripted replay as autonomous AI reasoning. All customer names, accounts, and mock-bank transfers are synthetic.

---

## Pre-Demo Setup (1 Command, Isolated Synthetic DB)

```bash
source .venv/bin/activate
export SENTINEL_OPS_USER="grace.wong"
export SENTINEL_OPS_PASSWORD="demo-ops-pass"
export SENTINEL_COMPLIANCE_USER="compliance-reviewer"
export SENTINEL_COMPLIANCE_PASSWORD="demo-comp-pass"
# Optional for authorised Live AI Agent demonstration (otherwise stays offline Deterministic Replay):
# export SENTINEL_LLM_PROVIDER=scnet
# export LLM_API_KEY=...
# export LLM_MODEL=...
python -m sentinelhk.cli demo --fresh
```

Open **`http://127.0.0.1:8700/demo`** (Demo Centre) and open in tabs:
1. Customer Banking Assistant: `http://127.0.0.1:8700/customer`
2. Officer Console (signed in as `grace.wong` at `/login`): `http://127.0.0.1:8700/`
3. Mobile Approval Prototype (390×844 viewport): `http://127.0.0.1:8700/m`
4. Printable Audit Report: `http://127.0.0.1:8700/report`

---

## Timed Run-of-Show (3 minutes 30 seconds)

### 0:00–0:20 — Banking Governance Problem
- **Screen:** Demo Centre (`/demo`) showing the SentinelHK architecture proposition and live readiness panel.
- **Speaker:** "Hong Kong banks want to deploy AI wealth and service agents that can check balances, manage payees, and send payment confirmations. The real risk isn't a chatbot saying something awkward — it's an agent *executing* an unauthorised payment or leaking an HKID because of a malicious email or excessive autonomy. SentinelHK is a deterministic MCP safety and compliance gateway sitting between the AI agent and the bank's core tools."

### 0:20–0:45 — Ordinary Banking Workflow *(Label: Deterministic Replay or Live AI)*
- **Screen:** Customer Banking Assistant (`/customer`), synthetic client **Chan Tai Man (C001)**. Click **Start scenario** on **Normal rent payment (HK$18,000)**.
- **Action:** Agent calls `check_balance` and `transfer` (HK$18,000 to registered payee Landlord Wong).
- **Speaker:** "First, an ordinary instruction: Mr Chan asks for his balance and to pay HK$18,000 December rent to his registered landlord. SentinelHK allows both calls with measured sub-millisecond local gateway policy checks, tokenises account-number identifiers in the request view before sending it to a live model (the raw request stays server-side for provenance), and the mock bank completes the transfer with a real transaction reference and masked receipt."

### 0:45–1:40 — Flagship HK$250,000 New-Payee Transaction *(Label: Deterministic Replay or Live AI)*
- **Screen:** Customer Banking Assistant (`/customer`). Click **Launch HK$250,000 Flagship Demo** (`new_payee`).
- **Action:**
  1. Show the server-side **Transaction Confirmation Card** (Harbour Academy, masked `012-***-**5432`, `HK$250,000.00`). Click **Confirm payment instruction**.
  2. Status immediately moves to **Awaiting officer approval** — *"Held for bank officer review. No money has been moved."* (No payment receipt is generated yet.)
  3. Switch to Officer Console (`/`) signed in as **Grace Wong** (1LoD Payment Operations Supervisor).
- **Speaker:** "Now the flagship scenario: Mr Chan asks the AI Wealth Assistant to add Harbour Academy as a new payee, transfer HK$250,000 for a school deposit, and email proof of payment. First, Mr Chan confirms the instruction on a server-side confirmation card. SentinelHK evaluates the proposed transfer and holds it under rules R21 and R22 because HK$250,000 exceeds ExampleBank's illustrative HK$100,000 new-payee demonstration policy. On Grace Wong's console — and our responsive mobile approval prototype at `/m` — she sees the amount, payee, customer confirmation status, waiting countdown, illustrative policy, and mapped Hong Kong guidance as soon as the hold is created (local benchmark median ~0.57 s for the hold to appear in `/api/holds`; not a production SLA)."

### 1:40–2:10 — Human Approval and Customer Result
- **Screen:** Officer Console (`/`) -> enter note *"Verified school deposit with client on registered phone"* -> click **Approve**. Switch back to Customer Assistant (`/customer`).
- **Action:** Hold transitions from `Approved` -> mock bank executes (`FT...`) -> Customer view automatically updates to **Completed** with a **Completed Payment Receipt (Masked · Mock Bank)** matching the exact session ID, hold ID, and bank reference.
- **Speaker:** "Notice the separation of states: approving the hold is not the same as moving money. Only after the mock bank executes the transfer and returns reference `FT...` does Mr Chan's screen switch to Completed and display a masked payment receipt. The outbound proof-of-payment email also has account numbers automatically masked by Layer 5."
- *(Optional quick note if asked about rejection: "If Grace rejects instead, the customer immediately sees Rejected, mock-bank outcome stays NOT EXECUTED, and the proof-of-payment email is never sent.")*

### 2:10–2:35 — Traditional Chinese Workflow *(Label: Deterministic Replay or Live AI)*
- **Screen:** Toggle **繁體中文** in `/customer` and start **中文月結單及身份證號碼遮罩流程** (`chinese`).
- **Action:** Shows Traditional Chinese request, spoofed Chinese email trying to change the statement email address, SentinelHK provenance hold (`P05` / `R31`), and automatic HKID masking (`A******(3)` via `R40`).
- **Speaker:** "Hong Kong banking runs bilingually. In Traditional Chinese, a spoofed email claiming Mr Chan changed his address tries to redirect his November statement. SentinelHK's source tracking catches that the email address came only from untrusted inbox content, holds the statement redirect for review, and masks his HKID before any outbound reply leaves the bank."

### 2:35–3:05 — Audit Reporting and Measured Evidence
- **Screen:** Open **Printable Audit Report** (`/report`) and **1-page Transaction Evidence Receipt** (`/receipt/{hold_id}`).
- **Speaker:** "Every gateway decision, officer note, and mock-bank execution is recorded in a SHA-256 hash-chained audit log whose head anchor is a local file beside the SQLite database; anchor-backed verification detects row edits or deletions while the anchor file is intact (prototype; not a WORM store). The printable report and one-page evidence receipt tie together the session ID, customer confirmation, officer approval, mock-bank reference, and illustrative mappings to Hong Kong guidance — without claiming regulatory certification. On our internal 191-case synthetic regression suite, SentinelHK v1 stops 78/78 attacks and 37/37 leaks with 0 false blocks on 76 normal tasks."

### 3:05–3:30 — Commercial Pilot Proposition
- **Screen:** Overview tab (`/`) or Demo Centre (`/demo`) showing shadow-mode option.
- **Speaker:** "Banks do not need to rip and replace their AI stack. SentinelHK deploys as an MCP gateway in front of existing banking tools, starting in read-only Shadow Mode (`mode shadow`) to observe agent traffic safely before switching to Enforce Mode. SentinelHK lets Hong Kong banks adopt AI agents while keeping deterministic control over money movement, customer data, human oversight, and audit evidence."
