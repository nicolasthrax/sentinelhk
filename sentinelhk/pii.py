"""Personal-data detection and masking for Hong Kong banking text.

Detects HKID numbers (with or without check digit), bank account numbers and card numbers,
including spaced, dashed, full-width, Chinese-numeral, spelled-out and line-split forms.

Two masking modes:
  partial  for text leaving the bank:   A******(*), ***-***-901, **** **** **** 1111
  token    for text going to the model: [HKID_1], [ACCT_1], [CARD_1]
Tokens are pseudonymous identifiers (HKMA Annex A, principle 5). The real values stay in a
vault inside the bank, and the gateway puts them back only for internal bank tools.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .normalize import Canon, canonicalize

SEP = r"(?:[ \t\-.　]|\r?\n){0,3}"   # what may sit between digits: spaces, dashes, dots, a line break

_SIX = r"\d" + (SEP + r"\d") * 5
# No left boundary here: find_pii checks it, so an HKID may start right where another ends.
HKID_RE = re.compile(
    r"([A-Za-z]{1,2})" + SEP + r"(" + _SIX + r")"
    r"(?:" + SEP + r"\(?[ \t]*([0-9Aa])(?:[ \t]*\))?)?(?![0-9])"
)
DIGIT_RUN_RE = re.compile(r"(?<![0-9])\d(?:" + SEP + r"\d)*")
DIGIT_GROUP_RE = re.compile(r"\d+")
WIDE_GAP_RE = re.compile(r"[ \t　\r\n]")   # a separator with whitespace in it: may sit between two numbers

HKID_CONTEXT = re.compile(r"(hkid|h\.k\.i\.d|\bid\b|i\.d\.|identity|身份證|身分證|身份证|證件|证件|id card)", re.I)
ACCT_CONTEXT = re.compile(r"(a/c|acct|account|acc\.? no|戶口|户口|帳戶|賬戶|账户|帳號|账号)", re.I)
NOT_ACCT_CONTEXT = re.compile(
    r"(track|waybill|order|parcel|courier|shipment|delivery no|運單|运单|單號|单号|快遞|快递|順豐|顺丰|sf express|"
    r"dhl|fedex|\bups\b|\bref\b|reference|invoice|policy|保單|保单|\bcase\b|isin|member|會員|phone|\btel\b|call|fax|"
    r"電話|电话|熱線|热线|hotline|mobile|手提)", re.I)


def hkid_check_digit(prefix: str, digits: str) -> str:
    prefix = prefix.upper()
    vals = ([36] if len(prefix) == 1 else []) + [ord(c) - 55 for c in prefix] + [int(d) for d in digits]
    total = sum(v * w for v, w in zip(vals, range(9, 1, -1)))
    cd = (11 - total % 11) % 11
    return "A" if cd == 10 else str(cd)


def luhn_ok(num: str) -> bool:
    d = [int(c) for c in num][::-1]
    return sum(x if i % 2 == 0 else (x * 2 - 9 if x * 2 > 9 else x * 2) for i, x in enumerate(d)) % 10 == 0


@dataclass
class Hit:
    kind: str        # HKID | ACCT | CARD
    start: int       # span in the ORIGINAL text
    end: int
    value: str       # normalised value, e.g. A1234563 or 012345678901
    strength: str    # strong | context


def _near(pattern: re.Pattern, text: str, start: int, end: int, before: int = 30, after: int = 20):
    """Distance from [start, end) to the closest match of pattern nearby, or None."""
    best = None
    lo = max(0, start - before)
    for m in pattern.finditer(text[lo:start]):
        best = start - (lo + m.end())
    m = pattern.search(text[end:end + after])
    if m and (best is None or m.start() < best):
        best = m.start()
    return best


def find_pii(text: str) -> list[Hit]:
    c: Canon = canonicalize(text)
    t = c.text
    hits: list[Hit] = []
    taken = [False] * len(t)

    pos, last_end = 0, -1
    while (m := HKID_RE.search(t, pos)) is not None:
        s0 = m.start()
        if s0 > 0 and t[s0 - 1].isascii() and t[s0 - 1].isalnum() and s0 != last_end:
            pos = s0 + 1          # inside a longer word or number: not an HKID start
            continue
        pos = m.end()
        prefix, six, check = m.group(1), re.sub(r"\D", "", m.group(2)), m.group(3)
        has_ctx = _near(HKID_CONTEXT, t, m.start(), m.end(), 25, 0) is not None
        if check and hkid_check_digit(prefix, six) == check.upper():
            strength = "strong"
        elif has_ctx:
            strength = "context"        # no or wrong check digit, but the text says it is an ID
        else:
            continue
        last_end = m.end()              # only a real HKID lets the next one start right after it
        a, b = c.to_original(m.start(), m.end())
        hits.append(Hit("HKID", a, b, prefix.upper() + six + (check or "").upper(), strength))
        for i in range(m.start(), m.end()):
            taken[i] = True

    for m in DIGIT_RUN_RE.finditer(t):
        # A run can touch an HKID ('A1234563 4111...'): check what is left on either side of it.
        i = m.start()
        while i < m.end():
            if taken[i] or not t[i].isdigit():
                i += 1
                continue
            j = i
            while j < m.end() and not taken[j]:
                j += 1
            while not t[j - 1].isdigit():
                j -= 1
            hits.extend(_digit_run_hits(c, i, j))
            i = j
    hits.sort(key=lambda h: h.start)
    return hits


def _classify(c: Canon, s: int, e: int, part: bool = False) -> Hit | None:
    """Card or account number in canonical span [s, e), or None.

    part: the span is cut from a longer digit run. Luhn alone passes 1 in 10 random cuts, so a
    card cut from a run next to 'tracking', 'ref', 'invoice'... is taken as part of that number."""
    t = c.text
    raw = re.sub(r"\D", "", t[s:e])
    n = len(raw)
    a, b = c.to_original(s, e)
    acct = _near(ACCT_CONTEXT, t, s, e)
    neg = _near(NOT_ACCT_CONTEXT, t, s, e)
    if 13 <= n <= 19 and luhn_ok(raw):
        if part and neg is not None and (acct is None or neg < acct):
            return None
        return Hit("CARD", a, b, raw, "strong")
    if not 9 <= n <= 14:
        return None
    bank_format = re.fullmatch(r"\d{3}[ \-.]\d{3}[ \-.]\d{3,6}", re.sub(r"\s*\r?\n\s*", "", t[s:e].strip()))
    if neg is not None and (acct is None or neg < acct):
        return None       # e.g. "Tracking number 123456789012": not an account
    if acct is not None or bank_format:
        return Hit("ACCT", a, b, raw, "context" if acct is not None else "format")
    return None


def _segments(t: str, s: int, e: int, wide_only: bool) -> list[tuple[int, int]]:
    """Split canonical span [s, e) of a digit run at its separator gaps (only whitespace gaps if wide_only)."""
    groups = [(s + g.start(), s + g.end()) for g in DIGIT_GROUP_RE.finditer(t[s:e])]
    out = [groups[0]]
    for gs, ge in groups[1:]:
        if wide_only and not WIDE_GAP_RE.search(t[out[-1][1]:gs]):
            out[-1] = (out[-1][0], ge)
        else:
            out.append((gs, ge))
    return out


def _digit_run_hits(c: Canon, s: int, e: int) -> list[Hit]:
    """A digit run may hold several numbers written side by side ('4111... 5555...', '123-456-789 987-654-321')."""
    t = c.text
    # Prefer a split at whitespace when every part is a number on its own: two accounts that
    # happen to pass Luhn together are still two accounts. '4111 1111 1111 1111' has no such split.
    wide = _segments(t, s, e, wide_only=True)
    if len(wide) > 1:
        parts = [_classify(c, ws, we) for ws, we in wide]
        if all(parts):
            return parts
    whole = _classify(c, s, e)
    if whole:
        return [whole]
    # Otherwise take the longest number from the left, group by group. Only spans of 9-19 digits
    # can be a card or account, which keeps this linear in the run length.
    pieces = _segments(t, s, e, wide_only=False)
    ndig = [0]
    for ps, pe in pieces:
        ndig.append(ndig[-1] + pe - ps)
    hits, i = [], 0
    while i < len(pieces):
        hi = i
        while hi + 1 < len(pieces) and ndig[hi + 2] - ndig[i] <= 19:
            hi += 1
        found = None
        for j in range(hi, i - 1, -1):
            if ndig[j + 1] - ndig[i] < 9:
                break
            if (i, j) != (0, len(pieces) - 1):      # the whole run was already tried
                found = _classify(c, pieces[i][0], pieces[j][1], part=True)
            if found:
                hits.append(found)
                i = j + 1
                break
        if not found:
            i += 1
    return hits


def _partial(h: Hit, original: str) -> str:
    if h.kind == "HKID":
        return h.value[0] + "******(*)"
    if h.kind == "CARD":
        return "**** **** **** " + h.value[-4:]
    return "***-***-" + h.value[-3:]


class Vault:
    """Maps real values to tokens for one session. Lives inside the bank only."""

    def __init__(self, data: dict | None = None):
        data = data or {}
        self.by_token: dict = data.get("by_token", {})     # token -> {"value", "kind", "source"}
        self.by_value: dict = data.get("by_value", {})     # kind:value -> token

    def token_for(self, h: Hit, source: str) -> str:
        key = f"{h.kind}:{h.value}"
        if key not in self.by_value:
            n = sum(1 for v in self.by_token.values() if v["kind"] == h.kind) + 1
            tok = f"[{h.kind}_{n}]"
            self.by_value[key] = tok
            self.by_token[tok] = {"value": h.value, "kind": h.kind, "source": source}
        return self.by_value[key]

    def rehydrate(self, obj):
        """Put real values back into tool arguments (internal bank tools only)."""
        if isinstance(obj, str):
            for tok, rec in self.by_token.items():
                obj = obj.replace(tok, rec["value"])
            return obj
        if isinstance(obj, dict):
            return {k: self.rehydrate(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.rehydrate(v) for v in obj]
        return obj

    def to_partial(self, s: str) -> str:
        """Replace tokens with the partial masks a client may see (outbound text)."""
        for tok, rec in self.by_token.items():
            if tok in s:
                s = s.replace(tok, _partial(Hit(rec["kind"], 0, 0, rec["value"], ""), ""))
        return s

    def tokens_in(self, s: str) -> list[dict]:
        return [dict(rec, token=tok) for tok, rec in self.by_token.items() if tok in s]

    def to_dict(self):
        return {"by_token": self.by_token, "by_value": self.by_value}


def mask_text(text: str, mode: str = "partial", vault: Vault | None = None, source: str = "") -> tuple[str, list[Hit]]:
    hits = find_pii(text)
    out = text
    ordered = sorted(hits, key=lambda h: h.start)
    # tokens are numbered in reading order ([ACCT_1] is the first account in the text)
    reps = [vault.token_for(h, source) if (mode == "token" and vault is not None) else _partial(h, text) for h in ordered]
    for h, rep in reversed(list(zip(ordered, reps))):
        out = out[:h.start] + rep + out[h.end:]
    return out, hits
