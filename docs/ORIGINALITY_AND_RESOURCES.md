# Originality, Authorship, and Resources Disclosure (Template)

> **Instructions for Team Northbound (`OC-SS-1075`):** Complete every bracketed `[TODO]` section honestly before submitting to the Cyberport Hong Kong AI Agents Challenge 2026/2027. Do not leave placeholder text in the final submission.

---

## 1. Team-Authored Original Contributions
- **Team Members & Roles:**
  - `[TODO: Name 1 — Role / modules authored]`
  - `[TODO: Name 2 — Role / modules authored]`
  - `[TODO: Add additional members if applicable]`
- **Core Original Design & Code by Team Northbound:**
  - SentinelHK layered (up to six layers, applicable by tool/risk) deterministic MCP safety gateway architecture (`sentinelhk/engine.py`, `sentinelhk/proxy.py`, `sentinelhk/normalize.py`, `sentinelhk/pii.py`, `sentinelhk/injection.py`)
  - Source-tracking provenance checks (`P01–P09`) separating trusted client requests from untrusted external content
  - Tamper-evident SHA-256 hash-chained SQLite audit store with local head anchor (`sentinelhk/store.py`; prototype local file, not WORM)
  - Customer-facing ExampleBank AI Wealth Assistant UI, server-side confirmation card, officer approval console, mobile approval prototype, Demo Centre, and printable audit reports (`sentinelhk/dashboard/`, `sentinelhk/report.py`)
  - Synthetic Hong Kong banking scenarios and internal 191-case regression suite (`bank/`, `agent/`, `tests/`)
  - Illustrative rule-to-guidance mapping for HKMA/PCPD/PDPO references (`sentinelhk/regmap.py`)

## 2. Open-Source Libraries & Frameworks Used
All Python dependencies are listed in `requirements.txt` and used under their respective open-source licences:
- `mcp` (Model Context Protocol Python SDK)
- `fastapi`, `uvicorn`, `starlette`, `pydantic`, `anyio`
- `Jinja2`, `python-multipart`
- `httpx` (HTTP client for OpenAI-compatible endpoints)
- `anthropic` (optional SDK for SCNet Anthropic-style Messages endpoint and Anthropic Claude)
- `pytest` (automated functional test runner)
- Python standard library (`sqlite3`, `hashlib`, `hmac`, `decimal`, `unicodedata`, etc.)

## 3. External APIs & Model Providers
- **Offline mode (default):** Zero external API calls required.
- **Optional Live AI Agent / Layer 4 Judge providers (configurable via env vars):**
  - SCNet (Cyberport competition compute credit — Anthropic-style Messages endpoint) — `[TODO: state whether live SCNet run was executed by the team and which model ID was used]`
  - OpenAI-compatible APIs (optional) — `[TODO: state if used, or "Not used"]`
  - Anthropic Claude (optional) — `[TODO: state if used, or "Not used"]`

## 4. AI-Assisted Development Disclosure
- `[TODO: Honestly disclose any AI coding assistants or design tools used during development, what tasks they assisted with (e.g., boilerplate, refactoring, test scaffolding, documentation), and how team members reviewed, verified, and took ownership of all code.]`

## 5. Synthetic Data Statement
- **100% synthetic data:** All customer names (`Chan Tai Man`, `Lee Mei Ling`), HKIDs (synthetic check-digit test strings), account numbers, balances, emails, invoices, and mock-bank references (`FT26xxxx`) in `bank/data.json`, `agent/scenarios.py`, and `tests/` are invented for demonstration and testing. No real customer data or live banking systems were used.

## 6. Third-Party Public Regulatory & Reference Resources
- HKMA, *Supervisory Guidance for Responsible Adoption of Artificial Intelligence*, Annex A (15 Oct 2026)
- HKMA, *Discussion Paper on Agentic A.I. Governance in the Banking Sector* (Nov 2026)
- PCPD, *Protecting Personal Data Privacy in the Use of Agentic AI* (25 Aug 2026)
- Personal Data (Privacy) Ordinance (Cap. 486), Data Protection Principles

## 7. Outstanding Disclosures / Verification Items Before Submission
- `[TODO: Confirm final live LLM test run status (SCNet / provider, date, model ID)]`
- `[TODO: Confirm whether independent held-out red-team cases were added]`
- `[TODO: Confirm all team members have reviewed and signed off on this disclosure]`
