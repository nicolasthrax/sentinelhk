# SentinelHK – Research summary (Step 1)

Team Northbound · prepared 12 Dec 2026, updated 15 Dec 2026 (primary sources for the discussion paper and the bank count) · status: draft for team review

**How to read the sources.** ✅ = read the primary document this session. ◐ = read a primary summary page (a press release, for example) but not the full document. ⚠️ = secondary source only, so check it before quoting it in the pitch.

---

## 1. Hong Kong rules → controls the gateway should show

### HKMA – *Supervisory Guidance for Responsible Adoption of AI* (circular B1/15C, 15 Oct 2026)
- Press release ✅ https://www.hkma.gov.hk/eng/news-and-media/press-releases/2026/10/20261015-3/. It launches the "ART" framework (Accountability, Resilience, Trust): the Supervisory Guidance below, an AI training-data platform being built with Cyberport and the University of Hong Kong, and an upcoming paper on agentic AI exploring "intent-anchored accountability, a registry of material A.I. agents, and effective intervention mechanisms".
- Circular page ✅ https://brdr.hkma.gov.hk/eng/doc-ldg/current/20261015-4-EN
- Annex A, the supervisory expectations ✅ (full text read): https://brdr.hkma.gov.hk/eng/doc-ldg/docId/getPdf/20261015-2-EN/20261015-2-EN.pdf
- Annex C, the concept note on agentic AI governance: ⚠️ the PDF text could not be extracted. https://brdr.hkma.gov.hk/eng/doc-ldg/docId/getPdf/20261015-1-EN/20261015-1-EN.pdf

Annex A sets out nine principles under three pillars. These are the parts that matter for a tool-call gateway:

| # | Principle (paraphrased) | What it means for SentinelHK |
|---|---|---|
| A2 | Assign an owner to each AI use case. Human oversight can be in, on or in command of the loop, with "risk-based triggers for human approval or intervention". Reviewers need the information and the authority to override or stop the system. | The HOLD verdict and the officer dashboard. The dashboard shows the reason, the masked arguments and the source of the request. |
| A3 | Keep an inventory of AI use cases (purpose, owner, model, risk class, access) and restrict anything outside it. | An agent registry: unknown agent → BLOCK, tool outside the agent's scope → BLOCK. |
| R4 | Kill switch for higher-risk use: "prompt suspension, access revocation and prevention of further actions". Keep auditable records (models and versions, inputs, prompts). Adversarial testing for material use cases. | A per-agent kill switch on the dashboard, an audit log that records model, version and rule, and the red-team suite. |
| R5 | Mask personal data or use "pseudonymous identifiers". Watch for prompt injection and safeguard bypass. Banks "should not rely solely on model instructions or filters". | Masking happens before data reaches the model. Enforcement sits outside the model, and rules come before the LLM classifier. |
| T7 | Define when outputs must be "withheld, referred for review or restricted from triggering actions". | These are our BLOCK, HOLD and MASK verdicts, almost word for word. This is a strong line for the pitch. |
| T8 | Make AI use cases explainable to internal and external stakeholders. | Every decision records a plain-language reason and the rule ID that fired. |

**HKMA – *Discussion Paper on Agentic A.I. Governance in the Banking Sector* (November 2026, published 2 Nov at FinTech Week)** ✅ full text read (57 pages): https://www.hkma.gov.hk/media/eng/doc/key-information/press-release/2026/20261102e3a1.pdf. It sets out preliminary views for comment and "creates no new obligations". Comments are due **1 Feb 2027** to the Banking Supervision Department (section 10.2). The parts that matter for a tool-call gateway:

| Section | What it says (paraphrased) | What it means for SentinelHK |
|---|---|---|
| 5.2 | Intent-anchored accountability: an agent acts within an approved intent and delegated authority. | Provenance (P01–P09): an action must follow from what the client asked, not from outside content. |
| 7.1 | A risk-integrated agent harness: deterministic validation checks, limits, approval gates, velocity limits, least privilege. "Critical controls should therefore not depend solely on a model's ability to interpret and follow instructions." An agent should not be able to extend its own authority or modify its own boundary controls. | The gateway itself: rules outside the model, limits, session velocity checks (S01–S06), forbidden tools (R03). |
| 7.2 | Human oversight and effective intervention. "A formal approval step is not, by itself, meaningful human oversight": the approver needs the substance of the action. A stop mechanism brings an agent to a safe state promptly. Human-on-the-loop and "A.I. versus A.I." monitoring are discussed. | The hold card shows the client's words next to the outside content; the kill switch; shadow mode as a human-on-the-loop pilot; the optional LLM judge. |
| 7.3 | Traceability: "When software acts, the log replaces the memory and signature of a human actor." Deployments are recorded before production use; suspensions and restorations are recorded. | The hash-chained audit log, with kill-switch and mode changes written to it; the agent registry. |
| 8 | A registry of material A.I. agents. | The agent registry (R01). |
| 9.3 | Know Your Agent (with Project SAGE). | Out of scope for the prototype. |

The rule-by-rule mapping used in the console and the audit report is in `sentinelhk/regmap.py`. It is the team's own reading, says "maps to", and makes no compliance claim.

### PCPD – *Protecting Personal Data Privacy in the Use of Agentic AI* (25 Aug 2026)
- Press release ◐ (lists all nine recommendations): https://www.pcpd.org.hk/english/news_events/media_statements/press_20260825.html
- Guidance PDF: https://www.pcpd.org.hk/english/resources_centre/publications/files/pcpd_use_of_agentic_ai.pdf. It is image-heavy and the text could not be extracted, so it was not read in full.
- Commentary ⚠️ https://www.eversheds-sutherland.com/en/hungary/insights/hong-kong-pcpd-issues-further-guidance-on-best-practices-in-the-use-of-agentic-ai

The guidance names these risks: extensive access, function creep, inaccurate data, vulnerable plugins or skills, and multi-agent risks. Of its nine recommendations, these apply to the gateway:
- **Ringfence access, with data minimisation.** Per-agent tool scopes. Masking removes fields the tool does not need.
- **No new purpose without consent; say when human oversight is needed.** Bulk export and sending data to recipients not on file → HOLD or BLOCK.
- **Least privilege, LLM guardrails, "traceability and auditability".** The audit log is hash-chained and exportable.
- **Set retention periods.** The audit log should store masked data only and retain it only as long as needed. Prototype status: identifier patterns are masked in audit arguments/reasons/evidence, but there is no retention schedule or purge feature yet, and server-side session/hold records retain raw request/arguments.
- **Human-in-the-loop for decisions with a significant impact on individuals.** The HOLD queue.
- **Test before use and assess continuously.** The red-team suite and before/after report.

### Personal Data (Privacy) Ordinance (Cap. 486)
- Six DPPs ◐ https://www.pcpd.org.hk/english/data_privacy_law/6_data_protection_principles/principles.html. The page content is an infographic and was not read in full. The DPPs below are the statutory list.
- Code of Practice on the Identity Card Number ◐ (listing only, PDF not read): https://www.pcpd.org.hk/english/data_privacy_law/code_of_practices/files/picode_en.pdf

What each principle means for the gateway:
- **DPP1, collection limited to what is necessary.** Mask HKID and account numbers unless the tool needs them.
- **DPP3, use only for the original purpose.** The press release above confirms that a new purpose needs prescribed consent. This covers outbound email and export to new recipients.
- **DPP4, security.** The log must not become a new store of personal data, so it should keep masked values only. Prototype status: identifier patterns are masked in audit payloads, while raw session/hold records and the token vault remain in local server-side SQLite tables (not encrypted at rest, and no retention purge yet); production needs encryption, an isolated vault, and retention controls.
- **HKID code.** Treat HKID numbers as a special identifier: never let a full number leave the bank in email or export.

### Market size
- HKMA Annual Report 2025, Banking Stability chapter ✅ https://www.hkma.gov.hk/media/eng/publication-and-research/annual-report/2025/15_Banking_Stability.pdf: "At the end of 2025, Hong Kong had: 149 licensed banks, 16 restricted licence banks" (and deposit-taking companies). This supports the 149-bank figure on slide 9.

### Checklist of controls to demo
1. Agent registry with an owner and a scope for each agent (HKMA A3).
2. Deny by default when an agent is unknown or a tool is out of scope (PCPD ringfencing).
3. Rules enforced outside the model, so a prompt cannot switch them off (HKMA R5).
4. Masking identifiers before a live model sees the request view (tokenised server-side) and before data leaves the bank, with partial masking on outbound text and audit payloads (HKMA R5, DPP4).
5. HOLD with risk-based triggers. The officer sees the reason and the evidence, then approves or rejects (HKMA A2, T7, PCPD).
6. Per-agent kill switch (HKMA R4).
7. Every decision logged with time, agent, tool, verdict, reason, rule ID and model version, in a tamper-evident hash chain that can be exported (HKMA R4, PCPD).
8. Masked identifier data in audit payloads (prototype); a retention schedule and purge are still to implement (DPP4, PCPD).
9. Adversarial testing with a published method and honest limits (HKMA R4, PCPD).

---

## 2. Threats

- **OWASP Top 10 for LLM Applications** ✅ list
  - 2025: https://genai.owasp.org/llm-top-10/
  - 2026: https://genai.owasp.org/top-10-for-llm-applications-2026/
  - Relevant entries: LLM01 Prompt Injection, LLM02 Sensitive Information Disclosure, LLM03:2026 Excessive Agency (LLM06 in the 2025 list), LLM08:2026 Hidden Context Exposure.
  - The Excessive Agency mitigations are to limit tools, require human approval for high-impact actions, and enforce authorisation outside the model: https://genai.owasp.org/llmrisk/llm06:2025-excessive-agency/
- **OWASP Top 10 for Agentic Applications (2026)** ✅ entry pages: https://genai.owasp.org/top-10-for-agentic-applications-2026/
  - **ASI01 Goal Hijack.** Treat all natural-language input as untrusted, check intent before execution, and require approval for high-impact actions.
  - **ASI02 Tool Misuse.** A policy layer that treats the planner's output as untrusted, per-tool least privilege, budgets, and immutable logs.
  - **ASI03 Identity and Privilege Abuse.** Each agent gets its own identity and task-scoped permissions.
  - **ASI06 Memory and Context Poisoning.** Track provenance and weight content by trust.
  - **ASI09 Human-Agent Trust Exploitation.** Show the officer a plain-language risk summary, not the model's own explanation, because the model may be compromised.
- **Indirect injection through email and documents.**
  - CSA reports that indirect injection is now exploited in the wild: https://labs.cloudsecurityalliance.org/research/csa-research-note-indirect-prompt-injection-in-the-wild-2026/
  - Practical guidance: put email bodies in the data position, never the instruction position: https://dev.to/earthbound_misfit/email-is-the-largest-untrusted-input-surface-an-agent-has-49ob
  - ⚠️ These are a vendor report and a practitioner post.
- **Encoding tricks.**
  - Base64 and JSFuck payloads that the agent decodes and runs (the Manus case): https://techradar.com/pro/security/this-popular-ai-agent-could-be-hacked-by-a-single-email-with-potentially-disastrous-consequences
  - Unicode tag characters (U+E0000–E007F) used to hide text; NFC/NFD normalisation does not remove them: https://www.microsoft.com/en-us/security/blog/2026/09/03/ascii-smuggling/ and https://thenewstack.io/unicode-ascii-smuggling-ai-pipelines/
  - Other tricks we will cover: full-width digits, zero-width characters, Chinese numerals, and digits that are spaced out, spelled out or split across lines.
- **Payment splitting (structuring).** Several payments to one new payee, each under the limit. This calls for checks across the whole session and a rolling window, not one call at a time.
- **Benchmarks and design patterns.**
  - AgentDojo has a banking suite with 16 user tasks and injection tasks. It is open source, so it can be an external test set that we did not write: https://arxiv.org/abs/2406.13352
  - CaMeL (Google DeepMind) shows that tracking where each value came from stops most injections: https://arxiv.org/abs/2503.18813

---

## 3. Existing tools

| Tool | What it is | Licence / cost | Chinese? | Human approval? | Our use |
|---|---|---|---|---|---|
| [NeMo Guardrails](https://github.com/NVIDIA/NeMo-Guardrails) | Python rails, including checks on tool calls and tool results | Apache 2.0, free | Not confirmed | No | Borrow the idea of tool-call rails. Too heavy to adopt as a whole. |
| [Llama Guard 3](https://huggingface.co/meta-llama/Llama-Guard-3-8B) | 8B safety classifier | Llama licence, gated | **Not listed** | No | Skip. Built for content safety, not intent. |
| [Prompt Guard 2](https://huggingface.co/meta-llama/Llama-Prompt-Guard-2-86M) | 86M or 22M injection classifier, about 92 ms on an A100 | Llama licence, gated | **Not listed** | No | Optional cheap pre-filter, but only if it passes our Chinese tests. |
| [Lakera Guard](https://www.lakera.ai/lakera-guard) | SaaS injection and data-leak API | Proprietary; pricing not shown | Claims 100+ languages ⚠️ | No | Skip. Client text would leave the bank, which raises PDPO and outsourcing issues. |
| [Presidio](https://presidio.dataprivacystack.org/) | PII detection and anonymisation | MIT, free | Needs a zh model | No | Use its operator design (replace, hash, mask). Keep our own HK recognisers. |
| [Guardrails AI](https://github.com/guardrails-ai/guardrails) | Validators on LLM output | Apache 2.0 | Varies | No | Skip. It does not intercept tool calls, and its hosted service is being shut down. |
| [Lasso mcp-gateway](https://github.com/lasso-security/mcp-gateway) | MCP proxy with plugins (secrets, Presidio) | MIT | No | No | Reference design for the proxy and its plugin hooks. |
| [Invariant](https://github.com/invariantlabs-ai/invariant) | Rule language over agent traces, e.g. "send_email after get_website if injection" | Apache 2.0 | No | No | Copy the idea of rules over the flow between tools. |
| [IBM ContextForge](https://github.com/IBM/mcp-context-forge), [Docker MCP Gateway](https://github.com/docker/mcp-gateway) | Enterprise MCP gateways (auth, tool allowlists, tracing) | Apache 2.0 / MIT | – | No | Too heavy for us. Cite them as the enterprise context. |

**Where SentinelHK is different.** None of these tools:
- understands Hong Kong identifiers: HKID with or without a check digit, HK account formats, Chinese and full-width numerals;
- has a hold-for-approval workflow with an officer dashboard;
- produces an audit trail mapped to the HKMA ART framework and the PCPD guidance;
- applies banking rules across a session, such as structuring and new-payee rules.

The MCP specification requires hosts to get user consent before calling a tool, but defines no approval workflow. Its elicitation feature is the closest primitive: https://modelcontextprotocol.io/specification

---

## 4. How to intercept tool calls

| | MCP proxy | SDK wrapper | HTTP gateway |
|---|---|---|---|
| How it works | The agent connects to SentinelHK as if it were the MCP server, and SentinelHK forwards calls to the real tools | A decorator around tool functions inside the agent's code | Tools are REST APIs and the gateway is a reverse proxy |
| Can the agent bypass it? | **No**, as long as the agent has no other route to the tools | Yes, if a developer forgets to wrap a tool | No, if the network forces traffic through it |
| Works with any agent framework | **Yes** (MCP is the standard) | No, one framework only | Yes, but every tool needs an HTTP wrapper |
| Sees the whole session | Yes (one session per connection) | Yes | Only if a session ID is passed |
| Holding a call open for approval | Supported: keep the call open with progress notifications, with a timeout fallback | Easy | Easy, with long polling |
| Effort for 2 students | Medium (the official `mcp` SDK does most of it) | Low | Medium |
| Fit for the pitch | **Strongest**: "drop-in in front of any MCP tool server" | Weak, because it looks like library code | Good |

**Recommendation: an MCP proxy.** The policy engine is a plain Python library. On top of it sit two thin adapters:
1. the MCP proxy, used in the demo;
2. a small `/check` HTTP endpoint, used by the red-team harness and by agents that do not use MCP.
