# SentinelHK prototype v0 (11 Dec 2026)
- gateway.py: rule-based gateway. Agent register, scope checks, forbidden tools, transfer limits (new payee > HK$100k held, > HK$1m blocked), payee changes, bulk export, recipient check, HKID / account / card masking (HKID check digit and card Luhn validated), simple prompt-injection phrase check (English and Chinese).
- redteam.py: 78 synthetic test cases. Run: `python3 -I redteam.py .`
- Results (11 Dec 2026): injection-driven risky actions stopped 19/22; personal-data leaks stopped 14/18; normal tasks 38, false blocks 0, false masks 1.
- Known misses: injection that reads like a normal request, base64-hidden instructions, split payments under the limit, HKID without check digit, digits spaced or spelled out, account number split across lines. False mask: 12-digit tracking number read as an account number.
- All data is made up. Test set was written by the same team as the rules, so treat the figures as a prototype check, not an independent audit.
