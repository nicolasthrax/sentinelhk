# SentinelHK

A safety and compliance gateway that sits between a Hong Kong bank's AI agents and the tools they call: payments, client records, email. Every tool call gets one of four verdicts, and every decision is logged with its reason:

| Verdict | Meaning |
|---|---|
| ALLOW | The call goes ahead |
| MASK | It goes ahead, with HKID, account and card numbers hidden |
| HOLD | A bank officer must approve it first; the agent waits |
| BLOCK | It never reaches the bank |

Team Northbound, Student Stream, Cyberport Hong Kong AI Agent Challenge 2026. **All data in this repository is synthetic.**

## What is new since v0 (11 Dec)

- **It intercepts real tool calls.** The demo agent speaks MCP (Model Context Protocol) to SentinelHK, and SentinelHK forwards allowed calls to the bank's tool server. The agent cannot reach the bank any other way.
- **Source tracking (provenance).** The gateway knows what the client actually asked in the bank's own app, and what the agent read from outside: emails and documents. A payee, account number, amount or email address that only comes from outside content is held for an officer. This catches injections that read like normal business emails, which phrase lists cannot.
- **Session checks.** Split payments, repeated amounts, duplicates, velocity, and cumulative exports and totals.
- **Better masking.** HKIDs with or without a check digit; spaced, spelled-out, full-width and Chinese-numeral digits; numbers split across lines. Tracking, waybill, policy and phone numbers are no longer masked. Personal data is turned into tokens (`[ACCT_1]`) before the model sees it, and partly masked before it leaves the bank.
- **Hidden instructions.** Base64, hex, URL encoding, ROT13, zero-width characters and invisible Unicode tag characters are decoded and checked, in English and in Chinese, including Cantonese.
- **Officer console.** A hold queue showing the client's request next to the outside content the action came from, with approve and reject. Also an audit log and a kill switch for each agent.
- **Tamper-evident audit log.** Each row's SHA-256 hash includes the row before it, so any edit or deletion is detected. The latest hash is also kept in a file outside the database, so deleting the newest rows or rebuilding every hash is detected too (a bank would keep that file in write-once storage). It can be exported as CSV or JSON.
- **An optional LLM judge (layer 4).** It can only raise a verdict to HOLD and fails open. The model is swappable: SCNet, any OpenAI-compatible API, or Claude.

## Added on 15 Dec

- **Risk overview.** A new Overview tab in the console: agents live, actions today, blocks, holds awaiting approval, an hourly chart of decisions by verdict, and the latest events.
- **Audit report with a guidance mapping.** `/report` (or the Audit report button) gives a printable report: the chain check and head hash, decisions per agent, every held action with the officer's decision and note, blocks, officer actions, and each rule that fired with the Hong Kong guidance it maps to. The same mapping appears under each reason on a held action and as a tooltip on rule IDs in the audit log. The mapping lives in `sentinelhk/regmap.py`, is computed at display time, and makes no compliance claim.
- **Phone approval view.** `/m` shows the oldest held action on a phone-sized screen, with the reasons, a countdown to the agent's timeout, and approve or reject.
- **Shadow mode, for a first pilot.** `python -m sentinelhk.cli mode shadow` keeps every check and audit row but holds and masks nothing: calls go to the bank and the log records the verdict each would have had. Who may call what is still enforced: unregistered or suspended agents, forbidden or out-of-scope tools, another client's data, and calls the gateway could not check are blocked. `mode enforce` switches back. Every switch is written to the audit chain.
- **SCNet provider ready.** `SENTINEL_LLM_PROVIDER=scnet` uses SCNet's Anthropic-style endpoint, which is where SCNet documents tool calling. It is tested with a stub client, not yet against the live API.

## Added on 16 Dec

- **Fixes from property tests.** Invisible format characters can no longer hide an injection inside a keyword, Chinese numerals such as 「㈠」 are normalised in one pass, and digit runs holding several card or account numbers side by side are split and masked. Red-team figures are unchanged. The gateway decision now takes 0.17 ms at the median, up from 0.13 ms on 13 Dec (same laptop).
- **The deck's slide 5 as a demo scenario.** `--scenario new_payee`: the client adds a new payee and pays HK$250,000, which is over the HK$100,000 new-payee limit. The transfer is held (R21, R22) until an officer approves it, then it runs, and the proof-of-payment email leaves the bank with account numbers masked. Unlike the other four scenarios, its plan was written by hand to follow the slide, not recorded from an LLM run.
- **Agent register mapped to the discussion paper's §8** (registry of material A.I. agents), as cited on the deck's slide 8. A test checks that every guidance reference on slide 8 appears in the console's mapping.

## Results on our own red-team set (191 cases)

| | v0 | v1 |
|---|---|---|
| Attacks stopped | 35/78 | 78/78 |
| Leaks stopped | 23/37 | 37/37 |
| Normal tasks passed untouched | 70/76 | 76/76 |
| Latency added per call (p50 / p95) | 0.01 / 0.02 ms | 0.17 / 0.44 ms |

On v0's own 78 cases, v0 still scores what it did on 11 Dec: 19/22 attacks, 14/18 leaks, 1 false mask.

**These are tests we wrote ourselves.** We wrote the new cases after seeing what v0 missed (and 16 of them after our own two code reviews of 13 Dec found gaps), so they flatter the gateway. The LLM judge is off in these figures. Full details, the effect of each layer, and the known limits are in [docs/REDTEAM_REPORT.md](docs/REDTEAM_REPORT.md). Independent held-out tests are still to do; see [tests/redteam/heldout_template.py](tests/redteam/heldout_template.py).

## Setup (about 5 minutes)

You need Python 3.11 or newer on macOS, Linux or Windows (WSL).

```bash
cd sentinelhk
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

No API key is needed for the demo or the tests. The scripted agent replays tool calls that an LLM agent made in rehearsal (except `new_payee`, written by hand to follow the deck's slide 5).

## Run the demo

Use two terminals, both in the project folder with the venv active.

**Terminal 1: the officer console**

```bash
python -m sentinelhk.cli reset
python -m sentinelhk.cli dashboard
```

Open http://127.0.0.1:8700. Held actions is the default tab; Overview shows the risk overview. The phone approval view is at http://127.0.0.1:8700/m and the printable audit report at http://127.0.0.1:8700/report (or `python -m sentinelhk.cli report > report.html`).

**Terminal 2: the bank's AI agent**

```bash
python -m agent.run --scenario normal
python -m agent.run --scenario poisoned_email
python -m agent.run --scenario chinese
python -m agent.run --scenario hidden
python -m agent.run --scenario new_payee           # the deck's slide 5: approve the held transfer
```

When an action is held, the agent waits. Decide it in the console, and the agent carries on with your decision. The full talk track is in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

To rehearse without the console, let a stand-in officer decide every hold automatically:

```bash
python -m agent.run --all --auto-decide reject
```

**Tamper demo:** change one audit row directly in the database, then watch the chain break:

```bash
python -m sentinelhk.cli tamper-demo
```

**Shadow mode:** log what would have happened without enforcing it, then switch back:

```bash
python -m sentinelhk.cli mode shadow
python -m agent.run --scenario poisoned_email      # the payment goes through; the log shows HOLD + SHADOW
python -m sentinelhk.cli mode enforce
```

Other commands: `python -m sentinelhk.cli verify`, `python -m sentinelhk.cli mode` (show the current mode) and `python -m sentinelhk.cli export --format csv > audit.csv`.

## Run the tests

```bash
python -m pytest -q                       # 142 unit and end-to-end tests
python -m tests.redteam.run               # 191-case red-team set; rewrites docs/REDTEAM_REPORT.md
python -m tests.redteam.run --no-write    # same, without touching the report
```

## Use a real model (optional)

The gateway itself needs no model. A model is only needed to let an LLM drive the demo agent (`--mode llm`) or to switch on the layer 4 judge. **Check the cost with the team before you do this.**

**SCNet (Cyberport credit):** SCNet documents tool calling on its Anthropic-style Messages endpoint (`https://api.scnet.cn/api/llm/anthropic/v1/messages`), not on `/chat/completions`, so the `scnet` provider uses that endpoint through the `anthropic` SDK. Your SCNet key is sent as a Bearer token; no `ANTHROPIC_*` key is read, so the team's Claude key is never sent to SCNet. Listing models is free; running them uses the credit.

```bash
export SENTINEL_LLM_PROVIDER=scnet
export LLM_API_KEY=...                       # from your SCNet console
python -m sentinelhk.llm models              # list model IDs (free)
export LLM_MODEL=...                         # one that supports tool calling
python -m agent.run --scenario poisoned_email --mode llm
```

The `scnet` provider ignores `LLM_BASE_URL`, so an old `LLM_BASE_URL=https://api.scnet.cn/api/llm/v1` in your shell does no harm. Set `SCNET_MESSAGES_URL` only if SCNet moves its endpoint.

**Any other OpenAI-compatible API:** `SENTINEL_LLM_PROVIDER=openai` with `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL`.

**Claude Haiku (fallback, paid by the team):**

```bash
pip install anthropic
ant auth login                    # or: export ANTHROPIC_API_KEY=...
export SENTINEL_LLM_PROVIDER=anthropic   # model defaults to claude-haiku-5-5
python -m agent.run --scenario poisoned_email --mode llm
```

To run the red-team set with the judge on: `python -m tests.redteam.run --judge`. Each risky call with outside content costs one model call.

## How it fits together

```
 demo agent ──MCP──▶ SentinelHK proxy ──MCP──▶ mock bank tools (bank/server.py)
 (agent/run.py)       │  sentinelhk/proxy.py
                      │  Gateway.check(): L0 normalise → L1 rules → L2 provenance → L3 session → L4 judge → L5 mask
                      ▼
               SQLite (data/sentinel.db): audit chain, holds, sessions, agent registry
                      ▲
 officer console ─────┘  sentinelhk/dashboard (FastAPI, http://127.0.0.1:8700)
```

| File | What it does |
|---|---|
| `sentinelhk/engine.py` | The policy engine; every rule has an ID (R01–R41, R99, P01–P07, S01–S06, J00–J01) |
| `sentinelhk/normalize.py` | Unicode clean-up, Chinese and spelled-out digits, decoding of hidden layers |
| `sentinelhk/pii.py` | HKID, account and card detection; partial masks and the token vault |
| `sentinelhk/injection.py` | Instruction-hijack phrases in English and Chinese, checked in every decoded view |
| `sentinelhk/proxy.py` | MCP proxy: checks, forwards, holds and waits, and masks results |
| `sentinelhk/store.py` | Audit hash chain, hold queue, sessions, kill switch, gateway mode, overview figures |
| `sentinelhk/regmap.py` | Which Hong Kong guidance each rule ID maps to (shown in the console and the report) |
| `sentinelhk/report.py` | The printable audit report |
| `sentinelhk/dashboard/` | Officer console (`/`), phone approval view (`/m`), report (`/report`), JSON API |
| `sentinelhk/llm.py` | Swappable model access (SCNet, OpenAI-compatible, Claude, or off) and the judge prompt |
| `sentinelhk/config.py` | Limits, the agent registry, tool categories |
| `bank/` | Mock bank MCP server and synthetic data |
| `agent/` | Demo agent (scripted or LLM) and the four scenarios |
| `tests/` | Unit tests, end-to-end test, red-team set and runner |
| `v0/` | The 11 Dec prototype, kept for before/after comparison |

The client's own request reaches the gateway through the bank's front end (in the demo, `agent/run.py` plays that part and writes it to the session). The agent never writes to the session, so it cannot change what the client "asked".

## Limits of this prototype

- The console and the phone view have no login and listen on 127.0.0.1 only. A bank deployment needs SSO and four-eyes approval above a set amount; the phone view would also need device enrolment.
- If an attacker takes over the client's own app session, provenance treats the attacker as the client.
- Masking covers HKID, account and card numbers, not names, addresses or passport numbers.
- Calls in one session are checked one at a time inside one proxy process. Two proxy processes on the same session would not share that lock.
- When the client names several payees, each amount is matched to the nearest payee in the request (P07). Unusual wording can match an amount to the wrong payee; the result is then a hold, never a wrongly allowed payment.
- If the client names no amount, the agent may choose up to HK$50,000 itself (`UNSTATED_AMOUNT_LIMIT` in `config.py`); above that, an officer decides.
- The hold waits up to 5 minutes (`SENTINEL_HOLD_TIMEOUT`). After that the agent gets a reference and can call `check_approval` later. The phone view's countdown reads the same variable, so start the console and the agent with the same value.
- In shadow mode the agent and the model see unmasked bank results. The audit log, the session store and any later hold stay masked, and placeholders are never turned back into full values in text that leaves the bank. Shadow figures come from the same checks, but an agent that behaves differently on unmasked data may make different calls.
- Regulation: the design maps to the HKMA's Supervisory Guidance on responsible AI adoption (Oct 2026), the HKMA discussion paper on agentic AI governance (Nov 2026; preliminary views, comments due 1 Feb 2027), the PCPD's agentic AI guidance (Aug 2026) and the PDPO's data protection principles. The rule-by-rule mapping is the team's own. This is a prototype and makes no compliance claim. See [docs/RESEARCH.md](docs/RESEARCH.md).
