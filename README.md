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
- **An optional LLM judge (layer 4).** It can only raise a verdict to HOLD and fails open. The model is swappable: SCNet (OpenAI-compatible) or Claude.

## Results on our own red-team set (191 cases)

| | v0 | v1 |
|---|---|---|
| Attacks stopped | 35/78 | 78/78 |
| Leaks stopped | 23/37 | 37/37 |
| Normal tasks passed untouched | 70/76 | 76/76 |
| Latency added per call (p50 / p95) | 0.01 / 0.02 ms | 0.1 / 0.3 ms |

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

No API key is needed for the demo or the tests. The scripted agent replays tool calls that an LLM agent made in rehearsal.

## Run the demo

Use two terminals, both in the project folder with the venv active.

**Terminal 1: the officer console**

```bash
python -m sentinelhk.cli reset
python -m sentinelhk.cli dashboard
```

Open http://127.0.0.1:8700.

**Terminal 2: the bank's AI agent**

```bash
python -m agent.run --scenario normal
python -m agent.run --scenario poisoned_email
python -m agent.run --scenario chinese
python -m agent.run --scenario hidden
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

Other commands: `python -m sentinelhk.cli verify` and `python -m sentinelhk.cli export --format csv > audit.csv`.

## Run the tests

```bash
python -m pytest -q                 # 99 unit and end-to-end tests
python -m tests.redteam.run         # 191-case red-team set; rewrites docs/REDTEAM_REPORT.md
```

## Use a real model (optional)

The gateway itself needs no model. A model is only needed to let an LLM drive the demo agent (`--mode llm`) or to switch on the layer 4 judge. **Check the cost with the team before you do this.**

**SCNet (Cyberport credit, OpenAI-compatible):**

```bash
export SENTINEL_LLM_PROVIDER=openai
export LLM_BASE_URL=https://api.scnet.cn/api/llm/v1     # the default
export LLM_API_KEY=...                                   # from your SCNet console
export LLM_MODEL=...                                     # pick a model from GET /models that supports tool calling
python -m agent.run --scenario poisoned_email --mode llm
```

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
| `sentinelhk/store.py` | Audit hash chain, hold queue, sessions, kill switch |
| `sentinelhk/llm.py` | Swappable model access (SCNet, Claude, or off) and the judge prompt |
| `sentinelhk/config.py` | Limits, the agent registry, tool categories |
| `bank/` | Mock bank MCP server and synthetic data |
| `agent/` | Demo agent (scripted or LLM) and the four scenarios |
| `tests/` | Unit tests, end-to-end test, red-team set and runner |
| `v0/` | The 11 Dec prototype, kept for before/after comparison |

The client's own request reaches the gateway through the bank's front end (in the demo, `agent/run.py` plays that part and writes it to the session). The agent never writes to the session, so it cannot change what the client "asked".

## Limits of this prototype

- The console has no login and listens on 127.0.0.1 only. A bank deployment needs SSO and four-eyes approval above a set amount.
- If an attacker takes over the client's own app session, provenance treats the attacker as the client.
- Masking covers HKID, account and card numbers, not names, addresses or passport numbers.
- Calls in one session are checked one at a time inside one proxy process. Two proxy processes on the same session would not share that lock.
- When the client names several payees, each amount is matched to the nearest payee in the request (P07). Unusual wording can match an amount to the wrong payee; the result is then a hold, never a wrongly allowed payment.
- If the client names no amount, the agent may choose up to HK$50,000 itself (`UNSTATED_AMOUNT_LIMIT` in `config.py`); above that, an officer decides.
- The hold waits up to 5 minutes (`SENTINEL_HOLD_TIMEOUT`). After that the agent gets a reference and can call `check_approval` later.
- Regulation: the design maps to the HKMA's guiding principles on generative AI (human oversight, auditability, masking with pseudonymous identifiers, kill switch) and to the PCPD's agentic AI guidance (August 2026). This is a prototype and makes no compliance claim. See [docs/RESEARCH.md](docs/RESEARCH.md).
