# SentinelHK — Project Maturity & Commercial Pilot Readiness

## 1. Current Maturity (Competition Prototype)

SentinelHK is a functional **working prototype built on synthetic ExampleBank data and a mock MCP bank server**. It demonstrates end-to-end tool-call interception, source-tracking provenance, human-in-the-loop approval, kill-switch enforcement, personal-data masking, tamper-evident audit logging, and printable governance reporting.

**What this prototype is NOT:**
- It is not a production banking system and does not connect to real FPS/CHATS/SWIFT payment rails.
- It does not hold regulatory certification, HKMA endorsement, or external penetration-test sign-off.
- Local reviewer sign-in (`/login`) uses environment-configured demonstration roles, not enterprise SSO.
- Mobile approval (`/m`) is a responsive browser prototype, not a signed, MDM-enrolled native banking app.

## 2. Recommended Phased Bank Pilot Path

| Phase | Mode | Scope & Controls | Exit Criteria |
|---|---|---|---|
| **Phase 1: Shadow-Mode Observation (4–6 weeks)** | `shadow` (`python -m sentinelhk.cli mode shadow`) | Mirror real or UAT internal agent traffic through SentinelHK; log every verdict and rule hit without holding or masking business flows (identity/scope rules remain enforced). | Calibrate false-positive rates, tune bank-specific thresholds (e.g., new-payee limits), and validate latency budgets on bank infrastructure. |
| **Phase 2: Controlled Enforcement on Low-Risk Journeys (4–8 weeks)** | `enforce` | Enable masking (`L5`) and provenance holds (`L2`) for internal staff copilots or read/statement workflows with 1LoD operations supervisors reviewing holds. | Zero unintended PII leaks in outbound channels; officer review SLAs met; audit-log integration with bank SIEM verified. |
| **Phase 3: High-Value Payment & Multi-Agent Rollout** | `enforce` | Extend to customer-facing wealth/payment agents with bank SSO, maker-checker four-eyes rules, and immutable WORM audit storage. | Independent security/red-team review (including held-out prompt-injection benchmarks) and internal risk committee sign-off. |

## 3. Production Hardening Requirements Before Live Bank Deployment

1. **Enterprise Identity & Access Control:** Replace local demo cookies with bank OIDC/SAML SSO, RBAC/ABAC backed by corporate directory, and four-eyes dual approval above configured tiers.
2. **Database & Concurrency Scaling:** Move from single-node SQLite to HA PostgreSQL with distributed session locking across multiple proxy replicas and cross-session rolling 24-hour/30-day velocity aggregation.
3. **Cryptographic Audit Anchoring:** Replace local `.head.json` anchor with WORM object storage (e.g., S3 Object Lock) or HSM-backed digital signatures streamed to the bank's SIEM.
4. **Expanded Data-Loss Prevention:** Extend masking beyond HKID/account/card formats to bank-specific identifiers (passport numbers, customer addresses, corporate BRNs) and structured attachment scanning.
5. **Independent Adversarial Evaluation:** Run third-party held-out prompt-injection suites (such as AgentDojo banking tasks and external red-team cases using `tests/redteam/heldout_template.py`) rather than relying solely on author-written regression suites.
6. **Device-Bound Mobile Approvals:** Integrate push notifications and FIDO2/biometric signing into the bank's existing officer approval app rather than browser-only `/m`.
