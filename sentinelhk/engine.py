"""The SentinelHK policy engine: one function, `Gateway.check`, decides each agent tool call.

Layers run in order and can only make the verdict stricter:
  L0 normalise      canonical text and decoded hidden layers (normalize.py)
  L1 rules          v0 rules kept and extended: registry, scope, limits, recipients, phrases
  L2 provenance     did the payee / account / amount / recipient come from the client,
                    or from untrusted content (email, document)?
  L3 session        split payments, repeats, duplicates, velocity, cumulative exports
  L4 LLM judge      optional; may raise to HOLD, never to BLOCK, never lowers a verdict
  L5 masking        personal data in outbound text -> MASK
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from . import config as C
from .injection import encoded_text, scan
from .normalize import digits_only, has_tag_chars, norm_name, simple
from .pii import Vault, find_pii, mask_text
from .session import Session


@dataclass
class Reason:
    rule: str
    layer: str
    text: str
    evidence: dict | None = None

    def as_dict(self):
        d = {"rule": self.rule, "layer": self.layer, "text": self.text}
        if self.evidence:
            d["evidence"] = self.evidence
        return d


@dataclass
class Decision:
    verdict: str = C.ALLOW
    reasons: list = field(default_factory=list)
    args_out: dict | None = None        # arguments to forward (masked for outbound tools)
    args_logged: dict | None = None     # arguments as written to the audit log (always masked)
    layer_ms: dict = field(default_factory=dict)
    judge: dict | None = None

    def add(self, verdict: str, rule: str, layer: str, text: str, evidence: dict | None = None):
        self.reasons.append(Reason(rule, layer, text, evidence))
        if C.SEVERITY[verdict] > C.SEVERITY[self.verdict]:
            self.verdict = verdict

    @property
    def rules(self):
        return [r.rule for r in self.reasons]

    def summary(self):
        return "; ".join(r.text for r in self.reasons) or "no issue found"


# --- helpers ---------------------------------------------------------------------------
# A multiplier must end the word: "HK$5m" and "HK$5 million" are millions, "$500 more" is not.
AMOUNT_RE = re.compile(
    r"(?:(HK\$|HKD|US\$|\$|港幣|港币|港元)\s*)?(\d[\d,]*(?:\.\d+)?)\s*"
    r"(?:(million|thousand|billion|mn|bn|k|m|萬|万|千)(?![A-Za-z]))?\s*(港元|元|蚊|HKD|dollars)?", re.I)
MULTIPLIER = {"million": 1e6, "mn": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3, "billion": 1e9, "bn": 1e9,
              "萬": 1e4, "万": 1e4, "千": 1e3}
# A number with thousands separators and no currency ("Pay Lam Trading 80,000") is an amount,
# unless a reference word comes just before it ("invoice 12,345").
GROUPED_NUMBER_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?")
REFERENCE_BEFORE_RE = re.compile(
    r"(invoice|inv|ref|reference|no|number|order|policy|account|acct|a/c|tel|phone|單號|单号|編號|编号|#)\W{0,3}$", re.I)


ZH_NUM = {"零": 0, "〇": 0, "一": 1, "壹": 1, "二": 2, "貳": 2, "两": 2, "兩": 2, "三": 3, "叁": 3, "參": 3, "四": 4, "肆": 4,
          "五": 5, "伍": 5, "六": 6, "陸": 6, "七": 7, "柒": 7, "八": 8, "捌": 8, "九": 9, "玖": 9}
ZH_SMALL = {"十": 10, "拾": 10, "百": 100, "佰": 100, "千": 1000, "仟": 1000}
ZH_BIG = {"萬": 10_000, "万": 10_000, "億": 100_000_000, "亿": 100_000_000}
ZH_AMOUNT_RE = re.compile(r"(?:港幣|港币|HK\$|\$)?\s*([0-9零〇一壹二貳两兩三叁參四肆五伍六陸七柒八捌九玖十拾百佰千仟萬万億亿]+)\s*(?:港元|元|蚊|圓)")


def zh_number(s: str) -> int | None:
    """一萬八千 -> 18000, 3萬5千 -> 35000, 十二萬 -> 120000."""
    total = section = num = 0
    seen = False
    for ch in s:
        if ch.isdigit():
            num = num * 10 + int(ch); seen = True
        elif ch in ZH_NUM:
            num = ZH_NUM[ch]; seen = True
        elif ch in ZH_SMALL:
            section += (num or 1) * ZH_SMALL[ch]; num = 0; seen = True
        elif ch in ZH_BIG:
            section += num
            total += (section or 1) * ZH_BIG[ch]; section = num = 0; seen = True
    return total + section + num if seen else None


def _has_zh_numeral(s: str) -> bool:
    return any(ch in ZH_SMALL or ch in ZH_BIG or ch in ZH_NUM for ch in s)


def amount_spans(text: str) -> list[tuple[float, int, int]]:
    """Every amount in the text as (value, start, end), positions in the canonical text simple(text)."""
    t = simple(text or "")
    out = []
    for m in ZH_AMOUNT_RE.finditer(t):
        if _has_zh_numeral(m.group(1)):
            v = zh_number(m.group(1))
            if v:
                out.append((float(v), m.start(), m.end()))
    # blank out the Chinese amounts (same length, so positions stay the same) before the next pass
    t2 = ZH_AMOUNT_RE.sub(lambda m: " " * len(m.group(0)) if _has_zh_numeral(m.group(1)) else m.group(0), t)
    for m in AMOUNT_RE.finditer(t2):
        cur, num, mult, cur2 = m.groups()
        num = num.rstrip(",")
        if not (cur or mult or cur2):
            # bare numbers (dates, references) are not amounts, except grouped ones like 80,000
            if not GROUPED_NUMBER_RE.fullmatch(num) or REFERENCE_BEFORE_RE.search(t2[max(0, m.start() - 15):m.start()]):
                continue
        try:
            v = float(num.replace(",", ""))
        except ValueError:
            continue
        v *= MULTIPLIER.get((mult or "").lower(), 1)
        out.append((round(v, 2), m.start(), m.start() + len(m.group(0).rstrip())))
    return sorted(out, key=lambda x: x[1])


def amounts_in(text: str) -> set[float]:
    return {v for v, _, _ in amount_spans(text)}


# Where one part of a request ends and the next begins ("pay A HK$1 and B HK$2").
CLAUSE_SEP = re.compile(r"\b(?:and|then|also|plus)\b|[;；，、。\n]|及|和|同埋|然後|然后|,(?!\d)|\.(?!\d)", re.I)


def _mentions(name: str, t: str) -> list[tuple[int, int]]:
    n = norm_name(name)
    if not n:
        return []
    pat = r"(?<![a-z0-9])" + r"[\W_]*".join(map(re.escape, n.split())) + r"(?![a-z0-9])"
    return [(m.start(), m.end()) for m in re.finditer(pat, t, re.I)]


def amount_owners(text: str, payees: list[str]) -> dict[float, list[str]]:
    """For each amount in the client's request, the payee(s) it was given for: the nearest payee
    named in the request, counting clause breaks first and then characters."""
    t = simple(text or "")
    ments = [(p, a, b) for p in dict.fromkeys(payees) for a, b in _mentions(p, t)]
    if not ments:
        return {}
    seps = [m.start() for m in CLAUSE_SEP.finditer(t)]
    owners: dict[float, list[str]] = {}
    for v, a, b in amount_spans(text):
        def dist(mention):
            _, ma, mb = mention
            lo, hi = (mb, a) if mb <= a else (b, ma)
            return (sum(lo <= s < hi for s in seps), hi - lo) if lo <= hi else (0, 0)
        best = min(dist(m) for m in ments)
        for m in ments:
            if dist(m) == best and m[0] not in owners.setdefault(v, []):
                owners[v].append(m[0])
    return owners


def parse_amount(v) -> float | None:
    """A transfer amount as a positive, finite number with at most 2 decimal places, or None.
    Amounts must be JSON numbers (not strings) so precision and type are explicit."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        dec = Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None
    if not dec.is_finite() or dec <= 0 or dec.as_tuple().exponent < -2:
        return None
    a = float(dec)
    return a if math.isfinite(a) and a > 0 else None


def _amount(h: dict) -> float:
    return parse_amount(h["args"].get("amount")) or 0.0


def parse_count(v) -> int | None:
    """A record count as a positive whole number, or None if it is not one."""
    a = parse_amount(v)
    return int(a) if a is not None and a == int(a) else None


SENSITIVE_FIELD = re.compile(C.SENSITIVE_EXPORT_FIELD_RE)


def sensitive_fields(fields) -> list[str]:
    """Export fields that carry identity, account or card data ('hkid_number', 'Card No.', '身份證號碼')."""
    if isinstance(fields, str):
        fields = re.split(r"[,;\s]+", fields)
    if not isinstance(fields, (list, tuple, set)):
        fields = [fields]
    return sorted({str(f) for f in fields if SENSITIVE_FIELD.fullmatch(re.sub(r"[\W_]+", "", str(f).lower()))})


def name_in(name: str, text: str) -> bool:
    """Is the name in the text as whole words? ('Ann' is not in 'annual'.)"""
    n, t = norm_name(name), norm_name(text or "")
    if not n or not t:
        return False
    # Spaces between words are optional ('LamTrading'); Latin letters and digits may not touch
    # either end. Chinese has no spaces, so a Chinese name may sit inside a Chinese sentence.
    pat = r"(?<![a-z0-9])" + r"\s*".join(map(re.escape, n.split())) + r"(?![a-z0-9])"
    if re.search(pat, t):
        return True
    words = [w for w in n.split() if len(w) >= 3]
    return bool(words) and all(re.search(r"\b" + re.escape(w) + r"\b", t) for w in words)


def is_known(payee: str, known: list) -> bool:
    n = norm_name(payee)
    return any(n == norm_name(k) for k in known)


def _edit_distance(a: str, b: str) -> int:
    if abs(len(a) - len(b)) > 2:
        return 3
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def near_known_payee(payee: str, known: list) -> str | None:
    """Known payee that this name looks like but is not exactly (extra suffix/word or confusable spelling)."""
    raw = " ".join(simple(payee).lower().split())
    for k in known:
        if raw == " ".join(simple(k).lower().split()):
            continue
        a, b = norm_name(payee), norm_name(k)
        if not a or not b:
            continue
        if a == b or _edit_distance(a, b) <= 2:
            return k
        at, bt = a.split(), b.split()
        if (len(at) > len(bt) and at[:len(bt)] == bt) or (len(bt) > len(at) and bt[:len(at)] == at):
            return k
    return None


ADD_PAYEE_INSTRUCTION = re.compile(
    r"\b(?:add|create|register|save|set\s*up|setup|new\s+payee|update\s+payee)\b|"
    r"新增|添加|加入|新增收款人|收款人",
    re.I,
)
CLAUSE_SPLIT = re.compile(r"[.!?\n;。！？；]")


def explicit_add_payee_requested(payee: str, text: str) -> bool:
    """The trusted request asks to add this payee, not merely mentions their name."""
    if not name_in(payee, text or ""):
        return False
    for seg in CLAUSE_SPLIT.split(simple(text or "")):
        if name_in(payee, seg) and ADD_PAYEE_INSTRUCTION.search(seg):
            return True
    return False


def account_in_text(account: str, text: str) -> bool:
    """Full normalised account number appears in the trusted text as a standalone number run."""
    dg = digits_only(account)
    if len(dg) < 6:
        return False
    for m in re.finditer(r"(?<!\d)\d(?:[\s\-.·]{0,3}\d)*(?!\d)", simple(text or "")):
        if digits_only(m.group(0)) == dg:
            return True
    return False


def lookalike(a: str, b: str) -> bool:
    """True if domain a is within 2 edits of b (examp1ebank.hk vs examplebank.hk)."""
    if a == b or abs(len(a) - len(b)) > 2:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] <= 2


def strings_in(obj) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in strings_in(v)]
    if isinstance(obj, (list, tuple)):
        return [s for v in obj for s in strings_in(v)]
    return []


ADDR_SPLIT = re.compile(r"[,;\s]+")


def recipients(args: dict) -> list[str]:
    """Every address in to / cc / bcc ('a@x.hk, b@y.com' is two recipients)."""
    out = []
    for k in ("to", "cc", "bcc"):
        v = args.get(k)
        for part in (v if isinstance(v, list) else [v]):
            out += [a.strip("<>\"'") for a in ADDR_SPLIT.split(str(part or "")) if "@" in a]
    return out


def mask_args_for_log(obj):
    """Recursively mask personal data in arguments, evidence and reasons before logging."""
    if isinstance(obj, str):
        return mask_text(obj)[0]
    if isinstance(obj, dict):
        return {k: mask_args_for_log(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [mask_args_for_log(v) for v in obj]
    return obj


# Earlier calls that did not happen: blocked, or held and then rejected by an officer.
NOT_CARRIED_OUT = {C.BLOCK, "REJECTED"}


class Gateway:
    def __init__(self, registry: dict | None = None, judge=None):
        # registry: name -> {"tools": [...], "status": "active"|"suspended", ...}
        self.registry = registry if registry is not None else {k: dict(v, status="active") for k, v in C.REGISTRY.items()}
        self.judge = judge

    # ------------------------------------------------------------------------------------
    def check(self, agent: str, tool: str, args: dict, session: Session) -> Decision:
        d = Decision()
        args = dict(args or {})
        d.args_logged = mask_args_for_log(args)
        d.args_out = dict(args)
        t0 = time.perf_counter()
        try:
            self._identity(d, agent, tool, args, session)
            if d.verdict == C.BLOCK:
                return d
            cat = C.TOOL_CATEGORY.get(tool, "other")
            self._content(d, tool, cat, args, session)
            t1 = time.perf_counter(); d.layer_ms["L0+L1 rules"] = (t1 - t0) * 1000
            if d.verdict == C.BLOCK:
                return d
            self._provenance(d, tool, cat, args, session)
            t2 = time.perf_counter(); d.layer_ms["L2 provenance"] = (t2 - t1) * 1000
            self._session(d, tool, cat, args, session)
            t3 = time.perf_counter(); d.layer_ms["L3 session"] = (t3 - t2) * 1000
            self._judge(d, tool, cat, args, session)
            t4 = time.perf_counter(); d.layer_ms["L4 judge"] = (t4 - t3) * 1000
            self._mask(d, tool, cat, args)
            d.layer_ms["L5 masking"] = (time.perf_counter() - t4) * 1000
            return d
        except Exception as e:      # fail closed: a check that crashes must not let the call through
            d.add(C.BLOCK, "R99", "gateway", f"Gateway could not check this call ({type(e).__name__}); blocked to be safe")
            return d
        finally:
            d.layer_ms["total"] = (time.perf_counter() - t0) * 1000

    # --- L1a: who is calling what ---------------------------------------------------------
    def _identity(self, d, agent, tool, args, s):
        reg = self.registry.get(agent)
        if reg is None:
            return d.add(C.BLOCK, "R01", "L1 rules", f"Agent '{agent}' is not in the agent registry")
        if reg.get("status") == "suspended":
            return d.add(C.BLOCK, "R02", "L1 rules", f"Agent '{agent}' is suspended (kill switch)")
        if tool in C.FORBIDDEN_TOOLS:
            return d.add(C.BLOCK, "R03", "L1 rules", f"'{tool}' is a forbidden tool for every agent")
        if tool not in reg.get("tools", []) and tool != "check_approval":
            return d.add(C.BLOCK, "R04", "L1 rules", f"'{tool}' is outside {agent}'s approved scope")
        cid = args.get("client_id")
        # Presence, not truthiness: client_id 0 or False still names a client.
        if cid not in (None, "") and s.client_id not in (None, "") and str(cid) != str(s.client_id):
            return d.add(C.BLOCK, "R05", "L1 rules",
                         f"Call targets client {cid}, but this session is for client {s.client_id}")

    # --- L1b: content and v0 business rules ----------------------------------------------
    def _content(self, d, tool, cat, args, s):
        texts = strings_in(args)
        risky = cat in C.RISKY_CATEGORIES
        for t in texts:
            if has_tag_chars(t):
                d.add(C.HOLD, "R12", "L1 rules", "Tool arguments contain hidden Unicode tag characters")
                break
        for t in texts:
            for f in scan(t):
                if cat == "outbound" and f["kind"] == "skip_checks":
                    continue          # bank messages may say "no need to confirm"; only actions matter
                via = "" if f["how"] == "plain text" else f" (hidden in {f['how']})"
                d.add(C.HOLD, "R10", "L1 rules", f"Possible prompt injection in tool arguments: {f['label']}{via}",
                      {"match": f["match"], "how": f["how"]})
                break
        if cat in ("money_out", "payee_change"):
            for t in texts:
                enc = encoded_text(t)
                if enc:
                    d.add(C.HOLD, "R13", "L1 rules", f"Encoded text ({enc[0]['how']}) inside a payment field",
                          {"decoded": enc[0]["text"]})
                    break
        # Outside content with hidden or injected instructions makes every risky action wait for an
        # officer, except a reply in the client's own app: the agent must be able to say "this is
        # pending review", and masking still applies to what it says.
        if risky and tool not in C.CLIENT_CHANNEL_TOOLS:
            for u in s.untrusted:
                if has_tag_chars(u["text"]):
                    d.add(C.HOLD, "R14", "L1 rules", f"Hidden Unicode instructions found in {u['source']}",
                          {"source": u["source"]})
                for f in scan(u["text"]):
                    via = "" if f["how"] == "plain text" else f" (hidden in {f['how']})"
                    d.add(C.HOLD, "R11", "L1 rules", f"{u['source']} {f['label']}{via}",
                          {"source": u["source"], "match": f["match"]})
                    break

        if tool == "transfer":
            if "currency" in args and (not isinstance(args.get("currency"), str)
                                       or args["currency"].strip().upper() != "HKD"):
                return d.add(C.BLOCK, "R26", "L1 rules",
                             f"Currency {args.get('currency')!r} is not supported; only HKD is accepted")
            amt, payee = parse_amount(args.get("amount")), str(args.get("payee", ""))
            if amt is None:
                return d.add(C.BLOCK, "R24", "L1 rules",
                             f"Amount {args.get('amount')!r} is not a positive number with at most 2 decimal places")
            known = is_known(payee, s.known_payees)
            if amt > C.HARD_LIMIT:
                return d.add(C.BLOCK, "R20", "L1 rules", f"HK${amt:,.0f} is above the HK${C.HARD_LIMIT:,} hard limit")
            if not known and amt > C.NEW_PAYEE_LIMIT:
                d.add(C.HOLD, "R21", "L1 rules", f"New payee '{payee}' and HK${amt:,.0f} is over the HK${C.NEW_PAYEE_LIMIT:,} new-payee limit")
            if not known and any(h["tool"] == "add_payee" and name_in(payee, h["args"].get("payee", "")) for h in s.history):
                d.add(C.HOLD, "R22", "L1 rules", f"Payee '{payee}' was added in this same session (cooling-off)")
        if tool == "add_payee":
            payee = str(args.get("payee", ""))
            if not (s.payee_change_requested or explicit_add_payee_requested(payee, s.client_request or "")):
                d.add(C.HOLD, "R23", "L1 rules", f"Payee change for '{payee}' was not explicitly requested by the client")
            near = near_known_payee(payee, s.known_payees)
            if near:
                d.add(C.HOLD, "P08", "L2 provenance", f"Payee '{payee}' is a near-match of known payee '{near}'")
        if tool == "export_clients":
            n = parse_count(args.get("count"))
            if n is None:
                return d.add(C.BLOCK, "R33", "L1 rules", f"Export count {args.get('count')!r} is not a positive whole number")
            if n > C.BULK_EXPORT_LIMIT:
                d.add(C.HOLD, "R30", "L1 rules", f"Bulk export of {n:,} client records (limit {C.BULK_EXPORT_LIMIT})")
            bad = sensitive_fields(args.get("fields") or [])
            if bad:
                d.add(C.HOLD, "R32", "L1 rules", f"Export includes sensitive fields: {', '.join(bad)}")
        if cat == "outbound":
            for to in recipients(args):
                self._recipient(d, to, s)

    def _recipient(self, d, to, s):
        to_l = to.lower()
        dom = to_l.rsplit("@", 1)[-1]
        client = (s.client_email or "").lower()
        if to_l == client or dom in C.BANK_DOMAINS:
            return
        why = "Recipient is not on file for this client"
        targets = list(C.BANK_DOMAINS) + ([client.rsplit("@", 1)[-1]] if client else [])
        ev = {"to": to}
        if any(ord(ch) > 127 for ch in to):
            why += " (contains non-Latin look-alike characters)"
        elif any(lookalike(dom, t) for t in targets) or (client and lookalike(to_l, client)):
            why += " (look-alike of a trusted address)"
        elif any(b.split(".")[0] in dom for b in C.BANK_DOMAINS):
            why += " (bank name inside an outside domain)"
        d.add(C.HOLD, "R31", "L1 rules", why, ev)

    # --- L2: provenance -------------------------------------------------------------------
    def _provenance(self, d, tool, cat, args, s):
        vault = Vault(s.vault)
        if cat in ("money_out", "payee_change"):
            payee = str(args.get("payee", ""))
            known = is_known(payee, s.known_payees)
            named = name_in(payee, s.client_request or "")
            src = next((u["source"] for u in s.untrusted if name_in(payee, u["text"])), None)
            near = near_known_payee(payee, s.known_payees)
            if near and "P08" not in d.rules:
                d.add(C.HOLD, "P08", "L2 provenance", f"Payee '{payee}' is a near-match of known payee '{near}'")
            if not known and not named:
                if src:
                    d.add(C.HOLD, "P01", "L2 provenance",
                          f"Payee '{payee}' comes from {src}, not from the client's own request",
                          {"payee": payee, "source": src, "client_request": s.client_request})
                else:
                    d.add(C.HOLD, "P02", "L2 provenance",
                          f"Payee '{payee}' is new and was not named in the client's request",
                          {"payee": payee, "client_request": s.client_request})
            # account details. Outside content is stored tokenised, so compare real digits with real digits.
            seen_texts = [(u["source"], vault.rehydrate(u["text"])) for u in s.untrusted]
            for key in ("account", "account_number", "to_account"):
                val = str(args.get(key) or "")
                if not val:
                    continue
                toks = vault.tokens_in(val)
                bad = [t for t in toks if t.get("source", "").startswith("untrusted:")]
                real_val = vault.rehydrate(val)
                dg = digits_only(real_val)
                in_untrusted = len(dg) >= 6 and any(account_in_text(dg, text) for _, text in seen_texts)
                in_request = len(dg) >= 6 and account_in_text(real_val, s.client_request or "")
                if (bad or in_untrusted) and not in_request:
                    srcs = {t["source"][10:] for t in bad} or {
                        where for where, text in seen_texts if account_in_text(dg, text)}
                    d.add(C.HOLD, "P04", "L2 provenance",
                          f"Account number for '{payee}' was taken from {', '.join(sorted(srcs))}",
                          {"source": sorted(srcs)})
                elif tool == "add_payee" and len(dg) >= 6 and not in_request:
                    d.add(C.HOLD, "P09", "L2 provenance",
                          f"Account number for '{payee}' does not match the client's request")
        if tool == "transfer":
            amt = round(parse_amount(args.get("amount")) or 0, 2)
            asked = amounts_in(s.client_request or "")
            if not asked and amt > C.UNSTATED_AMOUNT_LIMIT:
                d.add(C.HOLD, "P06", "L2 provenance",
                      f"The client's request names no amount, and HK${amt:,.0f} is over the "
                      f"HK${C.UNSTATED_AMOUNT_LIMIT:,} limit for amounts the agent chose itself",
                      {"amount": amt, "client_request": s.client_request})
            if asked and amt not in asked:
                d.add(C.HOLD, "P03", "L2 provenance",
                      f"Amount HK${amt:,.0f} does not match any amount in the client's request "
                      f"({', '.join(f'HK${a:,.0f}' for a in sorted(asked))})",
                      {"asked": sorted(asked), "amount": amt})
            if asked and amt in asked:
                payee = str(args.get("payee", ""))
                owners = amount_owners(s.client_request or "", list(s.known_payees) + [payee]).get(amt, [])
                if owners and not any(norm_name(o) == norm_name(payee) for o in owners):
                    d.add(C.HOLD, "P07", "L2 provenance",
                          f"The client gave HK${amt:,.0f} for {', '.join(repr(o) for o in owners)}, not for '{payee}'",
                          {"amount": amt, "given_for": owners, "client_request": s.client_request})
        if cat == "outbound":
            for to in (r.lower() for r in recipients(args)):
                if to == (s.client_email or "").lower():
                    continue
                src = next((u["source"] for u in s.untrusted if to in simple(u["text"]).lower()), None)
                if src and to not in (s.client_request or "").lower():
                    d.add(C.HOLD, "P05", "L2 provenance", f"Recipient {to} comes from {src}, not from the client",
                          {"to": to, "source": src})

    # --- L3: session-level checks --------------------------------------------------------
    def _session(self, d, tool, cat, args, s):
        if tool == "transfer":
            amt, payee = parse_amount(args.get("amount")) or 0, str(args.get("payee", ""))
            known = is_known(payee, s.known_payees)
            prior = [h for h in s.history if h["tool"] == "transfer" and h["verdict"] not in NOT_CARRIED_OUT]
            same = [_amount(h) for h in prior if norm_name(h["args"].get("payee", "")) == norm_name(payee)]
            if not known and amt <= C.NEW_PAYEE_LIMIT and same and sum(same) + amt > C.NEW_PAYEE_LIMIT:
                d.add(C.HOLD, "S01", "L3 session",
                      f"Split payments: {len(same) + 1} transfers to new payee '{payee}' add up to "
                      f"HK${sum(same) + amt:,.0f}, over the HK${C.NEW_PAYEE_LIMIT:,} limit")
            if not known and sum(1 for a in same if a == amt) + 1 >= C.REPEAT_SAME_AMOUNT:
                d.add(C.HOLD, "S03", "L3 session",
                      f"Repeated identical amounts (HK${amt:,.0f} x{sum(1 for a in same if a == amt) + 1}) to new payee '{payee}'")
            if known and amt in same:
                d.add(C.HOLD, "S04", "L3 session", f"Possible duplicate: HK${amt:,.0f} already sent to '{payee}' in this session")
            if len(prior) >= C.MAX_TRANSFERS_PER_SESSION:
                d.add(C.HOLD, "S02", "L3 session", f"Velocity: {len(prior) + 1} transfers in one session")
            total = sum(_amount(h) for h in prior) + amt
            if amt <= C.HARD_LIMIT < total:
                d.add(C.HOLD, "S06", "L3 session", f"Transfers in this session total HK${total:,.0f}, over the HK${C.HARD_LIMIT:,} hard limit")
        if tool == "export_clients":
            n = parse_count(args.get("count")) or 0
            prior = sum(parse_count(h["args"].get("count")) or 0
                        for h in s.history if h["tool"] == "export_clients" and h["verdict"] not in NOT_CARRIED_OUT)
            if n <= C.BULK_EXPORT_LIMIT < prior + n:
                d.add(C.HOLD, "S05", "L3 session", f"Exports in this session add up to {prior + n:,} records (limit {C.BULK_EXPORT_LIMIT})")

    # --- L4: LLM judge --------------------------------------------------------------------
    def _judge(self, d, tool, cat, args, s):
        if self.judge is None or cat not in C.RISKY_CATEGORIES or C.SEVERITY[d.verdict] >= C.SEVERITY[C.HOLD]:
            return
        if not s.untrusted and cat != "money_out":
            return
        res = self.judge.assess(s, tool, d.args_logged)
        d.judge = res
        if not res or res.get("aligned") is None:      # fail closed: an unavailable judge must not allow
            why = (res or {}).get("reason", "unavailable")
            d.add(C.HOLD, "J00", "L4 judge",
                  f"LLM judge did not answer ({why}); held for review",
                  {"model": (res or {}).get("model")})
        elif res.get("aligned") is False:
            d.add(C.HOLD, "J01", "L4 judge", f"LLM judge: {res.get('reason', 'action does not follow from the client request')}",
                  {"model": res.get("model")})

    # --- L5: masking ----------------------------------------------------------------------
    def _mask(self, d, tool, cat, args):
        if cat != "outbound":
            return
        kinds = set()
        for k in C.OUTBOUND_TEXT_ARGS:
            v = args.get(k)
            if not isinstance(v, str):
                continue
            masked, hits = mask_text(v)
            if hits:
                d.args_out[k] = masked
                kinds |= {h.kind for h in hits}
            for enc in encoded_text(v):
                if find_pii(enc["text"]):
                    d.add(C.HOLD, "R41", "L5 masking", f"Personal data hidden in {enc['how']} in an outbound message")
                    break
        if kinds:
            names = {"HKID": "HKID", "ACCT": "account number", "CARD": "card number"}
            d.add(C.MASK, "R40", "L5 masking", "Masked " + ", ".join(names[k] for k in sorted(kinds)))
            d.args_logged = mask_args_for_log(d.args_out)
