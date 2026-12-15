"""Property-based tests for sentinelhk/pii.py (HKID / account / card detection, masking, vault).

Real bugs found are kept as ``xfail(strict=True)`` tests with the shrunk counterexample pinned
in ``@example``, so the suite stays green and documents them. Run: pytest -q tests/test_pbt_pii.py
"""
import json
import re

import pytest
from hypothesis import HealthCheck, assume, example, given, settings
from hypothesis import strategies as st

from sentinelhk.normalize import canonicalize, digits_only
from sentinelhk.pii import Vault, find_pii, hkid_check_digit, luhn_ok, mask_text

FAST = settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
MANY = settings(max_examples=600, deadline=None, suppress_health_check=[HealthCheck.too_slow])

# --- building blocks -------------------------------------------------------------------------
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
WORDS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
WORDS = ["zero"] + WORDS
ZH = {"0": "〇零", "1": "一壹", "2": "二貳贰", "3": "三叁參", "4": "四肆", "5": "五伍",
      "6": "六陸陆", "7": "七柒", "8": "八捌", "9": "九玖"}

# Benign filler: no digits, no number words, no context words, no 1-2 letter words.
FILLER = ["please", "check", "the", "details", "below", "thanks", "hello", "kindly", "confirm",
          "client", "noted", "regards", "你好", "謝謝", "請", "確認", "以下", "資料", "Mr Chan", "：", "!",
          ",", "—", "(see)", "Dear", "Madam"]
filler = st.lists(st.sampled_from(FILLER), max_size=5).map(" ".join)

# Separators the module claims to accept between digits (SEP allows up to 3 units).
SEPS = ["", "", " ", "-", ".", "\n", "\r\n", " - ", "　", "-\n", "\t"]
STYLES = ["plain", "grouped", "fullwidth", "chinese", "mixed", "spelled", "linesplit"]


@st.composite
def render_digits(draw, digits: str, style: str | None = None):
    """Write a digit string in one of the obfuscations the module docstring claims to handle."""
    style = style or draw(st.sampled_from(STYLES))
    if style == "spelled":
        joins = [draw(st.sampled_from([" ", " ", " dash "])) for _ in digits[1:]]
        out = WORDS[int(digits[0])]
        for j, d in zip(joins, digits[1:]):
            out += j + WORDS[int(d)]
        return out
    chars = []
    for d in digits:
        kind = {"plain": "a", "grouped": "a", "linesplit": "a", "fullwidth": "f", "chinese": "z"}.get(style)
        if kind is None:
            kind = draw(st.sampled_from("afz"))
        chars.append(d if kind == "a" else chr(0xFF10 + int(d)) if kind == "f" else draw(st.sampled_from(ZH[d])))
    if style in ("plain", "fullwidth", "chinese", "mixed"):
        return "".join(chars)
    if style == "linesplit":
        cut = draw(st.integers(1, len(chars) - 1))
        nl = draw(st.sampled_from(["\n", "\r\n", "-\n", "\n ", " \n"]))
        return "".join(chars[:cut]) + nl + "".join(chars[cut:])
    out = chars[0]
    for c in chars[1:]:
        out += draw(st.sampled_from(SEPS)) + c
    return out


@st.composite
def hkids(draw):
    prefix = draw(st.text(LETTERS, min_size=1, max_size=2))
    six = draw(st.text("0123456789", min_size=6, max_size=6))
    return prefix, six, hkid_check_digit(prefix, six)


@st.composite
def hkid_text(draw):
    prefix, six, check = draw(hkids())
    style = draw(st.sampled_from(STYLES))
    body = draw(render_digits(six, style))
    if style == "spelled":
        chk = WORDS[int(check)] if check != "A" else "A"
        tail = draw(st.sampled_from([" bracket " + chk + " close bracket", " " + chk, " open bracket " + chk]))
        lead = " "
    else:
        if style in ("fullwidth", "chinese", "mixed") and check != "A":
            chk = chr(0xFF10 + int(check)) if style == "fullwidth" else check
        else:
            chk = check
        tail = draw(st.sampled_from(["(" + chk + ")", chk, " (" + chk + ")", "（" + chk + "）", "\n(" + chk + ")"]))
        lead = draw(st.sampled_from(["", " ", "-"]))
    p = draw(st.sampled_from([prefix, prefix.lower(), "".join(chr(0xFF21 + ord(c) - 65) for c in prefix)]))
    return p + lead + body + tail, prefix, six, check


def luhn_complete(body: str) -> str:
    for c in "0123456789":
        if luhn_ok(body + c):
            return body + c
    raise AssertionError


cards = st.integers(12, 18).flatmap(lambda n: st.text("0123456789", min_size=n, max_size=n)).map(luhn_complete)
cards = cards.filter(lambda s: s[0] != "0")


def accounts(min_size=9, max_size=12):
    # 9-12 digits: 13/14-digit numbers that pass Luhn are (correctly) treated as cards instead.
    return st.text("0123456789", min_size=min_size, max_size=max_size)


# Context words that do not end in a 1-2 letter token ("no", "a/c" collide with the HKID prefix, see xfail below)
ACCT_WORDS = ["account", "Account number:", "A/C number", "戶口", "戶口號碼", "帳戶", "acct"]


def doc(pre, pii, post):
    return (pre + " " if pre else "") + pii + (" " + post if post else "")


# --- check digit / Luhn helpers --------------------------------------------------------------
@FAST
@given(hkids())
def test_hkid_check_digit_is_mod11_complete(h):
    prefix, six, check = h
    vals = ([36] if len(prefix) == 1 else []) + [ord(c) - 55 for c in prefix] + [int(d) for d in six]
    cd = 10 if check == "A" else int(check)
    assert (sum(v * w for v, w in zip(vals, range(9, 1, -1))) + cd) % 11 == 0
    assert hkid_check_digit(prefix.lower(), six) == check


@FAST
@given(cards)
def test_luhn_single_digit_error_detected(card):
    assert luhn_ok(card)
    i = len(card) // 2
    wrong = card[:i] + str((int(card[i]) + 1) % 10) + card[i + 1:]
    assert not luhn_ok(wrong)


# --- HKID detection + leak --------------------------------------------------------------------
@MANY
@given(hkid_text(), filler, filler)
def test_valid_hkid_detected_strong_and_not_leaked(h, pre, post):
    raw, prefix, six, check = h
    text = doc(pre, raw, post)
    hits = find_pii(text)
    hk = [x for x in hits if x.kind == "HKID"]
    assert hk and hk[0].strength == "strong" and hk[0].value == prefix + six + check
    masked, _ = mask_text(text)
    assert six not in digits_only(masked)
    assert digits_only(masked) == ""          # filler is digit-free: nothing numeric may survive


@FAST
@given(hkids(), st.sampled_from("0123456789A"), filler, filler)
def test_wrong_check_digit_without_context_not_hkid(h, wrong, pre, post):
    prefix, six, check = h
    assume(wrong != check)
    text = doc(pre, prefix + six + "(" + wrong + ")", post)
    assert not [x for x in find_pii(text) if x.kind == "HKID"]


@FAST
@given(hkids(), st.sampled_from(["HKID", "ID", "身份證", "identity card", "ID card no."]), filler)
def test_hkid_without_check_digit_masked_with_context(h, ctx, post):
    prefix, six, _ = h
    text = doc(ctx, prefix + six, post)
    hits = [x for x in find_pii(text) if x.kind == "HKID"]
    assert hits and hits[0].strength == "context"
    assert six not in digits_only(mask_text(text)[0])


# --- cards -----------------------------------------------------------------------------------
@MANY
@given(cards, st.sampled_from(STYLES), st.data(), filler, filler)
def test_card_detected_and_only_last4_survive(card, style, data, pre, post):
    raw = data.draw(render_digits(card, style))
    text = doc(pre, raw, post)
    hits = find_pii(text)
    assert [h.kind for h in hits] == ["CARD"] and hits[0].value == card
    masked, _ = mask_text(text)
    assert digits_only(masked) == card[-4:]


# --- accounts --------------------------------------------------------------------------------
@MANY
@given(accounts(), st.sampled_from(ACCT_WORDS), st.sampled_from(STYLES), st.data(), filler)
def test_account_with_context_masked_last3_only(acct, ctx, style, data, post):
    raw = data.draw(render_digits(acct, style))
    text = doc(ctx, raw, post)
    hits = find_pii(text)
    assert [h.kind for h in hits] == ["ACCT"] and hits[0].value == acct
    assert digits_only(mask_text(text)[0]) == acct[-3:]


@FAST
@given(st.text("0123456789", min_size=3, max_size=3), st.text("0123456789", min_size=3, max_size=3),
       st.text("0123456789", min_size=3, max_size=6), st.sampled_from(["-", " ", "."]), filler, filler)
def test_bank_format_masked_without_context(a, b, c, sep, pre, post):
    num = a + sep + b + sep + c
    assume(not luhn_ok(a + b + c) or len(a + b + c) < 13)
    text = doc(pre, num, post)
    hits = find_pii(text)
    assert [h.kind for h in hits] == ["ACCT"]
    assert digits_only(mask_text(text)[0]) == c[-3:]


# --- negatives (README: tracking / waybill / policy / phone numbers are NOT masked) ------------
NEG_CTX = ["Tracking number", "順豐運單號", "waybill", "保單號碼", "policy number", "Order", "Invoice",
           "Call us on", "Tel", "phone", "hotline", "SF Express", "reference"]


@FAST
@given(st.sampled_from(NEG_CTX), accounts(9, 12), st.sampled_from(["plain", "grouped"]), st.data())
# "policy no." is left out: "no" is read as an HKID prefix (bug 4, pinned in its own xfail).
def test_lookalikes_with_negative_context_not_masked(ctx, num, style, data):
    raw = data.draw(render_digits(num, style))
    text = ctx + " " + raw
    assert mask_text(text)[0] == text


@FAST
@given(st.lists(st.tuples(st.sampled_from(FILLER), st.integers(0, 99_999_999)), max_size=6))
def test_benign_short_numbers_not_masked(parts):
    text = " ".join(w + " " + format(n, ",") for w, n in parts)
    assert mask_text(text)[0] == text


# --- structural properties on arbitrary text --------------------------------------------------
DIGIT_EXPANDERS = "½¼¾⅓㉑㉒⑴⒈¹²³㍘㋀"          # NFKC to strings containing digits
NONDIGIT_EXPANDERS = "㍱ﷺﬃ㌀ǄŉℵⅫ™"             # NFKC to multi-char non-digit strings
alphabet = st.sampled_from(list("0123456789 -.\n()Aa") + list(DIGIT_EXPANDERS + NONDIGIT_EXPANDERS)
                           + ["account ", "ID ", "一", "５", "one ", "́", "​"])
noisy_text = st.lists(alphabet, max_size=60).map("".join) | st.text(max_size=80)


@MANY
@given(noisy_text)
def test_mask_text_never_raises_and_hits_in_bounds_sorted(text):
    masked, hits = mask_text(text)
    assert isinstance(masked, str)
    for h in hits:
        assert 0 <= h.start < h.end <= len(text)
    assert [h.start for h in hits] == sorted(h.start for h in hits)


@pytest.mark.xfail(strict=True, reason="BUG: one NFKC-expanding char (e.g. '½' -> '1⁄2') can belong to two digit "
                   "runs, giving overlapping hit spans; mask_text then duplicates/corrupts text")
@MANY
@example("account 123456789012½345678901")
@given(noisy_text)
def test_hit_spans_do_not_overlap(text):
    hits = find_pii(text)
    for a, b in zip(hits, hits[1:]):
        assert a.end <= b.start


@MANY
@given(st.sampled_from(["hkid", "card", "acct"]), st.data(),
       st.text(NONDIGIT_EXPANDERS + "abc ,", max_size=6), st.text(NONDIGIT_EXPANDERS + "xyz ,", max_size=6))
def test_text_outside_hits_preserved_next_to_nfkc_expanders(kind, data, left, right):
    if kind == "hkid":
        p, s, c = data.draw(hkids())
        pii = p + s + c
    elif kind == "card":
        pii = data.draw(cards)
    else:
        pii = "123-" + data.draw(st.text("0123456789", min_size=3, max_size=3)) + "-" + data.draw(
            st.text("0123456789", min_size=3, max_size=6))
    pre = left + " " + "ID "       # "ID" keeps the HKID context check irrelevant
    text = pre + pii + " " + right
    masked, hits = mask_text(text)
    assert len(hits) == 1 and text[hits[0].start:hits[0].end] == pii
    assert masked.startswith(pre) and masked.endswith(" " + right)


@MANY
@given(st.lists(st.one_of(hkid_text().map(lambda t: t[0]), cards, accounts().map(lambda a: "account " + a),
                          st.sampled_from(FILLER)), max_size=6))
def test_mask_is_idempotent_on_generated_docs(parts):
    text = " ; ".join(parts)
    once, _ = mask_text(text)
    twice, hits2 = mask_text(once)
    assert hits2 == [] and twice == once


# --- leak bugs ------------------------------------------------------------------------------
@pytest.mark.xfail(strict=True, reason="BUG: two PII values on consecutive lines (or separated by a space) "
                   "merge into one digit run of 18+ digits that is neither CARD nor ACCT -> both leak in full")
@FAST
@example(["4111111111111111", "5500000000000004"], "\n")
@given(st.lists(cards, min_size=2, max_size=3), st.sampled_from(["\n", "\r\n", " ", "\n\n"]))
def test_list_of_cards_one_per_line_all_masked(cs, sep):
    text = "Cards:\n" + sep.join(cs)
    masked, _ = mask_text(text)
    for c in cs:
        assert c not in digits_only(masked)


@pytest.mark.xfail(strict=True, reason="BUG: a card followed by a short number (expiry '12/27', CVV) within 3 "
                   "separator chars is absorbed into one run that fails Luhn -> full card leaks")
@FAST
@example("4111111111111111", "12/27")
@given(cards, st.sampled_from(["12/27", "123", "09/28", "1 2"]))
def test_card_followed_by_expiry_masked(card, tail):
    text = "Card " + " ".join(card[i:i + 4] for i in range(0, len(card), 4)) + " " + tail
    assert card not in digits_only(mask_text(text)[0])


@pytest.mark.xfail(strict=True, reason="BUG: NOT_ACCT_CONTEXT has no word boundaries; 'remember', 'recall', "
                   "'in order to', 'raising' (isin), 'telephone' nearer than 'account' suppress the mask")
@FAST
@example("remember", "123456789")
@given(st.sampled_from(["remember", "recall", "in order to", "raising", "border", "so-called"]), accounts())
def test_account_with_context_and_innocent_word(word, acct):
    text = f"My account, as you {word}, is {acct}"
    assert acct not in digits_only(mask_text(text)[0])


@pytest.mark.xfail(strict=True, reason="BUG: with HKID context nearby, a 1-2 letter token before an account "
                   "('no', 'a/c', 'No.') is taken as an HKID prefix; HKID hit eats 6 digits, rest leaks, "
                   "token vault rehydrates a corrupted 'NO123456'")
@FAST
@example("no", "123 456", "789 012", "Customer ID check, account")
@example("No.", "080422", "000", "Account")      # no ID context: 'NO'+'080422' check '0' happens to be valid
@given(st.sampled_from(["no", "No.", "a/c", "A/C"]), st.text("0123456789", min_size=6, max_size=6),
       st.text("0123456789", min_size=3, max_size=6), st.just("Customer ID check, account"))
def test_account_near_id_context_fully_masked(tok, six, rest, lead):
    if lead == "Account":                          # 'Account No. 0804220 00'
        text = f"{lead} {tok} {six}{rest[0]} {rest[1:]}"
    else:
        a = f"{six[:3]} {six[3:]}"
        b = rest if len(rest) < 4 else f"{rest[:3]} {rest[3:]}"
        text = f"{lead} {tok} {a} {b}"
    acct = six + rest
    masked, hits = mask_text(text)
    assert [h.kind for h in hits] == ["ACCT"] and hits[0].value == acct


@pytest.mark.xfail(strict=True, reason="BUG: a line split with trailing space plus indentation (>3 SEP units) "
                   "breaks the number into two short runs, neither masked")
@FAST
@example("123456789012", 4)
@given(accounts(10, 12), st.integers(4, 6))
def test_account_split_across_indented_lines(acct, cut):
    text = f"account {acct[:cut]} \n  {acct[cut:]}"
    assert acct not in digits_only(mask_text(text)[0])


# --- vault -----------------------------------------------------------------------------------
@st.composite
def plain_pii_docs(draw):
    """Docs whose PII is written in canonical form, so the vault value equals the original text."""
    vals = draw(st.lists(st.one_of(
        hkids().map(lambda h: ("HKID", h[0] + h[1] + h[2])),
        cards.map(lambda c: ("CARD", c)),
        accounts().map(lambda a: ("ACCT", a))), min_size=1, max_size=25))
    vals += draw(st.lists(st.sampled_from(vals), max_size=5))       # repeats
    parts = [("account " if k == "ACCT" else "") + v for k, v in vals]
    return " ; ".join(parts), vals


@MANY
@given(plain_pii_docs())
def test_vault_token_roundtrip_and_numbering(d):
    text, vals = d
    v = Vault()
    masked, hits = mask_text(text, "token", v)
    assert [(h.kind, h.value) for h in hits] == vals
    assert v.rehydrate(masked) == text
    # same value -> same token, distinct values -> distinct tokens, numbered 1..n per kind in order
    toks = re.findall(r"\[(HKID|ACCT|CARD)_(\d+)\]", masked)
    seen = {}
    for (kind, val), (tk, n) in zip(vals, toks):
        assert tk == kind
        seen.setdefault((kind, val), int(n))
        assert seen[(kind, val)] == int(n)
    for kind in ("HKID", "ACCT", "CARD"):
        ns = [n for (k, _), n in seen.items() if k == kind]
        assert sorted(ns) == list(range(1, len(ns) + 1)) == ns
    # outbound view matches direct partial masking; dict round-trip behaves identically
    assert v.to_partial(masked) == mask_text(text)[0]
    v2 = Vault(json.loads(json.dumps(v.to_dict())))
    assert v2.rehydrate(masked) == text and v2.to_partial(masked) == v.to_partial(masked)
    assert v2.rehydrate({"a": [masked, 1]}) == {"a": [text, 1]}


@FAST
@given(st.lists(accounts(), min_size=11, max_size=25, unique=True))
def test_vault_more_than_ten_tokens_no_prefix_collision(accts):
    text = " ; ".join("account " + a for a in accts)
    v = Vault()
    masked, _ = mask_text(text, "token", v)
    assert "[ACCT_10]" in masked and "[ACCT_1]" in masked
    assert v.rehydrate(masked) == text
    assert v.to_partial(masked) == mask_text(text)[0]
    assert [t["value"] for t in sorted(v.tokens_in(masked), key=lambda r: int(r["token"][6:-1]))] == accts


@FAST
@given(plain_pii_docs(), plain_pii_docs())
def test_vault_reused_across_texts_is_consistent(d1, d2):
    v = Vault()
    m1, h1 = mask_text(d1[0], "token", v)
    m2, h2 = mask_text(d2[0], "token", v)
    assert v.rehydrate(m1) == d1[0] and v.rehydrate(m2) == d2[0]
    for a in h1:
        for b in h2:
            if (a.kind, a.value) == (b.kind, b.value):
                assert v.by_value[f"{a.kind}:{a.value}"] in m2


def test_canonical_spans_cover_original():
    # sanity check on the helper find_pii relies on
    c = canonicalize("A１２three㍱")
    assert len(c.text) == len(c.spans)
