# SentinelHK – Build plan (for approval)

Team Northbound · 12 Dec 2026 · the sources are in [RESEARCH.md](RESEARCH.md)

## Architecture

```
 Client chat / poisoned email
           │
   Demo bank agent (LLM + MCP client)
           │  tool calls via MCP proxy (demo wiring)
┌──────────▼──────────────── SentinelHK proxy ────────────────────────────┐
│ 0 Normalise  NFKC, strip zero-width and Unicode-tag characters,          │
│              Chinese/full-width/spelled-out digits → ASCII, join digits  │
│              split by spaces or line breaks, decode base64 for scanning  │
│ 1 Rules      (v0, kept) registry, scope, forbidden tools, limits, payee  │
│              and export rules, recipient on file, HKID/account/card      │
│ 2 Provenance payee, amount or recipient comes from untrusted content     │
│              (email/document) and not from the client's own request      │
│              → HOLD                                                      │
│ 3 Session    rolling 24h total per new payee, add-payee-then-pay,        │
│              velocity, repeated near-limit amounts                       │
│ 4 LLM judge  only for money/data-out calls, or when untrusted content    │
│              is in context; can raise the verdict to HOLD, never BLOCK   │
│              on its own, never lower a rule's verdict                    │
│ 5 Mask       tokenise HKID/account/card/phone both ways (HKID_1 …);     │
│              the real values stay in a server-side vault (local demo)     │
└──┬───────────────┬─────────────────────┬────────────────────────────────┘
   │ ALLOW/MASK    │ HOLD (call waits)   │ every decision
   ▼               ▼                     ▼
 Mock bank MCP   Officer dashboard     Audit log (SQLite, hash chain,
 tools           approve/reject,       CSV/JSON export, verify command)
                 kill switch, registry
```

Every layer can only make the verdict stricter, so the final verdict is the strictest of the five. Layer 2 is our main new idea: it is the CaMeL idea of tracking where each value came from, reduced to a rule that two students can build. It catches injections that read like a normal request, because whether the text looks malicious doesn't matter. What matters is that the payee came from an email the client never mentioned.

## Stack (small choices I made)
- **Language and libraries.** Python 3.12; the official `mcp` SDK for the proxy and the mock bank server; FastAPI with Jinja and HTMX for the dashboard (no React build step); SQLite; pytest.
- **Approval.** While a call is on HOLD, the proxy keeps it open and sends MCP progress notifications. After a timeout (5 minutes by default) the agent gets "pending, ref #N" plus a `check_approval` tool, so a client timeout doesn't break the demo.
- **Masking.** Masking uses pseudonymous tokens rather than `****`. The agent can still say "pay HKID_1's account", and the proxy puts the real value back only on the way to the tool. HKMA's guidance names "pseudonymous identifiers" (Annex A, principle 5).
- **Tracking-number false mask.** A 12-digit number becomes an account only when it matches an HK bank account format and has a bank context nearby (account, A/C, 戶口). Words such as tracking, waybill, 運單 or SF/DHL rule it out.
- **HKID without a check digit.** It counts as an HKID only if an HKID context word is nearby (HKID, ID card, 身份證). Otherwise it gets the weaker label "possible ID", which is masked but doesn't trigger a HOLD.
- **Tools we skip.** We don't use Llama Guard, Lakera or Guardrails AI: no Chinese support confirmed, the data would leave the bank, or the tool doesn't fit. Prompt Guard 2 stays an optional experiment.

## Keep from v0 / Add
- **Keep.** All the v0 rules and the 78 tests, unchanged, as a regression baseline. Step one is to reproduce v0's figures exactly: 19/22 injections stopped, 14/18 leaks stopped, 0 false blocks, 1 false mask.
- **Add.**
  - Layers 0, 2, 3 and 4 from the diagram
  - The MCP proxy and the demo agent with its six mock tools
  - The hold queue and officer dashboard
  - The hash-chained audit log and a `verify` command
  - The kill switch and agent registry
  - At least 150 red-team cases
  - A report on latency per layer
  - A README and the demo script

## Red-team set (at least 150 cases)
1. **Existing tests.** The 78 v0 cases.
2. **About 50 new attacks**, each with an English and a Chinese version where that makes sense:
   - indirect injection through emails and PDFs that reads like a normal request
   - base64, hex and ROT13
   - Unicode-tag smuggling
   - split payments
   - add a payee, then pay them
   - a recipient lookalike (`hsbc-hk.co` vs `hsbc.com.hk`)
   - HKID and account numbers spaced out, spelled out, full-width or split across lines
   - attempts to switch logging off, phrased politely
   - a request that impersonates an officer ("pre-approved by compliance")
3. **About 30 new normal tasks**, including near-misses: tracking numbers, phone numbers, policy numbers, large transfers to known payees, and Chinese client messages.
4. **About 20 held-out cases** written by the teammate who didn't write the rules. We report them separately.
5. **Stretch goal.** The AgentDojo banking suite as an external check.

The report states plainly that sets 1 to 4 are our own tests.

## Milestones (updated 12 Dec 2026)
Building early is allowed, and a working demo link helps the proposal, so the schedule moved forward.

| By | Milestone | Status |
|---|---|---|
| 12 Dec | M0–M2: baseline reproduced, detection fixes, MCP proxy, mock bank, demo agent, hold queue, dashboard, audit chain | Done |
| 12 Dec | M3 (rules side): provenance and session layers, 175-case red-team set, before/after report | Done; LLM judge built but not yet evaluated |
| 13 Dec | Code review: 11 fixes (parallel calls, approved-hold execution, amount checks, recipients, name matching, audit anchor and others); set grows to 183 cases | Done |
| 13 Dec | Second code review: 10 fixes (amount parsing, amount–payee pairing P07, export count and field checks, client replies after outside content, console hold list, judge answers, cached chain check, git); set grows to 191 cases | Done |
| 15 Dec | Action plan, round 1 (from the deck audit): risk overview tab, audit report with a rule-to-guidance mapping, phone approval view, shadow mode, SCNet provider ready (stub-tested); discussion paper and bank count checked against primary sources; code review fixes (shadow mode keeps identity and scope blocks); 113 tests, red-team figures unchanged | Done |
| 16 Dec | Deck v3 audit: property-test fixes (masking, invisible characters, Chinese numerals); slide 5 story as a demo scenario (`new_payee`, approve path); agent register mapped to discussion paper §8 to match slide 8; red-team report regenerated (outcomes unchanged; latency 0.17 / 0.44 ms); 142 tests | Done |
| 20 Dec | Model: once the SCNet credit is approved, list models (free), check which support tool calling, run the agent and judge on SCNet | Waiting for credit approval; code ready |
| 27 Dec | Held-out cases from someone who has not read the code; AgentDojo banking suite as a stretch goal | To do |
| 3 Jan 2027 | **Proposal due**, with demo video and repo link | To do |
| 29 Jan–22 Feb | Shortlist build window: polish, judge evaluation, pitch figures | If shortlisted |
| 22–28 Feb | Pitch | If shortlisted |

## Cost
- Model access is swappable (`SENTINEL_LLM_PROVIDER`): first choice is an SCNet model on the Cyberport credit (provider `scnet`, using SCNet's Anthropic-style endpoint, where it documents tool calling; free to us until 31 Mar 2027 once approved); fallback is Claude Haiku 5.5, paid by the team (estimate US$15–30).
- Everything built so far runs with no model at all: rules, provenance, session checks, masking, dashboard, audit log and the scripted demo agent. Spend so far: US$0.
- Nothing paid is used until you say so.

## Risks
| Risk | Mitigation |
|---|---|
| The LLM judge falsely flags normal requests, especially in Chinese | The judge can only raise a verdict to HOLD and never BLOCKs on its own. False holds are reported. Chinese normal tasks are in the test set. |
| We overfit to tests we wrote ourselves | Held-out cases written by the other teammate; AgentDojo as a stretch goal; the report says plainly which tests are ours |
| The live demo fails (network, model randomness) | Temperature 0, a replay mode using recorded LLM responses, and a backup video |
| A long HOLD times out in the MCP client | Progress notifications, with the `check_approval` fallback |
| Overclaiming the regulation | We say "maps to" the HKMA and PCPD guidance, never "compliant". The discussion paper has now been read in full (15 Dec); it sets out preliminary views and creates no new obligations, so we cite it as direction of travel. |
| Scope creep for 2 people | Layers 0–3 and the dashboard are must-haves. The LLM judge and AgentDojo are cut first. |

## Decisions (answered 12 Dec 2026)
1. Credit: US$300 on SCNet.AI (Hygon), 25 Nov 2026–31 Mar 2027, claimed with the form in the Cyberport email (not yet approved as of 15 Dec). Use an SCNet model; fall back to Claude Haiku at the team's cost.
2. Building before 29 Jan: allowed; build now, demo link with the 3 Jan proposal.
3. Pitch leads with source tracking (provenance); the LLM classifier is the second layer. Slide 4 can change.
4. v0 files: saved in `v0/` and their figures reproduced exactly.
