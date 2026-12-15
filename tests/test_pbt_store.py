"""Property-based tests for the audit store (hash chain, anchor, export, holds, mode, registry,
overview), the Session round trip and the regulatory rule mapping.

Every example gets its own temporary directory: SENTINEL_DB points into it, so the database, its
WAL and the anchor file (<db>.head.json) never touch the repository's data/ folder.
Run: python -m pytest -q tests/test_pbt_store.py
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from hypothesis import HealthCheck, assume, given, note, settings
from hypothesis import strategies as st
from hypothesis.stateful import (Bundle, RuleBasedStateMachine, consumes, initialize, invariant, precondition,
                                 rule)

from sentinelhk import config as C
from sentinelhk import regmap, store
from sentinelhk.session import Session

REPO_DATA = (Path(__file__).resolve().parent.parent / "data").resolve()

DB_SETTINGS = settings(max_examples=60, deadline=None,
                       suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])


@contextmanager
def fresh_db():
    """A brand-new database + anchor in a temp dir, for one Hypothesis example."""
    old = os.environ.get("SENTINEL_DB")
    with tempfile.TemporaryDirectory(prefix="sentinel-pbt-") as d:
        os.environ["SENTINEL_DB"] = str(Path(d) / "t.db")
        store._VERIFY_CACHE.clear()
        try:
            assert REPO_DATA not in store.db_path().resolve().parents
            assert REPO_DATA not in store.anchor_path().resolve().parents
            yield Path(d)
        finally:
            store._VERIFY_CACHE.clear()
            if old is None:
                os.environ.pop("SENTINEL_DB", None)
            else:
                os.environ["SENTINEL_DB"] = old


def raw(sql: str, params=()):
    """Write straight to SQLite, as an attacker with file access would (no anchor update)."""
    con = sqlite3.connect(store.db_path(), isolation_level=None)
    try:
        con.execute(sql, params)
    finally:
        con.close()


def raw_rows() -> list[dict]:
    with store.connect() as con:
        return [dict(r) for r in con.execute("SELECT * FROM audit ORDER BY id")]


# --- strategies -------------------------------------------------------------------------------
# Text without lone surrogates (those are tested separately below).
text = st.text(st.characters(blacklist_categories=("Cs",)), max_size=30)
tricky_text = st.one_of(
    text,
    st.sampled_from(["", ",", '"', '""', "\n", "\r\n", "a,b\n\"c\"", "=cmd|' /C calc'!A0", "+1+1", "-2+3",
                     "@SUM(A1)", "=HYPERLINK(\"http://x\")", "\x00", "‮", "身份證", "ü", "\t=1"]),
)
scalar = st.one_of(st.none(), st.booleans(), st.integers(), text,
                   st.floats(allow_nan=False, allow_infinity=False), st.sampled_from([1e308, -1e308, 5e-324, 0.0, -0.0]))
json_val = st.recursive(scalar, lambda kids: st.one_of(st.lists(kids, max_size=4),
                                                         st.dictionaries(tricky_text, kids, max_size=4)), max_leaves=12)
reason = st.fixed_dictionaries({"rule": st.sampled_from(sorted(regmap.RULE_BASIS)) | text,
                                "layer": text, "text": tricky_text})
audit_entry = st.fixed_dictionaries({
    "session_id": st.one_of(st.none(), text),
    "agent": tricky_text,
    "tool": tricky_text,
    "verdict": st.sampled_from(list(store.GATEWAY_VERDICTS) + ["APPROVED", "REJECTED", "EXECUTED"]) | text,
    "reasons": st.lists(reason, max_size=3),
    "args": st.dictionaries(tricky_text, json_val, max_size=5),
    "layer_ms": st.none() | st.dictionaries(text, st.floats(allow_nan=False, allow_infinity=False, width=32), max_size=3),
    "model": tricky_text,
    "actor": st.sampled_from(["gateway", "gateway-shadow", "gateway-exec", "officer:x"]) | text,
})


def fill(entries):
    return [store.append_audit(**e) for e in entries]


# --- hash chain -----------------------------------------------------------------------------
@DB_SETTINGS
@given(st.lists(audit_entry, max_size=8))
def test_chain_verifies_after_any_appends(entries):
    with fresh_db():
        ids = fill(entries)
        assert ids == list(range(1, len(entries) + 1))
        v = store.verify()
        assert v["ok"], v
        assert v["rows"] == len(entries)
        a = store.read_anchor()
        rows = raw_rows()
        if rows:
            assert a == {"id": rows[-1]["id"], "hash": rows[-1]["hash"]} and v["head"] == rows[-1]["hash"]
        # every stored row re-hashes to itself and links to the previous one
        prev = store.GENESIS
        for r in rows:
            assert r["prev_hash"] == prev and store.row_hash(prev, r) == r["hash"]
            prev = r["hash"]
        # the rules column is the comma-join of the reason rules
        for r, e in zip(rows, entries):
            assert r["rules"] == ",".join(x["rule"] for x in e["reasons"])
            assert json.loads(r["args"]) == e["args"]


@settings(max_examples=300, deadline=None)
@given(st.dictionaries(st.sampled_from(store.AUDIT_FIELDS), json_val, min_size=len(store.AUDIT_FIELDS))
       .filter(lambda d: len(d) == len(store.AUDIT_FIELDS)), st.randoms(use_true_random=False),
       st.dictionaries(text, json_val, max_size=3), st.text(max_size=64))
def test_canon_and_row_hash_independent_of_key_order(row, rnd, extra, prev):
    keys = list(row)
    rnd.shuffle(keys)
    shuffled = {k: row[k] for k in keys}
    shuffled.update({k: v for k, v in extra.items() if k not in row})   # extra columns are ignored
    assert store._canon(row) == store._canon(shuffled)
    h = store.row_hash(prev, row)
    assert h == store.row_hash(prev, shuffled) and re.fullmatch(r"[0-9a-f]{64}", h)


@settings(max_examples=200, deadline=None)
@given(st.dictionaries(st.sampled_from(store.AUDIT_FIELDS), json_val, min_size=len(store.AUDIT_FIELDS))
       .filter(lambda d: len(d) == len(store.AUDIT_FIELDS)), st.sampled_from(store.AUDIT_FIELDS), json_val)
def test_row_hash_changes_when_any_field_changes(row, field, new):
    assume(json.dumps(new, sort_keys=True) != json.dumps(row[field], sort_keys=True))
    assume(not (isinstance(new, (int, float)) and isinstance(row[field], (int, float)) and new == row[field]))
    changed = dict(row, **{field: new})
    assert store.row_hash(store.GENESIS, row) != store.row_hash(store.GENESIS, changed)


@settings(max_examples=40, deadline=None)
@given(st.dictionaries(text, st.sampled_from([math.nan, math.inf, -math.inf]), min_size=1, max_size=3))
def test_nonfinite_floats_in_args_still_verify(args):
    """json.dumps writes NaN/Infinity (not strict JSON) but the chain must still verify."""
    with fresh_db():
        store.append_audit(session_id="S", agent="a", tool="t", verdict="ALLOW", reasons=[], args=args,
                           layer_ms={"L1": math.nan})
        assert store.verify()["ok"]


# --- tamper detection ------------------------------------------------------------------------
TAMPER_FIELDS = store.AUDIT_FIELDS + ["prev_hash", "hash"]

tamper = st.one_of(
    st.tuples(st.just("edit"), st.integers(0, 10**6), st.sampled_from(TAMPER_FIELDS), tricky_text),
    st.tuples(st.just("edit_null"), st.integers(0, 10**6), st.sampled_from([f for f in TAMPER_FIELDS if f not in ("id", "ts", "prev_hash", "hash")])),
    st.tuples(st.just("delete"), st.integers(0, 10**6)),
    st.tuples(st.just("delete_tail"), st.integers(1, 10**6)),
    st.tuples(st.just("delete_all")),
    st.tuples(st.just("rebuild_after_edit"), st.integers(0, 10**6), st.sampled_from(store.AUDIT_FIELDS[1:]), tricky_text),
    st.tuples(st.just("rebuild_after_delete"), st.integers(0, 10**6)),
    st.tuples(st.just("swap"), st.integers(0, 10**6), st.integers(0, 10**6)),
    st.tuples(st.just("insert_middle"), st.integers(0, 10**6)),
)


def apply_tamper(t, rows) -> bool:
    """Apply tampering t to the raw table. Returns False when it would be a no-op."""
    n = len(rows)
    kind = t[0]
    if kind in ("edit", "edit_null"):
        r = rows[t[1] % n]
        field = t[2]
        new = None if kind == "edit_null" else t[3]
        if field == "id":
            new = max(x["id"] for x in rows) + 7 + (t[1] % 5)
        if r[field] == new:
            return False
        raw(f"UPDATE audit SET {field} = ? WHERE id = ?", (new, r["id"]))
        return True
    if kind == "delete":
        raw("DELETE FROM audit WHERE id = ?", (rows[t[1] % n]["id"],))
        return True
    if kind == "delete_tail":
        k = 1 + (t[1] - 1) % n
        raw("DELETE FROM audit WHERE id > ?", (rows[n - k]["id"] - 1,))
        return True
    if kind == "delete_all":
        raw("DELETE FROM audit")
        return True
    if kind in ("rebuild_after_edit", "rebuild_after_delete", "insert_middle"):
        rs = [dict(r) for r in rows]
        if kind == "rebuild_after_edit":
            i = t[1] % n
            if rs[i][t[2]] == t[3]:
                return False
            rs[i][t[2]] = t[3]
        elif kind == "rebuild_after_delete":
            del rs[t[1] % n]
        else:
            forged = dict(rs[t[1] % n], agent="forged", verdict="ALLOW")
            rs.insert(t[1] % n, forged)
        raw("DELETE FROM audit")
        prev = store.GENESIS
        for i, r in enumerate(rs, start=1):      # renumber and rehash consistently
            r["id"] = i
            r["prev_hash"] = prev
            r["hash"] = store.row_hash(prev, r)
            prev = r["hash"]
            raw(f"INSERT INTO audit ({','.join(TAMPER_FIELDS)}) VALUES ({','.join('?' * len(TAMPER_FIELDS))})",
                [r[k] for k in TAMPER_FIELDS])
        return True
    if kind == "swap":
        i, j = t[1] % n, t[2] % n
        if i == j:
            return False
        a, b = rows[i], rows[j]
        cols = [f for f in TAMPER_FIELDS if f != "id"]
        if all(a[c] == b[c] for c in cols):
            return False
        sets = ",".join(f"{c}=?" for c in cols)
        raw(f"UPDATE audit SET {sets} WHERE id=?", [b[c] for c in cols] + [a["id"]])
        raw(f"UPDATE audit SET {sets} WHERE id=?", [a[c] for c in cols] + [b["id"]])
        return True
    raise AssertionError(kind)


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
@given(st.lists(audit_entry, min_size=1, max_size=6), tamper)
def test_any_tampering_is_detected(entries, t):
    with fresh_db():
        fill(entries)
        assert store.verify()["ok"]
        rows = raw_rows()
        assume(apply_tamper(t, rows))
        note(f"tamper={t!r}")
        v = store.verify()
        assert not v["ok"], (t, v)
        assert v["problem"]


@pytest.mark.xfail(strict=True, reason="BUG: verify() only checks that the anchored row still matches; rows appended "
                                       "after the anchor with a correctly computed hash (a forged tail) pass as ok")
@DB_SETTINGS
@given(st.lists(audit_entry, min_size=1, max_size=4), audit_entry)
def test_forged_row_appended_after_anchor_is_detected(entries, forged):
    with fresh_db():
        fill(entries)
        rows = raw_rows()
        prev = rows[-1]["hash"] if rows else store.GENESIS
        r = {"id": len(rows) + 1, "ts": "2026-12-15T10:00:00.000+08:00", "session_id": forged["session_id"],
             "agent": "wealth-agent", "tool": "transfer", "verdict": "APPROVED",
             "reasons": json.dumps([{"rule": "OFFICER", "layer": "human review", "text": "Hold #1 approved by boss"}]),
             "rules": "OFFICER", "args": "{}", "layer_ms": "{}", "model": "", "actor": "officer:boss", "prev_hash": prev}
        r["hash"] = store.row_hash(prev, r)
        raw(f"INSERT INTO audit ({','.join(TAMPER_FIELDS)}) VALUES ({','.join('?' * len(TAMPER_FIELDS))})",
            [r[k] for k in TAMPER_FIELDS])
        assert not store.verify()["ok"]


def test_forged_tail_minimal_reproducer():
    """Concrete form of the bug above, documented as current behaviour."""
    with fresh_db():
        store.append_audit(session_id="S", agent="a", tool="t", verdict="ALLOW", reasons=[], args={})
        last = raw_rows()[-1]
        r = dict(last, id=2, verdict="APPROVED", actor="officer:boss", prev_hash=last["hash"])
        r["hash"] = store.row_hash(last["hash"], r)
        raw(f"INSERT INTO audit ({','.join(TAMPER_FIELDS)}) VALUES ({','.join('?' * len(TAMPER_FIELDS))})",
            [r[k] for k in TAMPER_FIELDS])
        assert store.read_anchor()["id"] == 1
        assert store.verify()["ok"] is True       # undetected (see xfail above)


@DB_SETTINGS
@given(st.lists(audit_entry, min_size=1, max_size=5), tamper)
def test_verify_cached_notices_tampering_after_cached_ok(entries, t):
    with fresh_db():
        fill(entries)
        assert store.verify_cached()["ok"]
        rows = raw_rows()
        assume(apply_tamper(t, rows))
        assert not store.verify_cached()["ok"]
        assert store.verify_cached() == store.verify()


@DB_SETTINGS
@given(st.lists(audit_entry, min_size=1, max_size=5), st.data())
def test_anchor_tracks_every_writer(entries, data):
    """append_audit, set_mode, decide_hold and set_agent_status all move the anchor to the newest row."""
    with fresh_db():
        fill(entries)
        op = data.draw(st.sampled_from(["mode", "decide", "agent"]))
        if op == "mode":
            store.set_mode("shadow")
        elif op == "decide":
            hid = store.create_hold(session_id="S", audit_id=1, agent="a", tool="t", args_masked={}, args_real={},
                                    reasons=[], evidence={})
            store.decide_hold(hid, data.draw(st.booleans()), "o", "")
        else:
            store.set_agent_status("cs-agent", "suspended")
        last = raw_rows()[-1]
        assert store.read_anchor() == {"id": last["id"], "hash": last["hash"]}
        assert store.verify()["ok"]


# --- input robustness of append_audit ------------------------------------------------------------
@pytest.mark.xfail(strict=True, reason="BUG: non-str session_id/agent/tool/model is hashed as a JSON number but SQLite "
                                       "TEXT affinity stores it as a string, so the freshly written row fails verify()")
@DB_SETTINGS
@given(st.integers() | st.floats(allow_nan=False, allow_infinity=False))
def test_non_string_session_id_keeps_chain_valid(sid):
    with fresh_db():
        store.append_audit(session_id=sid, agent="a", tool="t", verdict="ALLOW", reasons=[], args={})
        assert store.verify()["ok"]


@settings(max_examples=20, deadline=None)
@given(st.characters(min_codepoint=0xD800, max_codepoint=0xDFFF), text)
def test_lone_surrogate_in_args_is_rejected_cleanly(sur, other):
    """json.loads happily produces lone surrogates (from "\\ud800"); append_audit cannot hash them.
    It must fail without leaving a half-written row or a stale anchor."""
    with fresh_db():
        store.append_audit(session_id="S", agent="a", tool="t", verdict="ALLOW", reasons=[], args={})
        before = store.read_anchor()
        with pytest.raises(UnicodeEncodeError):
            store.append_audit(session_id="S", agent="a", tool="t", verdict="ALLOW", reasons=[],
                               args={"body": other + sur})
        assert store.read_anchor() == before
        assert len(raw_rows()) == 1 and store.verify()["ok"]


# --- export -------------------------------------------------------------------------------------
@DB_SETTINGS
@given(st.lists(audit_entry, max_size=6))
def test_export_json_round_trips(entries):
    with fresh_db():
        fill(entries)
        out = json.loads(store.export("json"))
        assert out["verification"]["ok"]
        assert out["rows"] == raw_rows()


@DB_SETTINGS
@given(st.lists(audit_entry, max_size=6))
def test_export_csv_round_trips(entries):
    with fresh_db():
        fill(entries)
        rows = raw_rows()
        parsed = list(csv.DictReader(io.StringIO(store.export("csv"), newline="")))
        assert len(parsed) == len(rows)
        for p, r in zip(parsed, rows):
            assert list(p) == TAMPER_FIELDS
            for k in TAMPER_FIELDS:
                assert p[k] == ("" if r[k] is None else str(r[k])), k
            # an auditor can re-verify the chain from the CSV alone (None comes back as "")
            if all(r[k] is not None for k in TAMPER_FIELDS):
                assert store.row_hash(p["prev_hash"], dict(p, id=int(p["id"]))) == p["hash"]


FORMULA = re.compile(r"^[=+\-@\t\r]")


@pytest.mark.xfail(strict=True, reason="BUG (CSV/formula injection): agent-controlled values such as tool, agent or "
                                       "args are exported verbatim; a cell starting with = + - @ is run as a formula "
                                       "when an officer opens audit.csv in Excel")
@DB_SETTINGS
@given(st.sampled_from(["=cmd|' /C calc'!A0", "+1+1", "@SUM(1)", "-2+3", "=HYPERLINK(\"http://evil\",\"x\")"]),
       st.sampled_from(["agent", "tool", "model"]))
def test_export_csv_neutralises_formulas(payload, field):
    with fresh_db():
        e = dict(session_id="S", agent="a", tool="t", verdict="ALLOW", reasons=[], args={}, model="")
        e[field] = payload
        store.append_audit(**e)
        for row in csv.DictReader(io.StringIO(store.export("csv"), newline="")):
            for v in row.values():
                assert not FORMULA.match(v or ""), v


# --- holds, mode and registry: stateful --------------------------------------------------------
class StoreMachine(RuleBasedStateMachine):
    holds = Bundle("holds")

    def __init__(self):
        super().__init__()
        self._cm = fresh_db()
        self._cm.__enter__()
        self.model: dict[int, dict] = {}     # hid -> {"status", "session"}
        self.audit_n = 0
        self.mode = "enforce"
        self.agent_status = {n: "active" for n in C.REGISTRY}

    def teardown(self):
        self._cm.__exit__(None, None, None)

    @rule(target=holds, sid=st.sampled_from(["S-1", "S-2"]), args=st.dictionaries(text, json_val, max_size=3),
          real=st.dictionaries(text, json_val, max_size=3))
    def create(self, sid, args, real):
        aid = store.append_audit(session_id=sid, agent="wealth-agent", tool="transfer", verdict="HOLD",
                                 reasons=[{"rule": "R21", "layer": "L1", "text": "x"}], args=args)
        self.audit_n += 1
        hid = store.create_hold(session_id=sid, audit_id=aid, agent="wealth-agent", tool="transfer",
                                args_masked=args, args_real=real, reasons=[], evidence={})
        assert hid not in self.model
        self.model[hid] = {"status": "pending", "session": sid}
        h = store.get_hold(hid)
        assert h["args_masked"] == args and "args_real" not in h
        assert store.hold_real_args(hid) == real
        return hid

    @rule(hid=holds, approve=st.booleans(), officer=tricky_text, note=tricky_text)
    def decide(self, hid, approve, officer, note):
        before = self.model[hid]["status"]
        h = store.decide_hold(hid, approve, officer, note)
        if before == "pending":
            self.model[hid]["status"] = "approved" if approve else "rejected"
            self.audit_n += 1
            assert h["officer"] == officer and h["note"] == note
        assert h["status"] == self.model[hid]["status"]

    @rule(hid=holds, sid=st.sampled_from(["S-1", "S-2"]))
    def claim(self, hid, sid):
        m = self.model[hid]
        ok = store.claim_hold(hid, sid)
        expected = m["status"] == "approved" and m["session"] == sid
        assert ok == expected
        if ok:
            m["status"] = "executed"

    @rule(mode=st.sampled_from(store.MODES))
    def set_mode(self, mode):
        changed = store.set_mode(mode, "o")
        assert changed == (mode != self.mode)
        if changed:
            self.audit_n += 1
            self.mode = mode

    @rule(bad=text.filter(lambda m: m not in store.MODES))
    def set_bad_mode(self, bad):
        with pytest.raises(ValueError):
            store.set_mode(bad)

    @rule(name=st.sampled_from(sorted(C.REGISTRY)), status=st.sampled_from(["active", "suspended"]))
    def agent_status(self, name, status):
        store.set_agent_status(name, status, "o")
        self.audit_n += 1
        self.agent_status[name] = status

    @rule(hid=st.integers(10_000, 20_000), approve=st.booleans())
    def decide_missing(self, hid, approve):
        assert store.decide_hold(hid, approve, "o", "") is None
        assert store.claim_hold(hid, "S-1") is False

    @invariant()
    def consistent(self):
        assert store.get_mode() == self.mode
        reg = store.registry()
        assert {n: reg[n]["status"] for n in C.REGISTRY} == self.agent_status
        for s in ("pending", "approved", "rejected", "executed"):
            want = sum(1 for m in self.model.values() if m["status"] == s)
            assert store.count_holds(s) == want == len(store.list_holds(s, limit=None))
        assert len(store.list_holds(limit=None)) == len(self.model)
        assert len(store.list_holds(limit=None, exclude_status="pending")) == store.count_holds("approved") + \
            store.count_holds("rejected") + store.count_holds("executed")
        v = store.verify()
        assert v["ok"] and v["rows"] == self.audit_n, v


StoreMachine.TestCase.settings = settings(max_examples=25, stateful_step_count=30, deadline=None,
                                          suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
TestStoreMachine = StoreMachine.TestCase


def test_mode_ignores_unknown_stored_value():
    with fresh_db():
        assert store.get_mode() == "enforce"              # creates the schema
        raw("INSERT INTO settings (key, value) VALUES ('mode', 'bogus')")
        assert store.get_mode() == "enforce"
        assert store.set_mode("enforce") is False
        assert store.set_mode("shadow") is True and store.get_mode() == "shadow"
        assert store.verify()["ok"]


# --- sessions -----------------------------------------------------------------------------------
session_strategy = st.builds(
    Session,
    agent=tricky_text,
    id=st.text(st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=20),
    client_id=st.none() | text, client_name=st.none() | tricky_text, client_request=st.none() | tricky_text,
    client_email=st.none() | text,
    known_payees=st.lists(tricky_text, max_size=4),
    payee_change_requested=st.booleans(),
    untrusted=st.lists(st.fixed_dictionaries({"source": text, "tool": text, "text": tricky_text}), max_size=3),
    history=st.lists(st.fixed_dictionaries({"tool": text, "args": st.dictionaries(text, json_val, max_size=3),
                                            "verdict": text, "ts": st.floats(0, 4e9)}), max_size=3),
    vault=st.dictionaries(text, text, max_size=4),
    created=st.floats(0, 4e9),
)


@settings(max_examples=200, deadline=None)
@given(session_strategy, st.dictionaries(text.filter(lambda k: k not in Session.__dataclass_fields__), json_val, max_size=2))
def test_session_dict_round_trip(s, junk):
    d = s.to_dict()
    assert Session.from_dict(d) == s
    assert Session.from_dict(dict(d, **junk)) == s              # unknown keys are ignored
    assert Session.from_dict(json.loads(json.dumps(d, ensure_ascii=False))) == s


@DB_SETTINGS
@given(st.lists(session_strategy, min_size=1, max_size=4))
def test_save_load_session_round_trip(sessions):
    with fresh_db():
        latest = {}
        for s in sessions:
            store.save_session(s)
            latest[s.id] = s
        for sid, s in latest.items():
            assert store.load_session(sid) == s
        assert store.load_session("no-such-session-\u0000") is None
        listed = store.list_sessions(limit=100)
        assert sorted(x.id for x in listed) == sorted(latest)


# --- overview ---------------------------------------------------------------------------------------
@DB_SETTINGS
@given(st.lists(st.tuples(st.sampled_from(list(store.GATEWAY_VERDICTS) + ["APPROVED", "EXECUTED"]),
                          st.sampled_from(["gateway", "gateway-shadow", "gateway-exec", "officer:o"])), max_size=12),
       st.integers(1, 72), st.integers(0, 10))
def test_overview_counts_match_appended_rows(rows, hours, recent):
    with fresh_db():
        for verdict, actor in rows:
            store.append_audit(session_id="S", agent="a", tool="t", verdict=verdict,
                               reasons=[{"rule": "R01", "layer": "x", "text": "why"}], args={}, actor=actor)
        now = datetime.now().astimezone()
        assume(now.hour < 23 or now.minute < 59)        # no midnight rollover during the example
        o = store.overview(now=now + timedelta(seconds=1), hours=hours, recent=recent)
        counted = [(v, a) for v, a in rows if a in store.DECISION_ACTORS and v in store.GATEWAY_VERDICTS]
        for v in store.GATEWAY_VERDICTS:
            assert o["today"][v] == sum(1 for x, _ in counted if x == v)
        assert o["today"]["total"] == len(counted)
        assert sum(b[v] for b in o["hours"] for v in store.GATEWAY_VERDICTS) == len(counted)
        assert len(o["hours"]) == hours
        assert o["shadow_today"] == sum(1 for _, a in counted if a == "gateway-shadow")
        assert o["shadow_blocked_today"] == sum(1 for v, a in counted if a == "gateway-shadow" and v == C.BLOCK)
        assert len(o["recent"]) == min(recent, len(rows))
        assert [e["id"] for e in o["recent"]] == list(range(len(rows), len(rows) - len(o["recent"]), -1))
        counts = store.verdict_counts()
        assert sum(counts.values()) == len(rows)
        assert o["agents_total"] == len(C.REGISTRY) == o["agents_live"]
        assert o["awaiting"] == 0 and o["mode"] == "enforce"


@DB_SETTINGS
@given(st.datetimes(min_value=datetime(1900, 1, 2), max_value=datetime(9999, 12, 30),
                    timezones=st.sampled_from([timezone.utc, timezone(timedelta(hours=8)), timezone(timedelta(hours=-11, minutes=-30))])),
       st.integers(1, 500), st.integers(0, 20), st.integers(0, 5))
def test_overview_never_raises(now, hours, recent, n):
    with fresh_db():
        for _ in range(n):
            store.append_audit(session_id="S", agent="a", tool="t", verdict="ALLOW", reasons=[], args={})
        o = store.overview(now=now, hours=hours, recent=recent)
        assert len(o["hours"]) == hours
        assert o["today"]["total"] <= n


# --- regmap -------------------------------------------------------------------------------------------
@settings(max_examples=300, deadline=None)
@given(st.text() | st.sampled_from(sorted(regmap.RULE_BASIS)))
def test_regmap_never_raises(rule):
    b = regmap.basis(rule)
    lab = regmap.label(rule)
    assert isinstance(b, list) and isinstance(lab, str)
    assert (rule in regmap.RULE_BASIS) == bool(b)
    assert lab == " · ".join(f"{x['short']} {x['ref']}" for x in b)


def test_regmap_clauses_and_sources_complete():
    for rule, cids in regmap.RULE_BASIS.items():
        assert cids, rule
        for cid in cids:
            assert cid in regmap.CLAUSES, (rule, cid)
    for src, _, _ in regmap.CLAUSES.values():
        assert src in regmap.SOURCES
    t = regmap.table()
    assert set(t) == set(regmap.RULE_BASIS) | {"_note"}


def test_every_rule_used_in_code_has_a_mapping():
    root = Path(__file__).resolve().parent.parent / "sentinelhk"
    used = set()
    for py in root.rglob("*.py"):
        src = py.read_text(encoding="utf-8")
        used |= set(re.findall(r"\.add\(\s*C\.\w+\s*,\s*\"([A-Z]+\d*)\"", src))
        used |= set(re.findall(r"\"rule\"\s*:\s*\"([A-Z]+\d*)\"", src))
    assert {"R01", "R40", "OFFICER", "KILL", "MODE", "EXEC", "SHADOW"} <= used
    unmapped = sorted(used - set(regmap.RULE_BASIS))
    assert not unmapped, f"rule IDs without a regulatory mapping: {unmapped}"
