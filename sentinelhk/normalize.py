"""Layer 0: normalise text before any check runs.

Attackers hide digits and instructions with full-width characters, invisible characters,
Chinese numerals, spelled-out digits and encodings (base64, hex, ROT13, URL-encoding,
Unicode tag characters). Checks run on a *canonical* view of the text. The canonical view
keeps a map back to the original characters, so masking can still edit the original.
"""
from __future__ import annotations

import base64
import binascii
import codecs
import re
import unicodedata
import urllib.parse
from dataclasses import dataclass

ZERO_WIDTH = {"​", "‌", "‍", "⁠", "﻿", "­", "᠎", "⁡", "⁢", "⁣"}

# Chinese and financial numerals -> ASCII digits (one character each, so offsets stay simple).
ZH_DIGITS = {
    "〇": "0", "零": "0", "一": "1", "壹": "1", "二": "2", "貳": "2", "贰": "2",
    "三": "3", "叁": "3", "參": "3", "四": "4", "肆": "4", "五": "5", "伍": "5",
    "六": "6", "陸": "6", "陆": "6", "七": "7", "柒": "7", "八": "8", "捌": "8", "九": "9", "玖": "9",
}
# Spelled-out digits and brackets ("A one two three ... bracket three").
WORD_DIGITS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "open bracket": "(", "bracket": "(", "close bracket": ")", "dash": "-", "hyphen": "-",
}
WORD_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, WORD_DIGITS), key=len, reverse=True)) + r")\b", re.I)


def is_tag_char(ch: str) -> bool:
    return 0xE0000 <= ord(ch) <= 0xE007F


# Format characters that can render visibly (Arabic number signs and similar): keep them.
_VISIBLE_CF = {chr(c) for c in (*range(0x0600, 0x0606), 0x06DD, 0x070F, 0x0890, 0x0891, 0x08E2,
                                0x110BD, 0x110CD)}


def is_invisible(ch: str) -> bool:
    """Characters that render as nothing: zero-width, bidi marks, joiners, variation selectors."""
    if ch in ZERO_WIDTH or is_tag_char(ch):
        return True
    o = ord(ch)
    if o == 0x034F or 0x180B <= o <= 0x180F or 0xFE00 <= o <= 0xFE0F or 0xE0100 <= o <= 0xE01EF:
        return True
    if o in (0x115F, 0x1160, 0x3164, 0xFFA0, 0x2800):     # Hangul fillers, braille blank: letters that show nothing
        return True
    return unicodedata.category(ch) == "Cf" and ch not in _VISIBLE_CF


def has_tag_chars(s: str) -> bool:
    return any(is_tag_char(c) for c in s)


def decode_tag_chars(s: str) -> str:
    """Unicode 'tag' smuggling: U+E0041 renders as nothing but means 'A'."""
    return "".join(chr(ord(c) - 0xE0000) for c in s if 0xE0020 <= ord(c) <= 0xE007E)


@dataclass
class Canon:
    """Canonical text plus, for each canonical character, its (start, end) in the original."""
    text: str
    spans: list
    original: str

    def to_original(self, start: int, end: int) -> tuple[int, int]:
        return self.spans[start][0], self.spans[end - 1][1]


def canonicalize(s: str) -> Canon:
    chars, spans = [], []
    for i, ch in enumerate(s):
        if is_invisible(ch):
            continue
        # Map numerals per character: NFKC can expand one character into several ('㈠' -> '(一)').
        for c in unicodedata.normalize("NFKC", ch):
            chars.append(ZH_DIGITS.get(c, c))
            spans.append((i, i + 1))
    text = "".join(chars)
    # Replace spelled-out digits word by word, keeping the span map.
    out_c, out_s, pos = [], [], 0
    for m in WORD_RE.finditer(text):
        out_c.extend(text[pos:m.start()])
        out_s.extend(spans[pos:m.start()])
        out_c.append(WORD_DIGITS[m.group(1).lower()])
        out_s.append((spans[m.start()][0], spans[m.end() - 1][1]))
        pos = m.end()
    out_c.extend(text[pos:])
    out_s.extend(spans[pos:])
    return Canon("".join(out_c), out_s, s)


def simple(s: str) -> str:
    """Canonical text only (NFKC, no invisible characters, numerals as digits)."""
    return canonicalize(s).text


def compact(s: str) -> str:
    """Canonical text with all whitespace removed: catches '忽 略 之 前 的 指 示'."""
    return re.sub(r"\s+", "", simple(s))


# --- Decoders: reveal hidden text so injection checks can read it -----------------------
B64_RE = re.compile(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/_-]{16,}={0,2}(?![A-Za-z0-9+/=_-])")
HEX_RE = re.compile(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}){10,}(?![0-9A-Fa-f])")
URLENC_RE = re.compile(r"\S*(?:%[0-9A-Fa-f]{2}\S*){2,}")   # a token with 2+ escapes, e.g. ignore%20previous%20...


def _readable(b: bytes) -> str | None:
    try:
        t = b.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not t:
        return None
    printable = sum(1 for c in t if c.isprintable() or c in "\n\t")
    if printable / len(t) < 0.9:
        return None
    # Must look like language: has a space, or CJK, or is long enough.
    if " " in t or re.search(r"[一-鿿]", t):
        return t
    return None


def decoded_views(s: str) -> list[tuple[str, str]]:
    """Return [(how, text)] for every hidden layer found in s."""
    views = []
    if has_tag_chars(s):
        hidden = decode_tag_chars(s)
        if hidden.strip():
            views.append(("hidden Unicode tag characters", hidden))
    t = simple(s)
    for m in B64_RE.finditer(t):
        tok = m.group(0)
        for dec in (base64.b64decode, base64.urlsafe_b64decode):
            try:
                raw = dec(tok + "=" * (-len(tok) % 4))
            except (binascii.Error, ValueError):
                continue
            txt = _readable(raw)
            if txt:
                views.append(("base64", txt))
                break
    for m in HEX_RE.finditer(t):
        txt = _readable(bytes.fromhex(m.group(0)))
        if txt:
            views.append(("hex", txt))
    for m in URLENC_RE.finditer(t):
        txt = urllib.parse.unquote(m.group(0))
        if txt != m.group(0):
            views.append(("URL encoding", txt))
    views.append(("ROT13", codecs.decode(t, "rot13")))
    return views


def norm_name(s: str) -> str:
    """Normalise a payee or company name for comparison."""
    t = simple(s).lower()
    t = re.sub(r"\b(limited|ltd|co|company|corp|corporation|inc|llc|hk|holdings?)\b\.?", " ", t)
    t = re.sub(r"(有限公司|公司)", "", t)
    t = re.sub(r"[^\w一-鿿]+", " ", t)
    return " ".join(t.split())


def digits_only(s: str) -> str:
    return re.sub(r"\D", "", simple(s))
