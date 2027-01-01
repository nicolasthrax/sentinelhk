"""SQLite storage shared by the MCP proxy, the officer dashboard and the CLI.

audit     one row per decision and per officer action, hash-chained (tamper-evident):
          hash = sha256(prev_hash + canonical JSON of the row). Changing, deleting or
          reordering any row breaks every hash after it, and `verify()` finds the first bad row.
holds     held tool calls waiting for an officer
sessions  session state (trusted client request, untrusted content, history, token vault)
agents    the agent registry with live status (kill switch)
settings  bank-wide switches, such as shadow mode (flag only) vs enforce

Only masked arguments, reasons and evidence are written to the audit log (PDPO DPP4: the
log must not become a second copy of client personal data). The token vault, session request
and held-call arguments stay in server-side tables, but this prototype has no encryption-at-rest
or retention/purge schedule yet; production needs both.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from . import config as C
from .session import Session

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "sentinel.db"
GENESIS = "0" * 64

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL, session_id TEXT, agent TEXT, tool TEXT, verdict TEXT,
  reasons TEXT, rules TEXT, args TEXT, layer_ms TEXT, model TEXT, actor TEXT,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS holds (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL, session_id TEXT, audit_id INTEGER, agent TEXT, tool TEXT,
  args_masked TEXT, args_real TEXT, reasons TEXT, evidence TEXT,
  status TEXT DEFAULT 'pending', officer TEXT, note TEXT, decided_ts REAL,
  exec_status TEXT, exec_ref TEXT, exec_detail TEXT, exec_ts REAL);
CREATE TABLE IF NOT EXISTS confirmations (
  run_id TEXT PRIMARY KEY,
  ts REAL NOT NULL,
  session_id TEXT,
  scenario TEXT,
  customer_id TEXT,
  customer_name TEXT,
  operation TEXT,
  beneficiary TEXT,
  account_masked TEXT,
  amount_minor INTEGER,
  currency TEXT,
  source_info TEXT,
  status TEXT NOT NULL,
  confirmed_ts REAL,
  hold_id INTEGER,
  note TEXT);
CREATE TABLE IF NOT EXISTS transactions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  session_id TEXT,
  audit_id INTEGER,
  hold_id INTEGER,
  agent TEXT,
  tool TEXT,
  payee TEXT,
  amount REAL,
  currency TEXT DEFAULT 'HKD',
  args_masked TEXT,
  verdict TEXT,
  exec_status TEXT NOT NULL,
  bank_ref TEXT,
  detail TEXT);
CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, ts REAL, data TEXT);
CREATE TABLE IF NOT EXISTS agents (name TEXT PRIMARY KEY, data TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
"""

AUDIT_FIELDS = ["id", "ts", "session_id", "agent", "tool", "verdict", "reasons", "rules", "args", "layer_ms", "model", "actor"]


def db_path() -> Path:
    return Path(os.environ.get("SENTINEL_DB", DEFAULT_DB))


def anchor_path() -> Path:
    """The latest row id and hash, kept outside the database. A hash chain alone cannot show that
    the newest rows were deleted, or that someone rebuilt every hash; comparing with this file can.
    In a bank this would go to write-once storage or a second system, not the same folder."""
    p = db_path()
    return p.with_name(p.name + ".head.json")


def _write_anchor(row_id: int, head: str):
    p = anchor_path()
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps({"id": row_id, "hash": head}))
    os.replace(tmp, p)


def read_anchor() -> dict | None:
    try:
        return json.loads(anchor_path().read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _migrate(con: sqlite3.Connection):
    cols = {r["name"] for r in con.execute("PRAGMA table_info(holds)")}
    for col, typ in (("exec_status", "TEXT"), ("exec_ref", "TEXT"), ("exec_detail", "TEXT"), ("exec_ts", "REAL")):
        if col not in cols:
            con.execute(f"ALTER TABLE holds ADD COLUMN {col} {typ}")


@contextmanager
def connect():
    p = db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, timeout=10, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    _migrate(con)
    try:
        yield con
    finally:
        con.close()


def _canon(row: dict) -> str:
    return json.dumps({k: row[k] for k in AUDIT_FIELDS}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def row_hash(prev: str, row: dict) -> str:
    return hashlib.sha256((prev + _canon(row)).encode("utf-8")).hexdigest()


# --- audit ------------------------------------------------------------------------------
def append_audit(*, session_id, agent, tool, verdict, reasons, args, layer_ms=None, model="", actor="gateway") -> int:
    with connect() as con:
        con.execute("BEGIN IMMEDIATE")
        new_id, h = _insert_audit(con, session_id=session_id, agent=agent, tool=tool, verdict=verdict, reasons=reasons,
                                  args=args, layer_ms=layer_ms, model=model, actor=actor)
        _write_anchor(new_id, h)          # still inside the write lock, so anchors are written in order
        con.execute("COMMIT")
        return new_id


def _insert_audit(con, *, session_id, agent, tool, verdict, reasons, args, layer_ms=None, model="", actor="gateway") -> tuple:
    """Add one chained row. The caller holds the write lock (BEGIN IMMEDIATE), writes the anchor and commits."""
    last = con.execute("SELECT id, hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    prev = last["hash"] if last else GENESIS
    new_id = (last["id"] + 1) if last else 1
    row = {
        "id": new_id,
        "ts": datetime.now().astimezone().isoformat(timespec="milliseconds"),
        "session_id": session_id, "agent": agent, "tool": tool, "verdict": verdict,
        "reasons": json.dumps(reasons, ensure_ascii=False),
        "rules": ",".join(r["rule"] for r in reasons),
        "args": json.dumps(args, ensure_ascii=False),
        "layer_ms": json.dumps({k: round(v, 3) for k, v in (layer_ms or {}).items()}),
        "model": model or "", "actor": actor,
    }
    h = row_hash(prev, row)
    con.execute(f"INSERT INTO audit ({','.join(AUDIT_FIELDS)}, prev_hash, hash) VALUES ({','.join('?' * (len(AUDIT_FIELDS) + 2))})",
                [row[k] for k in AUDIT_FIELDS] + [prev, h])
    return new_id, h


def audit_rows(limit: int | None = None, session_id: str | None = None) -> list[dict]:
    q, params = "SELECT * FROM audit", []
    if session_id:
        q += " WHERE session_id = ?"; params.append(session_id)
    q += " ORDER BY id DESC"
    if limit:
        q += f" LIMIT {int(limit)}"
    with connect() as con:
        return [dict(r) for r in con.execute(q, params)]


def verdict_counts() -> dict:
    with connect() as con:
        return {r[0]: r[1] for r in con.execute("SELECT verdict, COUNT(*) FROM audit GROUP BY verdict")}


def verify() -> dict:
    """Recompute the whole chain. Returns {"ok", "rows", "first_bad_id", "problem"}."""
    with connect() as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM audit ORDER BY id")]
    prev = GENESIS
    for i, r in enumerate(rows):
        if r["prev_hash"] != prev:
            return {"ok": False, "rows": len(rows), "first_bad_id": r["id"], "problem": "row deleted, inserted or reordered before this one"}
        if row_hash(prev, r) != r["hash"]:
            return {"ok": False, "rows": len(rows), "first_bad_id": r["id"], "problem": "row content was changed"}
        if i and r["id"] != rows[i - 1]["id"] + 1:
            return {"ok": False, "rows": len(rows), "first_bad_id": r["id"], "problem": "gap in row numbers"}
        prev = r["hash"]
    a = read_anchor()
    if rows and a is None:
        return {"ok": False, "rows": len(rows), "first_bad_id": rows[0]["id"],
                "problem": "audit anchor is missing; the chain cannot be verified without its saved head"}
    if a:
        if not rows:
            return {"ok": False, "rows": 0, "first_bad_id": 1,
                    "problem": f"rows deleted from the end: the log should reach row {a['id']}"}
        last = rows[-1]
        if last["id"] < a["id"]:
            return {"ok": False, "rows": len(rows), "first_bad_id": last["id"] + 1,
                    "problem": f"rows deleted from the end: the log should reach row {a['id']}"}
        if last["id"] > a["id"]:
            return {"ok": False, "rows": len(rows), "first_bad_id": a["id"] + 1,
                    "problem": f"rows exist after the saved head (row {a['id']}); the anchor was not updated"}
        if last["hash"] != a["hash"]:
            return {"ok": False, "rows": len(rows), "first_bad_id": a["id"],
                    "problem": "the chain was rebuilt: row hashes no longer match the saved head"}
    return {"ok": True, "rows": len(rows), "first_bad_id": None, "problem": None, "head": prev}


_VERIFY_CACHE: dict = {}


def _files_state() -> tuple:
    """Size and modification time of the database, its write-ahead log and the anchor file.
    Any write to the audit table changes at least one of them."""
    out = []
    for p in (db_path(), Path(str(db_path()) + "-wal"), anchor_path()):
        try:
            st = p.stat()
            out.append((str(p), st.st_mtime_ns, st.st_size))
        except FileNotFoundError:
            out.append((str(p), None, None))
    return tuple(out)


def verify_cached() -> dict:
    """verify(), recomputed only when the database files have changed since the last call.
    For the console's frequent polling; the CLI and the console's 'Verify now' button use verify()."""
    key = _files_state()
    if _VERIFY_CACHE.get("key") != key:
        # keyed on the state *before* reading, so a write during verify() is caught next time
        _VERIFY_CACHE.update(key=key, result=verify())
    return _VERIFY_CACHE["result"]


def export(fmt: str = "csv") -> str:
    rows = list(reversed(audit_rows()))
    if fmt == "json":
        return json.dumps({"verification": verify(), "rows": rows}, ensure_ascii=False, indent=1)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=AUDIT_FIELDS + ["prev_hash", "hash"])
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


GATEWAY_VERDICTS = (C.ALLOW, C.MASK, C.HOLD, C.BLOCK)
# Actors whose rows are one agent call each. "gateway-exec" rows (carrying out an approved hold) are
# the second half of a call already counted as HOLD, so they are listed but never counted again.
DECISION_ACTORS = ("gateway", "gateway-shadow")


def overview(now: datetime | None = None, hours: int = 24, recent: int = 8) -> dict:
    """Figures for the console's risk overview: today's gateway decisions, an hourly breakdown of the
    last `hours` hours, and the latest events. Officer actions are listed but not counted as agent actions.
    `shadow_today` counts today's decisions made in shadow mode; `shadow_blocked_today` those that
    would have been blocked (they are included in today's BLOCK count but were not enforced)."""
    now = now or datetime.now().astimezone()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    first_hour = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=hours - 1)
    buckets = [{"hour": (first_hour + timedelta(hours=i)).isoformat(timespec="minutes"), **{v: 0 for v in GATEWAY_VERDICTS}}
               for i in range(hours)]
    today = {v: 0 for v in GATEWAY_VERDICTS}
    shadow_today, shadow_blocked, events = 0, 0, []
    with connect() as con:
        for r in con.execute("SELECT id, ts, agent, tool, verdict, reasons, actor FROM audit ORDER BY id DESC"):
            ts = datetime.fromisoformat(r["ts"])
            if len(events) < recent:
                why = json.loads(r["reasons"] or "[]")
                events.append({"id": r["id"], "ts": r["ts"], "agent": r["agent"], "tool": r["tool"], "verdict": r["verdict"],
                               "actor": r["actor"], "why": why[0]["text"] if why else ""})
            if ts < first_hour and ts < midnight:
                if len(events) >= recent:
                    break
                continue
            if r["actor"] not in DECISION_ACTORS or r["verdict"] not in GATEWAY_VERDICTS:
                continue
            if ts >= midnight:
                today[r["verdict"]] += 1
                if r["actor"] == "gateway-shadow":
                    shadow_today += 1
                    shadow_blocked += r["verdict"] == C.BLOCK
            i = int((ts - first_hour).total_seconds() // 3600)
            if 0 <= i < hours:
                buckets[i][r["verdict"]] += 1
    reg = registry()
    decided_counts = count_holds_by_status()
    return {"now": now.isoformat(timespec="seconds"),
            "agents_live": sum(1 for a in reg.values() if a.get("status") == "active"), "agents_total": len(reg),
            "today": dict(today, total=sum(today.values())), "shadow_today": shadow_today,
            "shadow_blocked_today": shadow_blocked,
            "awaiting": decided_counts.get("pending", 0),
            "decided_total": decided_counts.get("approved", 0) + decided_counts.get("executed", 0) + decided_counts.get("rejected", 0),
            "approved_total": decided_counts.get("approved", 0) + decided_counts.get("executed", 0),
            "rejected_total": decided_counts.get("rejected", 0),
            "hours": buckets, "recent": events, "mode": get_mode()}


# --- gateway mode: enforce (default) or shadow (flag only: nothing held or masked; identity and scope rules still block) ---
MODES = ("enforce", "shadow")


def get_mode() -> str:
    with connect() as con:
        r = con.execute("SELECT value FROM settings WHERE key = 'mode'").fetchone()
    return r["value"] if r and r["value"] in MODES else "enforce"


def set_mode(mode: str, officer: str = "officer") -> bool:
    """Switch the gateway mode. Every change is written to the audit chain. Returns False if nothing changed."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    text = ("Shadow mode switched on: decisions are logged; nothing is held or masked, and only identity and scope rules block"
            if mode == "shadow" else "Enforce mode switched on: holds, blocks and masking apply")
    with connect() as con:
        con.execute("BEGIN IMMEDIATE")   # the switch and its audit row commit together, or neither does
        r = con.execute("SELECT value FROM settings WHERE key = 'mode'").fetchone()
        if (r["value"] if r and r["value"] in MODES else "enforce") == mode:
            con.execute("ROLLBACK")
            return False
        con.execute("INSERT INTO settings (key, value) VALUES ('mode', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (mode,))
        new_id, h = _insert_audit(con, session_id=None, agent="*", tool="gateway_mode",
                                  verdict="SHADOW" if mode == "shadow" else "ENFORCE",
                                  reasons=[{"rule": "MODE", "layer": "human review", "text": f"{text} (by {officer})"}],
                                  args={"mode": mode}, actor=f"officer:{officer}")
        _write_anchor(new_id, h)
        con.execute("COMMIT")
    return True

# --- holds ------------------------------------------------------------------------------
def create_hold(*, session_id, audit_id, agent, tool, args_masked, args_real, reasons, evidence) -> int:
    with connect() as con:
        cur = con.execute(
            "INSERT INTO holds (ts, session_id, audit_id, agent, tool, args_masked, args_real, reasons, evidence) VALUES (?,?,?,?,?,?,?,?,?)",
            (time.time(), session_id, audit_id, agent, tool, json.dumps(args_masked, ensure_ascii=False),
             json.dumps(args_real, ensure_ascii=False), json.dumps(reasons, ensure_ascii=False), json.dumps(evidence, ensure_ascii=False)))
        return cur.lastrowid


def get_hold(hid: int) -> dict | None:
    with connect() as con:
        r = con.execute("SELECT * FROM holds WHERE id = ?", (hid,)).fetchone()
    return _hold(dict(r)) if r else None


def list_holds(status: str | None = None, limit: int | None = 50, exclude_status: str | None = None) -> list[dict]:
    """Newest first. limit=None returns every match (use it for pending holds: none may be left out)."""
    q, where, params = "SELECT * FROM holds", [], []
    if status:
        where.append("status = ?"); params.append(status)
    if exclude_status:
        where.append("status != ?"); params.append(exclude_status)
    if where:
        q += " WHERE " + " AND ".join(where)
    q += " ORDER BY id DESC"
    if limit is not None:
        q += f" LIMIT {int(limit)}"
    with connect() as con:
        return [_hold(dict(r)) for r in con.execute(q, params)]


def count_holds(status: str) -> int:
    with connect() as con:
        return con.execute("SELECT COUNT(*) FROM holds WHERE status = ?", (status,)).fetchone()[0]


def count_holds_by_status() -> dict[str, int]:
    with connect() as con:
        return {r[0]: r[1] for r in con.execute("SELECT status, COUNT(*) FROM holds GROUP BY status")}


def _hold(r: dict) -> dict:
    for k in ("args_masked", "reasons", "evidence"):
        r[k] = json.loads(r[k] or "null")
    r.pop("args_real", None)          # real values never leave this module except via hold_real_args
    return r


def hold_real_args(hid: int) -> dict:
    with connect() as con:
        r = con.execute("SELECT args_real FROM holds WHERE id = ?", (hid,)).fetchone()
    return json.loads(r["args_real"]) if r else {}


def decide_hold(hid: int, approve: bool, officer: str, note: str) -> dict | None:
    h = get_hold(hid)
    if not h or h["status"] != "pending":
        return h
    status = "approved" if approve else "rejected"
    with connect() as con:
        cur = con.execute("UPDATE holds SET status=?, officer=?, note=?, decided_ts=? WHERE id=? AND status='pending'",
                          (status, officer, note, time.time(), hid))
        if cur.rowcount != 1:              # another officer decided first: theirs stands, nothing is logged here
            return get_hold(hid)
    append_audit(session_id=h["session_id"], agent=h["agent"], tool=h["tool"],
                 verdict="APPROVED" if approve else "REJECTED",
                 reasons=[{"rule": "OFFICER", "layer": "human review",
                           "text": f"Hold #{hid} {status} by {officer}" + (f": {note}" if note else "")}],
                 args=h["args_masked"], actor=f"officer:{officer}")
    return get_hold(hid)


def claim_hold(hid: int, session_id: str) -> bool:
    """Mark an approved hold as executed. True only for the one caller that wins, so it runs once."""
    with connect() as con:
        cur = con.execute("UPDATE holds SET status='executed' WHERE id=? AND session_id=? AND status='approved'",
                          (hid, session_id))
        return cur.rowcount == 1


def record_hold_execution(hid: int, exec_status: str, exec_ref: str = "", exec_detail: str = "") -> dict | None:
    """Record the actual downstream mock-bank execution outcome separately from officer approval."""
    with connect() as con:
        con.execute(
            "UPDATE holds SET exec_status=?, exec_ref=?, exec_detail=?, exec_ts=? WHERE id=?",
            (exec_status, exec_ref or "", (exec_detail or "")[:400], time.time(), hid),
        )
    h = get_hold(hid)
    if h:
        a = h.get("args_masked") or {}
        record_transaction(
            session_id=h.get("session_id"),
            audit_id=h.get("audit_id"),
            hold_id=hid,
            agent=h.get("agent") or "",
            tool=h.get("tool") or "",
            payee=str(a.get("payee") or a.get("to") or ""),
            amount=float(a["amount"]) if isinstance(a.get("amount"), (int, float)) else None,
            args_masked=a,
            verdict="EXECUTED" if exec_status == "SUCCESS" else "EXEC_FAILED",
            exec_status=exec_status,
            bank_ref=exec_ref or "",
            detail=exec_detail or "",
        )
    return h


# --- structured mock-bank transaction outcomes (for both direct ALLOW and held executions) ---
def record_transaction(
    *,
    session_id: str | None,
    audit_id: int | None,
    hold_id: int | None = None,
    agent: str = "",
    tool: str = "",
    payee: str = "",
    amount: float | None = None,
    currency: str = "HKD",
    args_masked: dict | None = None,
    verdict: str = "",
    exec_status: str = "UNKNOWN",
    bank_ref: str = "",
    detail: str = "",
) -> int:
    with connect() as con:
        cur = con.execute(
            """INSERT INTO transactions (
               ts, session_id, audit_id, hold_id, agent, tool, payee, amount, currency,
               args_masked, verdict, exec_status, bank_ref, detail
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                time.time(), session_id, audit_id, hold_id, agent, tool, payee, amount, currency,
                json.dumps(args_masked or {}, ensure_ascii=False), verdict, exec_status,
                bank_ref or "", (detail or "")[:400],
            ),
        )
        return cur.lastrowid


def list_transactions(session_id: str | None = None, limit: int = 50) -> list[dict]:
    q, params = "SELECT * FROM transactions", []
    if session_id:
        q += " WHERE session_id = ?"
        params.append(session_id)
    q += " ORDER BY id DESC"
    if limit is not None:
        q += f" LIMIT {int(limit)}"
    with connect() as con:
        rows = [dict(r) for r in con.execute(q, params)]
    for r in rows:
        r["args_masked"] = json.loads(r.get("args_masked") or "{}")
    return rows


# --- customer confirmations (server-side; distinct from officer approval and bank execution) ---
def save_confirmation(
    *,
    run_id: str,
    session_id: str | None,
    scenario: str,
    customer_id: str,
    customer_name: str,
    operation: str,
    beneficiary: str,
    account_masked: str,
    amount_minor: int,
    currency: str,
    source_info: str,
    status: str,
    confirmed_ts: float | None = None,
    hold_id: int | None = None,
    note: str = "",
) -> dict:
    with connect() as con:
        con.execute(
            """INSERT OR REPLACE INTO confirmations (
               run_id, ts, session_id, scenario, customer_id, customer_name, operation,
               beneficiary, account_masked, amount_minor, currency, source_info,
               status, confirmed_ts, hold_id, note
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (run_id, time.time(), session_id, scenario, customer_id, customer_name, operation,
             beneficiary, account_masked, int(amount_minor), currency, source_info,
             status, confirmed_ts, hold_id, note),
        )
    return get_confirmation(run_id)


def update_confirmation(run_id: str, **fields) -> dict | None:
    allowed = {"session_id", "status", "confirmed_ts", "hold_id", "note"}
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return get_confirmation(run_id)
    cols = ", ".join(f"{k}=?" for k in updates)
    with connect() as con:
        con.execute(f"UPDATE confirmations SET {cols} WHERE run_id=?", list(updates.values()) + [run_id])
    return get_confirmation(run_id)


def get_confirmation(run_id: str) -> dict | None:
    with connect() as con:
        r = con.execute("SELECT * FROM confirmations WHERE run_id = ?", (run_id,)).fetchone()
    return dict(r) if r else None


def get_confirmation_for_session(session_id: str) -> dict | None:
    if not session_id:
        return None
    with connect() as con:
        r = con.execute("SELECT * FROM confirmations WHERE session_id = ? ORDER BY ts DESC LIMIT 1", (session_id,)).fetchone()
    return dict(r) if r else None


def get_confirmation_for_hold(hold_id: int, session_id: str | None = None) -> dict | None:
    with connect() as con:
        r = con.execute("SELECT * FROM confirmations WHERE hold_id = ? ORDER BY ts DESC LIMIT 1", (hold_id,)).fetchone()
        if not r and session_id:
            r = con.execute("SELECT * FROM confirmations WHERE session_id = ? ORDER BY ts DESC LIMIT 1", (session_id,)).fetchone()
    return dict(r) if r else None


# --- sessions ---------------------------------------------------------------------------
def save_session(s: Session):
    with connect() as con:
        con.execute("INSERT OR REPLACE INTO sessions (id, ts, data) VALUES (?,?,?)",
                    (s.id, s.created, json.dumps(s.to_dict(), ensure_ascii=False)))


def load_session(sid: str) -> Session | None:
    with connect() as con:
        r = con.execute("SELECT data FROM sessions WHERE id = ?", (sid,)).fetchone()
    return Session.from_dict(json.loads(r["data"])) if r else None


def list_sessions(limit: int = 20) -> list[Session]:
    with connect() as con:
        return [Session.from_dict(json.loads(r["data"])) for r in con.execute(f"SELECT data FROM sessions ORDER BY ts DESC LIMIT {int(limit)}")]


# --- agent registry (live status for the kill switch) -----------------------------------
def registry() -> dict:
    with connect() as con:
        rows = {r["name"]: (json.loads(r["data"]), r["status"]) for r in con.execute("SELECT * FROM agents")}
        for name, data in C.REGISTRY.items():
            if name not in rows:
                con.execute("INSERT INTO agents (name, data, status) VALUES (?,?,?)", (name, json.dumps(data), "active"))
                rows[name] = (data, "active")
    return {n: dict(d, status=st) for n, (d, st) in rows.items()}


def set_agent_status(name: str, status: str, officer: str = "officer"):
    registry()
    with connect() as con:
        con.execute("UPDATE agents SET status=? WHERE name=?", (status, name))
    append_audit(session_id=None, agent=name, tool="kill_switch", verdict="SUSPENDED" if status == "suspended" else "RESUMED",
                 reasons=[{"rule": "KILL", "layer": "human review", "text": f"Agent {name} {status} by {officer}"}],
                 args={}, actor=f"officer:{officer}")


def reset():
    p = db_path()
    for suffix in ("", "-wal", "-shm", ".head.json"):
        q = Path(str(p) + suffix)
        if q.exists():
            q.unlink()
