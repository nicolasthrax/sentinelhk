# Prompt: update the SentinelHK pitch deck (paste this into a new session)

You are editing the SentinelHK pitch deck so that every claim matches the prototype in this repository as of 15 Dec 2026. Work carefully: the deck goes to the Cyberport Hong Kong AI Agent Challenge with the proposal due **3 Jan 2027**, and judges can test what it says.

## Files

- Original deck: `SentinelHK pitch deck.pptx`. **Never modify it.** Work on a copy named `SentinelHK pitch deck v2.pptx` in the same folder.
- Repository: `sentinelhk`. Read `README.md`, `docs/RESEARCH.md`, `docs/REDTEAM_REPORT.md` and `sentinelhk/regmap.py` before writing any copy.
- The deck has 10 slides, and **every slide is a single full-bleed PNG with no editable text**: slide N is `ppt/media/image-N-1.png`, 3840×2160. To change a slide you replace its PNG.

## Method

1. Copy the deck, unzip the copy into a scratch folder, and confirm the image-to-slide mapping from `ppt/slides/_rels/slideN.xml.rels` before relying on the file names.
2. For each slide that changes, rebuild it as an HTML page at 1920×1080 CSS pixels, matching the original exactly: sample the navy, amber, grey and background colours from the original PNG (for example by drawing it onto a canvas in headless Chrome and reading pixels), and match the fonts, sizes, spacing, footer (`SentinelHK · Team Northbound · OC-SS-1075`, page number `NN / 10`) and the "Judging focus" pill. Do not restyle anything that is not changing.
3. Render each page with headless Chrome at 2× to get 3840×2160:
   `"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless --hide-scrollbars --window-size=1920,1080 --force-device-scale-factor=2 --screenshot=out.png page.html`
4. Put the original and the new PNG side by side and check them by eye: same margins, same type scale, no clipped or wrapped text that the original did not wrap.
5. Replace only the changed PNGs in the unzipped copy, re-zip it (keep `[Content_Types].xml` first, and use the same file names), and open the result in Keynote or PowerPoint to confirm it opens and every slide shows.
6. Report which slides changed, with a before/after image of each.

Slides 1 and 9 need no change unless noted below.

## Honesty rules (apply to every word)

- Say the controls **map to** HKMA, PCPD and PDPO guidance. Never say "compliant", "complies with" or "regulator-approved". The HKMA discussion paper (Nov 2026) sets out preliminary views for comment until 1 Feb 2027 and creates no new obligations: present it as direction of travel, not as a rule.
- The audit log is **hash-chained (SHA-256)**, not "signed". Do not use the word "signed".
- **No Hong Kong hosting or deployment claim.** The prototype runs on a laptop with SQLite. It needs no cloud service and is designed to run inside a bank, so describe it as a **self-hosted/local prototype; designed to run inside the bank; no cloud service needed**. Never claim it is deployed inside a bank, "hosted in a Hong Kong region" or "stored in Hong Kong".
- Test figures are **v1 on 191 synthetic cases written by the team**. Always label them that way. Never present them as independent.
- The phone approval view and the risk overview exist as a local prototype (`/m` and the Overview tab, no login). Do not imply a mobile app, push alerts or production use.
- All data is synthetic. Any dashboard numbers shown must come from the prototype or be labelled as sample data.

## Slide-by-slide changes

### Slide 2 – "Banks are rolling out AI agents faster than they can govern them."
- Footnote, now "HKMA's ART framework includes an AI training data platform built with Cyberport." Change to: **"HKMA's ART framework includes an AI training-data platform built with Cyberport and the University of Hong Kong. In Nov 2026 the HKMA followed with a discussion paper on agentic AI governance in banking (comments due 1 Feb 2027)."**
  Source: HKMA press release, 15 Oct 2026; HKMA discussion paper, Nov 2026 (both in `docs/RESEARCH.md`).

### Slide 3 – "Built for the person who signs off on every agent."
- "With SentinelHK" item 3, now "Full trail exported in one click". Change to: **"Audit report and full trail in one click"**.
- Everything else stays (the persona is already marked "Illustrative persona").

### Slide 4 – "One gateway between every agent and the bank."
- Slide title: change to **"One gateway in front of the agent's bank tools"** and keep the body scoped to this demo wiring (prototype; the mock-bank server is independently runnable).
- Box header, now "SENTINELHK GATEWAY · EVERY CALL, FIVE CHECKS". Change to **"SENTINELHK GATEWAY · UP TO SIX CHECKS PER CALL"** and use six rows (shrink row height evenly; keep the box size):
  1. **Agent identity register** – Know Your Agent: who it is and what it may do
  2. **Source tracking** – Did the client ask for this, or an email the agent read?
  3. **Policy engine** – Limits, session checks and rules mapped to HKMA and PCPD guidance
  4. **Personal-data masking** – HKID, account and card identifiers masked in outbound/log payloads and tokenised in the live-model request view
  5. **Human approval** – Risky actions wait for an officer, at a desk or on a phone
  6. **Audit log** – Tamper-evident, hash-chained record of gateway decisions
- "Works with any model or vendor" → **"Works with any model; agents connect over MCP"**.
- Tech stack line → **"Tech stack: Python gateway that sits as an MCP proxy between agents and bank tools · policies written as code · HKID check-digit and card-number (Luhn) checks for data masking · SHA-256 hash-chained audit log"**.

### Slide 5 – "One request, five checkpoints."
- Change the title to **"One request, start to finish."** (removes the five-vs-six-checks contradiction).
- ASK A HUMAN box, now "Officer approves or rejects on mobile" → **"Officer approves or rejects, at a desk or on a phone"**.
- LOG box, now "Signed record of all five steps, kept in Hong Kong" → **"Hash-chained record of gateway decisions; row edits/deletions detected while the local head anchor is intact"**.

### Slide 6 – "See every agent action. Approve risky ones from your phone."
The overview and phone view now exist, so replace the mock-up with **real screenshots of the prototype**:
1. In the repo: `source .venv/bin/activate`, `python -m sentinelhk.cli reset`, `python -m sentinelhk.cli dashboard` (leave running).
2. In a second terminal: `python -m agent.run --all --auto-decide reject` to fill the log.
3. Screenshot the **Overview** tab at http://127.0.0.1:8700 (1440 px wide or more) for the left panel.
4. Start `SENTINEL_HOLD_TIMEOUT=300 python -m agent.run --scenario poisoned_email` (it waits for a decision), open http://127.0.0.1:8700/m in a 390×844 viewport, screenshot the held action, then reject it so the agent finishes.
5. Change the section labels to **"WEB · LOCAL PROTOTYPE DASHBOARD"** and **"MOBILE · APPROVAL PROTOTYPE"**, and add a small caption under both: **"Prototype screenshots · synthetic data"**. Remove the "SAMPLE DATA" badge only if every number shown comes from the screenshot.
6. Afterwards run `python -m sentinelhk.cli reset` so the demo database is clean.

If screenshots cannot be made, keep the mock-up and change its badge to **"DESIGN MOCK-UP · SAMPLE DATA"**.

### Slide 7 – "Built for Hong Kong's rules, not generic prompts."
- Change the title to **"Built for Hong Kong's guidance, not generic prompts."**
- Middle card, now "Policies from the regulations / PCPD and HKMA guidance turned into checkable rules." → **"Rules mapped to the guidance / Each rule shows the HKMA, PCPD or PDPO guidance it maps to."**
- Bottom card, now "One-click audit reports / Regulator-ready evidence, built straight from the log." → **"One-click audit report / Chain check, every officer decision and the guidance behind each rule, straight from the log."**
- Table:
  - Add a row after "Agent identity register": **"Source tracking (who asked for this?)" · Generic: No · SentinelHK: Yes**.
  - "Regulator-ready audit report" → **"Audit report built from the log"** (Generic: No · SentinelHK: Yes).
  - "Data kept in Hong Kong" (Varies / Yes) → **"Self-hosted/local prototype; designed to run inside the bank; no cloud service needed" · Generic: Varies · SentinelHK: Yes**.
  - Keep the other rows and the footnote.

### Slide 8 – "Every control maps to a Hong Kong rule."
- Title → **"Every control maps to Hong Kong guidance."**
- Left mapping, six rows to match slide 4 (sources verified against the primary documents; see `docs/RESEARCH.md` and `sentinelhk/regmap.py`):
  1. **Agent identity register** → HKMA agentic AI discussion paper (Nov 2026) §8 · **Registry of material AI agents**
  2. **Source tracking** → HKMA agentic AI discussion paper §5.2 · **Intent-anchored accountability**
  3. **Policy engine** → HKMA Supervisory Guidance (Oct 2026), Annex A Principles R5 and T7 · **Guard against prompt injection; hold outputs for review before they trigger actions**
  4. **Personal-data masking** → PCPD agentic AI guidance (Aug 2026), PDPO DPP4 · **Data minimisation and data security**
  5. **Human approval** → HKMA agentic AI discussion paper §7.2 · **Human oversight and effective intervention**
  6. **Audit log** → HKMA agentic AI discussion paper §7.3 · **Traceability of every action**
- Footnote → **"HKMA discussion paper, Nov 2026: preliminary views for comment until 1 Feb 2027; it creates no new obligations. The mapping is the team's own and makes no compliance claim."**
- Dark box, now "Data kept in Hong Kong / Hosted in a Hong Kong region. Logs and keys stay local." → **"Self-hosted/local prototype / Designed to run inside the bank; gateway, audit log and token vault need no cloud service. The optional model judge sees masked request/arguments and no known-payee names."**
- Red-team box: replace the three figures with v1 results from `docs/REDTEAM_REPORT.md`:
  - **Prompt-injection attacks stopped: 78 of 78**
  - **Personal-data leak attempts stopped: 37 of 37**
  - **Normal tasks passed: 76 of 76 (0 false blocks)**
  - Caption → **"Prototype v1, 191 synthetic cases written by the team, Dec 2026 (v0 on the same set: 35, 23 and 70). Independent held-out tests are next."**
  Re-run `python -m tests.redteam.run --no-write` first and use its numbers if they differ.

### Slide 9 – "Priced per agent. Built to save compliance time."
- No change required. The 149 licensed banks figure is confirmed by the HKMA Annual Report 2025 (Banking Stability chapter). The price is already labelled "Indicative"; keep that label.

### Slide 10 – "Two founders, one goal: a live bank pilot by June 2027."
- Apr milestone, now "Shadow mode / Watch live agents, flag only" → **"Shadow mode / Flag only, already in the prototype"**.

## Done when

- `SentinelHK pitch deck v2.pptx` opens, has 10 slides, and only slides 2, 3, 4, 5, 6, 7, 8 and 10 differ from the original.
- No slide contains "compliant", "signed", "stored in Hong Kong", "hosted in a Hong Kong region", a claim to be deployed inside a bank, or the v0 figures (19 of 22, 14 of 18, 0 of 38).
- Every figure on slides 6 and 8 comes from the prototype or `docs/REDTEAM_REPORT.md`, and is labelled as synthetic and team-written.
