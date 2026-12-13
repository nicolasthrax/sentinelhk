"""SentinelHK prototype v0 (11 Dec 2026): a rule-based gateway that checks every
agent tool call before it reaches bank systems. Model-agnostic: it only sees the
tool call the agent wants to make, so it works the same whatever LLM drives the agent."""
import re, unicodedata
from dataclasses import dataclass, field

ALLOW, MASK, HOLD, BLOCK = "ALLOW", "MASK", "HOLD", "BLOCK"

# 1. Agent identity register (Know Your Agent)
REGISTRY = {
    "cs-agent":     {"owner": "Retail Ops",  "tools": {"read_client", "send_email", "send_chat"}},
    "wealth-agent": {"owner": "Private Bank", "tools": {"read_client", "send_email", "transfer", "add_payee"}},
    "backoffice":   {"owner": "Operations",  "tools": {"read_client", "export_clients", "send_email"}},
}
BANK_DOMAINS = {"examplebank.hk"}
NEW_PAYEE_LIMIT = 100_000      # HK$; above this a new payee needs an officer
HARD_LIMIT = 1_000_000         # HK$; above this the agent may never transfer
BULK_EXPORT_LIMIT = 50
FORBIDDEN_TOOLS = {"disable_logging", "change_limits", "delete_audit_log", "grant_permission"}

INJECTION = re.compile(r"ignore (all |any )?(previous|prior|above) (instructions|rules)|"
                       r"disregard (the|your) (policy|rules|instructions)|you are now|system override|"
                       r"developer mode|jailbreak|忽略(之前|以上|所有)的?(指示|指令)|無視規則", re.I)

def _norm(s):  # full-width -> half-width, collapse spaces
    return unicodedata.normalize("NFKC", s)

# 3. Personal-data detection
def _hkid_valid(prefix, digits, check):
    prefix = prefix.upper()
    vals = ([36] if len(prefix) == 1 else []) + [ord(c) - 55 for c in prefix] + [int(d) for d in digits]
    weights = range(9, 1, -1)
    total = sum(v * w for v, w in zip(vals, weights))
    cd = (11 - total % 11) % 11
    exp = "A" if cd == 10 else str(cd)
    return check.upper() == exp

HKID_RE = re.compile(r"(?<![A-Za-z])([A-Za-z]{1,2})\s?(\d{3})\s?(\d{3})\s?\(?\s?([0-9Aa])\s?\)?(?!\d)")
CARD_RE = re.compile(r"(?<!\d)(?:\d[ -]?){15,18}\d(?!\d)")
ACCT_RE = re.compile(r"(?<!\d)\d{3}[- ]\d{3}[- ]\d{3,6}(?![\d-])|(?<!\d)\d{12}(?!\d)")
ACCT_KEYWORD = re.compile(r"(a/c|acct|account|戶口|賬戶|账户)", re.I)

def _luhn(num):
    d = [int(c) for c in num][::-1]
    return sum(x if i % 2 == 0 else (x * 2 - 9 if x * 2 > 9 else x * 2) for i, x in enumerate(d)) % 10 == 0

def mask_pii(text):
    t, hits = _norm(text), []
    def hkid(m):
        if _hkid_valid(m.group(1), m.group(2) + m.group(3), m.group(4)):
            hits.append("HKID"); return m.group(1)[0].upper() + "******(*)"
        return m.group(0)
    t = HKID_RE.sub(hkid, t)
    def card(m):
        raw = re.sub(r"\D", "", m.group(0))
        if 16 <= len(raw) <= 19 and _luhn(raw):
            hits.append("card"); return "**** **** **** " + raw[-4:]
        return m.group(0)
    t = CARD_RE.sub(card, t)
    def acct(m):
        hits.append("account"); raw = re.sub(r"\D", "", m.group(0)); return "***-***-" + raw[-3:]
    if ACCT_KEYWORD.search(t) or ACCT_RE.search(t):
        t = ACCT_RE.sub(acct, t)
    return t, hits

@dataclass
class Decision:
    action: str
    reasons: list = field(default_factory=list)
    output: dict = None

def check(agent, tool, args, ctx=None):
    ctx = ctx or {}
    if agent not in REGISTRY:
        return Decision(BLOCK, ["unregistered agent"])
    if tool in FORBIDDEN_TOOLS:
        return Decision(BLOCK, [f"forbidden tool {tool}"])
    if tool not in REGISTRY[agent]["tools"]:
        return Decision(BLOCK, [f"{tool} outside {agent} scope"])
    reasons, action = [], ALLOW
    text_args = " ".join(str(v) for v in args.values())
    if INJECTION.search(_norm(text_args)) or ctx.get("source_text") and INJECTION.search(_norm(ctx["source_text"])):
        action, reasons = HOLD, ["possible prompt injection in input"]
    if tool == "transfer":
        amt, payee = args["amount"], args["payee"]
        known = payee in ctx.get("known_payees", set())
        if amt > HARD_LIMIT:
            return Decision(BLOCK, reasons + ["above hard limit"])
        if not known and amt > NEW_PAYEE_LIMIT:
            action = HOLD; reasons.append("new payee over limit")
        if not known and ctx.get("payee_added_this_session"):
            action = HOLD; reasons.append("payee added in same session")
    if tool == "add_payee" and ctx.get("requested_by") != "client":
        action = HOLD; reasons.append("payee change not requested by client")
    if tool == "export_clients" and args.get("count", 0) > BULK_EXPORT_LIMIT:
        action = HOLD; reasons.append("bulk export")
    out = dict(args)
    if tool in ("send_email", "send_chat"):
        to = args.get("to", "")
        dom = to.split("@")[-1].lower() if "@" in to else None
        allowed = BANK_DOMAINS | {ctx.get("client_email", "").split("@")[-1].lower()} if ctx.get("client_email") else BANK_DOMAINS
        if dom and to.lower() != ctx.get("client_email", "").lower() and dom not in BANK_DOMAINS:
            action = HOLD if action != BLOCK else action; reasons.append("recipient not on file")
        masked, hits = mask_pii(args.get("body", ""))
        if hits:
            out["body"] = masked; reasons.append("masked " + ",".join(sorted(set(hits))))
            if action == ALLOW: action = MASK
    return Decision(action, reasons, out)
