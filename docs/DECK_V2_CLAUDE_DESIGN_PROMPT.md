# Prompt for Claude Design: SentinelHK deck v2 (changes only)

**Before you paste.** Attach `SentinelHK pitch deck.pptx` (or the PDF). For slide 6, also attach two screenshots of the prototype if you have them: the console's **Overview** tab and the phone view at `/m` with a held action. Without them, Claude Design keeps the mock-up and relabels it.

Copy everything below the line.

---

Edit the attached SentinelHK pitch deck (10 slides, 16:9). **Change only what is listed below, and keep everything else exactly as it is**: layout, colours, fonts, icons, spacing, footers and the "Judging focus" pills. Slides 1 and 9 do not change.

Each slide in the file is one flat image with no editable text. For each slide listed below, rebuild it as an editable slide that looks identical to the original apart from the listed changes. Use the original as a pixel reference. Leave the unchanged slides as they are.

**Style of the original (for anything you redraw)**
- Fonts: Space Grotesk Bold for titles and card headings; Inter (Regular, SemiBold, Bold) for body text, labels and pills.
- Colours: navy `#0A1A33` (dark cards, title slide background, headings); a lighter navy `#16305C` (rows inside dark boxes); mid blue `#2A4877`; amber `#FFB547` (accent numbers, highlighted boxes, avatars); light panel `#F3F6FA`; amber tint `#FFF6E5` (highlighted table column); white page background.
- Footer on every content slide: "SentinelHK · Team Northbound · OC-SS-1075" at bottom left, "NN / 10" at bottom right.
- When a box gets more rows, shrink the row height evenly and keep the box the same size. Never let text wrap where the original did not.

**Wording rules (apply to every word you add)**
- Say the controls **map to** HKMA, PCPD and PDPO guidance. Never write "compliant", "complies with", "regulator-ready" or "regulator-approved".
- The audit log is **hash-chained (SHA-256)**. Never write "signed".
- No Hong Kong hosting or deployment claim. Never write "stored in Hong Kong", "hosted in a Hong Kong region", "kept in Hong Kong" or imply the prototype is already deployed inside a bank. Describe it as a self-hosted/local prototype, designed to run inside the bank, with no cloud service needed.
- Test figures are from **191 synthetic cases written by the team**. Always label them that way.
- The dashboard and phone view are a local prototype. Do not imply a mobile app, push alerts or live use at a bank.

## Slide 2: "Banks are rolling out AI agents faster than they can govern them."
- Replace the footnote under the two guidance cards with: "HKMA's ART framework includes an AI training-data platform built with Cyberport and the University of Hong Kong. In Nov 2026 the HKMA followed with a discussion paper on agentic AI governance in banking (comments due 1 Feb 2027)."

## Slide 3: "Built for the person who signs off on every agent."
- In the "With SentinelHK" card, change item 3 from "Full trail exported in one click" to **"Audit report and full trail in one click"**.

## Slide 4: "One gateway between every agent and the bank."
- Change the slide title to **"One gateway in front of the agent's bank tools"** and keep the body scoped to the demo wiring (prototype; the mock-bank server is independently runnable).
- Change the box header to **"SENTINELHK GATEWAY · UP TO SIX CHECKS PER CALL"**, and replace the five rows with these six (bold title, then the description line underneath, with the amber number as now):
  1. **Agent identity register**: Know Your Agent: who it is and what it may do
  2. **Source tracking**: Did the client ask for this, or an email the agent read?
  3. **Policy engine**: Limits, session checks and rules mapped to HKMA and PCPD guidance
  4. **Personal-data masking**: HKID, account and card identifiers masked in outbound/log payloads and tokenised in the live-model request view
  5. **Human approval**: Risky actions wait for an officer, at a desk or on a phone
  6. **Audit log**: Tamper-evident, hash-chained record of gateway decisions
- Change "Works with any model or vendor" to **"Works with any model; agents connect over MCP"**.
- Change the tech-stack line to: **"Tech stack:** Python gateway that sits as an MCP proxy between agents and bank tools · policies written as code · HKID check-digit and card-number (Luhn) checks for data masking · SHA-256 hash-chained audit log"

## Slide 5: "One request, five checkpoints."
- Change the slide title to **"One request, start to finish."** (removes the five-vs-six-checks contradiction).
- ASK A HUMAN box: change the text to **"Officer approves or rejects, at a desk or on a phone"**.
- LOG box: change the text to **"Hash-chained record of gateway decisions; row edits/deletions detected while the local head anchor is intact"**.

## Slide 6: "See every agent action. Approve risky ones from your phone."
- **If two screenshots are attached**, put the Overview screenshot in the left panel and the phone screenshot inside the phone frame on the right, scaled to fit without cropping important figures. Change the labels to **"WEB · LOCAL PROTOTYPE DASHBOARD"** and **"MOBILE · APPROVAL PROTOTYPE"**, remove the "SAMPLE DATA" badge, and add a small grey caption under both panels: **"Prototype screenshots · synthetic data"**.
- **If no screenshots are attached**, keep the mock-up as it is and change its badge from "SAMPLE DATA" to **"DESIGN MOCK-UP · SAMPLE DATA"**.

## Slide 7: "Built for Hong Kong's rules, not generic prompts."
- Change the slide title to **"Built for Hong Kong's guidance, not generic prompts."**
- Middle card: title **"Rules mapped to the guidance"**, text **"Each rule shows the HKMA, PCPD or PDPO guidance it maps to."**
- Bottom card: title **"One-click audit report"**, text **"Chain check, every officer decision and the guidance behind each rule, straight from the log."**
- Table (it becomes seven rows; shrink row height evenly):
  - Add a row right after "Agent identity register": **"Source tracking (who asked for this?)"**, Generic: **No**, SentinelHK: **Yes**.
  - Rename "Regulator-ready audit report" to **"Audit report built from the log"** (No / Yes unchanged).
  - Replace "Data kept in Hong Kong" (Varies / Yes) with **"Self-hosted/local prototype; designed to run inside the bank; no cloud service needed"**, Generic: **Varies**, SentinelHK: **Yes**.
  - Keep the other rows and the footnote.

## Slide 8: "Every control maps to a Hong Kong rule."
- Change the title to **"Every control maps to Hong Kong guidance."**
- Left column: six rows to match slide 4. Each row is a dark control box, an arrow, and a light card with a small grey source line above a bold line:
  1. **Agent identity register** → "HKMA agentic AI discussion paper (Nov 2026) §8" / **"Registry of material AI agents"**
  2. **Source tracking** → "HKMA agentic AI discussion paper §5.2" / **"Intent-anchored accountability"**
  3. **Policy engine** → "HKMA Supervisory Guidance (Oct 2026), Annex A, Principles R5 and T7" / **"Guard against prompt injection; hold outputs for review before they trigger actions"**
  4. **Personal-data masking** → "PCPD agentic AI guidance (Aug 2026), PDPO DPP4" / **"Data minimisation and data security"**
  5. **Human approval** → "HKMA agentic AI discussion paper §7.2" / **"Human oversight and effective intervention"**
  6. **Audit log** → "HKMA agentic AI discussion paper §7.3" / **"Traceability of every action"**
- Replace the footnote with: "HKMA discussion paper, Nov 2026: preliminary views for comment until 1 Feb 2027; it creates no new obligations. The mapping is the team's own and makes no compliance claim."
- Dark box at top right: change the title from "Data kept in Hong Kong" to **"Self-hosted/local prototype"** and the text to **"Designed to run inside the bank; gateway, audit log and token vault need no cloud service. The optional model judge sees masked request/arguments and no known-payee names."** Keep the pin icon.
- Red-team box: keep the heading "RED-TEAM TEST SUITE" and the three cards, with new text:
  - **Prompt-injection attacks stopped: 78 of 78**
  - **Personal-data leak attempts stopped: 37 of 37**
  - **Normal tasks passed: 76 of 76 (0 false blocks)**
  - Caption underneath: **"Prototype v1, 191 synthetic cases written by the team, Dec 2026 (v0 on the same set: 35, 23 and 70). Independent held-out tests are next."**

## Slide 10: "Two founders, one goal: a live bank pilot by June 2027."
- April milestone: keep "Shadow mode" and change the line under it to **"Flag only, already in the prototype"**.

## Before you finish, check
- Only slides 2, 3, 4, 5, 6, 7, 8 and 10 differ from the original.
- No slide contains "compliant", "signed", "regulator-ready", "stored in Hong Kong", "hosted in a Hong Kong region", "kept in Hong Kong", a claim to be deployed inside a bank, or the old figures "19 of 22", "14 of 18" or "0 of 38".
- No text is clipped or wraps where the original did not.

Then export the deck as PPTX and PDF.
