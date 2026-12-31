# SentinelHK — Live Demo & Recording Checklist

Use this checklist 15 minutes before presenting or recording for the Cyberport Hong Kong AI Agents Challenge 2026/2027.

## 1. Environment & Launch
- [ ] Activate virtual environment (`source .venv/bin/activate`).
- [ ] Export local demonstration reviewer credentials (never hardcode in files):
  ```bash
  export SENTINEL_OPS_USER="grace.wong"
  export SENTINEL_OPS_PASSWORD="demo-ops-pass"
  export SENTINEL_COMPLIANCE_USER="compliance-reviewer"
  export SENTINEL_COMPLIANCE_PASSWORD="demo-comp-pass"
  ```
- [ ] Decide mode explicitly and disclose it:
  - **Offline Deterministic Replay (default):** `export SENTINEL_LLM_PROVIDER=off`
  - **Live AI Agent (only if authorised & verified beforehand):** set `SENTINEL_LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL` and verify `python -m sentinelhk.llm check` shows `ready: true`.
- [ ] Verify Layer 4 judge is off unless intentionally demonstrating it: `export SENTINEL_JUDGE_ENABLED=0`.
- [ ] Start isolated demo server without touching `data/sentinel.db`:
  ```bash
  python -m sentinelhk.cli demo --fresh
  ```
- [ ] Confirm startup banner prints `Audit chain: INTACT (0 rows)` and all 6 local URLs.

## 2. Browser Tabs Ready (No Terminal Switching Needed)
- [ ] Tab 1: Demo Centre — `http://127.0.0.1:8700/demo`
- [ ] Tab 2: Customer Assistant — `http://127.0.0.1:8700/customer`
- [ ] Tab 3: Officer Console — `http://127.0.0.1:8700/` (sign in at `/login` as `grace.wong`)
- [ ] Tab 4: Mobile Approval Preview — `http://127.0.0.1:8700/m` (optional DevTools mobile emulation at `390×844`)
- [ ] Tab 5: Printable Audit Report — `http://127.0.0.1:8700/report`

## 3. Functional Smoke Checks (Before Judges Arrive)
- [ ] Verify `/healthz` returns `ok`.
- [ ] Confirm Officer Console shows `Payment Operations Supervisor (1LoD) (grace.wong)` and green `Audit chain intact`.
- [ ] Confirm `/customer` displays ExampleBank branding, Chan Tai Man (`C001`), and clearly labels **Synthetic-Data Demonstration** and **Deterministic Replay** vs **Live AI Agent**.
- [ ] Confirm no real credentials, API keys, or personal data appear in any browser tab, terminal window, or bookmark bar.

## 4. Honesty & Compliance Reminders
- [ ] State clearly whether footage is **Live AI Agent** or **Deterministic Replay**.
- [ ] Refer to the HK$100,000 new-payee limit as an **illustrative demonstration bank policy**, not an HKMA-mandated limit.
- [ ] Describe `/m` as a **responsive mobile approval prototype**, not a deployed bank mobile app.
- [ ] Describe `/login` as **local demonstration roles — not production bank SSO**.
- [ ] Describe regulatory mappings as **illustrative mapping to Hong Kong guidance**, not regulatory certification or legal advice.
