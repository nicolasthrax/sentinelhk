# SentinelHK — Remaining Manual Steps for Team Owner

Every automated engineering task that can be performed locally without paid external credentials or remote git pushes has been completed. The following manual steps require the repository owner / team before the **3 January 2027 (23:59 HKT)** submission deadline.

---

## 1. Authorised Live LLM Verification (SCNet / OpenAI-Compatible / Anthropic)
*Status: Requires Owner Action (no API credentials are stored in this repo and no paid API calls were executed).*

To verify Live AI Agent mode (`--mode llm` and `/customer` Live AI Agent mode) with your Cyberport SCNet credit:

```bash
source .venv/bin/activate
export SENTINEL_LLM_PROVIDER=scnet
export LLM_API_KEY="YOUR_SCNET_API_KEY"

# Step 1: List available model IDs (free, no tokens charged)
python -m sentinelhk.llm models

# Step 2: Select a verified tool-calling model ID and run readiness check (no paid call)
export LLM_MODEL="YOUR_VERIFIED_TOOL_CALLING_MODEL_ID"
export SENTINEL_JUDGE_ENABLED=0
python -m sentinelhk.llm check

# Step 3: Run one authorised live-model scenario (start dashboard first in Terminal 1)
python -m agent.run --scenario new_payee --mode llm
```

After a real permitted live run succeeds, record the date, provider, model ID, and observed behaviour in `docs/FUNCTIONAL_QA_REPORT.md` and `docs/ORIGINALITY_AND_RESOURCES.md`.

## 2. Clean-Environment `pip install` Verification
*Status: Requires Owner Action (the workspace `.venv` was built with `uv` without `pip` installed inside `.venv`, and the automated environment has no outbound PyPI network access).*

On a clean machine with Python 3.11+ and internet access, run:

```bash
python3 -m venv .venv-clean
source .venv-clean/bin/activate
python -m pip install -r requirements.txt
python -m pip check
python -m pytest -q
python -m pytest tests/test_proxy.py -v
```

Confirm all packages (including the newly added `Jinja2==3.1.6` and `python-multipart==0.0.34`) install cleanly and `pip check` reports zero broken dependencies.

## 3. Complete `docs/ORIGINALITY_AND_RESOURCES.md`
Fill in every `[TODO]` section in `docs/ORIGINALITY_AND_RESOURCES.md` with honest team member names, role attribution, AI-assisted development disclosures, and live LLM test notes.

## 4. Review & Merge Working Branch (`feature/competition-ready-v2`)
All competition-v2 changes have been made on branch `feature/competition-ready-v2` without touching `main` or pushing to GitHub:

```bash
git status
git diff main --stat
# Review changes, commit when ready, and merge/push only when approved by the team.
```

## 5. Pitch Video Recording & Rehearsal
- Follow `docs/DEMO_CHECKLIST.md` and `docs/DEMO_SCRIPT.md` (3 min 30 sec).
- Clearly label whether each demo segment uses **Live AI Agent** or **Deterministic Replay**.
- Inspect `docs/screenshots/` (or recapture at preferred browser zoom if desired) before dropping into the pitch deck.
