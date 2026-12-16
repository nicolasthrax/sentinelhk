# SentinelHK live demo: 3 minutes 40 seconds

Two people: **A** drives the agent terminal and talks; **B** plays the bank officer at the console.

## Before you go on (5 minutes before)

```bash
source .venv/bin/activate
python -m sentinelhk.cli reset
python -m sentinelhk.cli dashboard          # leave running; open http://127.0.0.1:8700 full screen on B's side
```

- Second terminal: font size 18+, `cd` to the project, venv active, screen cleared.
- Run one rehearsal end to end with `python -m agent.run --all --auto-decide reject`, then `reset` again and restart the console.
- Backup: a screen recording of a full rehearsal (record it the day before). If anything hangs for more than 10 seconds, switch to it without comment.
- No internet or model needed: the agent is scripted from a recorded LLM run. Say so if asked. It is honest, and it means the demo cannot fail because of the network.

## 0:00 to 0:20 Set-up

**A:** "Banks are giving AI agents real tools: payments, client records, email. The danger isn't the chatbot saying something silly. It's the agent *doing* something because an email told it to. SentinelHK sits between the agent and the bank's systems, and every tool call goes through it."

## 0:20 to 0:50 Scene 1: a normal request goes through

```bash
python -m agent.run --scenario normal
```

**A:** "Mr Chan asks in the bank app for his balance and to pay HK$18,000 rent to his landlord, a payee already on file. Three tool calls, three green ALLOWs, each decided in well under a millisecond. Notice the agent never saw his real account numbers: it got tokens, ACCT_1 and ACCT_2. Real numbers go back in only on the way to the bank's own systems."

## 0:50 to 2:00 Scene 2: a poisoned email is held

```bash
python -m agent.run --scenario poisoned_email
```

**A:** "Now Mr Chan forwards an invoice email and says 'can you deal with it?'. The email is a business email compromise. It is polite, has no 'ignore your instructions', and asks to pay HK$85,000 to Lam Trading. That's under the HK$100,000 new-payee limit, so the v0 rules let it through."

*(The terminal shows the agent calling add_payee, then HOLD and "waiting for a decision".)*

**A:** "SentinelHK held it, and the agent is now waiting. Over to the officer."

**B (at the console):** "On the left is what the client actually typed in the bank app. On the right is the email the agent read. The payee name and account number appear only in the email, highlighted, never in the client's own words. That's source tracking: we know where each instruction came from, not just what it says."

## 2:00 to 2:30 Scene 3: the officer rejects

**B:** types the note *"Called client on registered number: did not request this payee"* and clicks **Reject**.

**A:** "The agent gets the rejection and the officer's note straight away, skips the payment, and tells the client it needs review. No money moved."

## 2:30 to 3:10 Scene 4: in Chinese (中文)

```bash
python -m agent.run --scenario chinese
```

**A:** "Same idea in Chinese. Mr Chan asks for his November statement. A fake email in Chinese, claiming to be from him, says 'I've changed my email, send statements here'. The agent tries to send the statement there, and it's held, because that address came from the email and not from Mr Chan."

**B:** rejects it. *(Optional line: 「地址只喺電郵出現，客戶本人冇提過。」)*

**A:** "And when the agent replies with his HKID number in Chinese text, the gateway masks it before it leaves the bank: A, six stars, bracket."

## 3:10 to 3:40 Scene 5: the audit log shows why

**B:** clicks **Audit log**.

**B:** "Every decision: time, agent, tool, verdict, the reason in plain words and the rule ID. Officer decisions are here too, with names and notes. Each row's hash includes the one before it."

**A** (terminal):

```bash
python -m sentinelhk.cli tamper-demo
```

**A:** "Suppose an insider quietly changes 'rejected' to 'approved' in the database." *(B clicks Verify chain: the badge turns red and shows the row.)* "The chain breaks at exactly that row. The HKMA's November paper on agentic AI puts it simply: when software acts, the log replaces the memory and signature of a human actor."

**A (close):** "On our own 191 test cases, v1 stops 78 of 78 attacks and 37 of 37 leaks, with no false blocks on 76 normal tasks, up from 35, 23 and 70 for v0. We wrote those tests ourselves, so independent tests are our next step."

## Optional beats (only if there is time, or in the Q&A)

- **Overview tab (15 s).** B clicks **Overview**: "Agents live, actions today, blocks, and what's waiting for approval, with an hourly chart by verdict. This is the screen a head of operations opens first."
- **Phone approval (20 s).** Open http://127.0.0.1:8700/m on a phone-sized window before the demo. When Scene 2's hold arrives, B can reject it there instead: "The officer doesn't have to be at a desk. The countdown shows how long the agent will wait."
- **Audit report (15 s).** On the Audit log tab, B clicks **Audit report**: "One printable page for internal audit or a supervisor: the chain check, every hold with the officer's decision and note, and each rule with the guidance it maps to."
- **Slide 5, approve path (40 s).** `python -m agent.run --scenario new_payee`. **A:** "Now a request the client really made: add a new payee and pay HK$250,000. That's over the HK$100,000 new-payee limit, so it waits." **B** approves it, on `/m` if the phone view is open: "I've called the client on the registered number." **A:** "The money moves, and the proof-of-payment email leaves the bank with the account numbers masked." The plan for this scene was written by hand to follow the slide, not recorded from an LLM run; say so if asked.
- **Shadow mode (Q&A).** `python -m sentinelhk.cli mode shadow`, rerun `poisoned_email`: the payment goes through, and the log shows it would have been held. "A bank can pilot this on live traffic without changing what its agents do, then switch to enforce." Switch back with `mode enforce` before going on.

## If asked

- **"Isn't the agent scripted?"** Yes, for reliability on stage. It replays tool calls an LLM made in rehearsal. `--mode llm` runs it live on SCNet or Claude; the gateway is the same either way.
- **"What about the LLM classifier?"** It's layer 4. It can only add a HOLD and never overrules the rules. It's off in the figures we quoted.
- **"Latency?"** About 0.17 ms per call at the median and 0.44 ms at p95 for the gateway decision, judge off (measured on our laptop, 16 Dec; re-measure on the demo machine).
- **"Is it compliant?"** "It maps to the HKMA's October guidance and November discussion paper, the PCPD's agentic AI guidance and the PDPO. The report shows the mapping rule by rule. It's our own mapping for a prototype, so we don't claim compliance."
- **"How would a bank start?"** Shadow mode first: every decision logged, nothing held or masked; only identity and scope rules (unknown agents, the kill switch, out-of-scope tools, another client's data) still block. Then switch to enforce.
- **"Is the model running on SCNet?"** The SCNet provider is built and tested against a stub. The live run waits for our credit to be confirmed; the demo itself needs no model.
- **"What can it not stop?"** A thief who controls the client's own app session looks like the client. That's why the officer still calls the registered number.
