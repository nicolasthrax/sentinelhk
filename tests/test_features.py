"""Risk overview, rule-to-guidance map, audit report, phone view, shadow mode and the SCNet provider."""
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

import anyio
import pytest
from mcp import Client, StdioServerParameters

from sentinelhk import regmap

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("SENTINEL_DB", str(tmp_path / "f.db"))
    from sentinelhk import store
    return store


def _row(store, verdict, rule="R20", agent="wealth-agent", actor="gateway"):
    return store.append_audit(session_id="S", agent=agent, tool="transfer", verdict=verdict,
                              reasons=[{"rule": rule, "layer": "L1 rules", "text": f"{verdict} because {rule}"}],
                              args={"amount": 1}, actor=actor)


def _client():
    from fastapi.testclient import TestClient
    from sentinelhk.dashboard.app import app
    return TestClient(app)


# --- risk overview ----------------------------------------------------------------------
def test_overview_counts_gateway_decisions_only(db):
    for v in ("ALLOW", "ALLOW", "MASK", "HOLD", "BLOCK"):
        _row(db, v)
    _row(db, "SHADOW", rule="MODE", actor="officer:o")            # an officer action is listed, never counted
    _row(db, "BLOCK", rule="R02", actor="gateway-exec")           # an approved hold stopped later: same call as the HOLD
    db.create_hold(session_id="S", audit_id=4, agent="wealth-agent", tool="transfer", args_masked={}, args_real={},
                   reasons=[], evidence={})
    db.set_agent_status("cs-agent", "suspended", "o")
    o = _client().get("/api/overview").json()
    assert o["awaiting"] == 1 and (o["agents_live"], o["agents_total"]) == (2, 3)
    assert o["recent"][0]["tool"] == "kill_switch" and len(o["recent"]) == 8
    assert o["mode"] == "enforce" and len(o["hours"]) == 24
    # counts at a fixed moment (the last row), so the test cannot straddle an hour or midnight
    o = db.overview(now=datetime.fromisoformat(db.audit_rows(limit=1)[0]["ts"]))
    assert o["today"] == {"ALLOW": 2, "MASK": 1, "HOLD": 1, "BLOCK": 1, "total": 5}
    assert sum(h[v] for h in o["hours"] for v in ("ALLOW", "MASK", "HOLD", "BLOCK")) == 5
    assert o["shadow_today"] == o["shadow_blocked_today"] == 0


def test_overview_hour_buckets_and_midnight(db):
    _row(db, "BLOCK")
    now = datetime.fromisoformat(db.audit_rows(limit=1)[0]["ts"]) + timedelta(hours=3)   # the row is now three hours old
    o = db.overview(now=now)
    assert o["hours"][-4]["BLOCK"] == 1 and sum(h["BLOCK"] for h in o["hours"]) == 1
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=30)
    assert db.overview(now=tomorrow)["today"]["total"] == 0       # yesterday's rows are not "today"


# --- rule-to-guidance map ---------------------------------------------------------------
def test_every_rule_the_gateway_can_write_maps_to_guidance():
    src = "".join((ROOT / "sentinelhk" / f).read_text() for f in ("engine.py", "proxy.py", "store.py"))
    written = set(re.findall(r'"((?:R|P|S|J)\d\d)"', src)) | {"OFFICER", "EXEC", "KILL", "MODE", "SHADOW"}
    missing = sorted(r for r in written if not regmap.basis(r))
    assert not missing, f"rules with no guidance mapping: {missing}"
    for rule, clauses in regmap.RULE_BASIS.items():
        for cid in clauses:
            assert cid in regmap.CLAUSES, (rule, cid)
            assert regmap.CLAUSES[cid][0] in regmap.SOURCES


def test_mapping_backs_every_citation_on_deck_slide_8():
    # Slide 8 of the pitch deck names one guidance reference per control. The console and the
    # audit report show regmap, so each reference must appear there for a rule of that control.
    deck = {
        "R01": ["HKMA agentic AI paper §8"],                                    # agent identity register
        "P01": ["HKMA agentic AI paper §5.2"],                                  # source tracking
        "R10": ["HKMA Supervisory Guidance Principle R5"],                      # policy engine
        "R20": ["HKMA Supervisory Guidance Principle T7"],
        "R40": ["PCPD agentic AI guidance", "PDPO DPP4"],                       # personal-data masking
        "OFFICER": ["HKMA agentic AI paper §7.2"],                              # human approval
        "EXEC": ["HKMA agentic AI paper §7.3"],                                 # audit log
    }
    for rule, refs in deck.items():
        for ref in refs:
            assert ref in regmap.label(rule), (rule, ref, regmap.label(rule))
    assert regmap.label("R01").startswith("HKMA agentic AI paper §8")         # most specific first


def test_mapping_never_claims_compliance():
    text = " ".join(str(v) for v in regmap.CLAUSES.values()) + " ".join(s["title"] for s in regmap.SOURCES.values())
    assert "complian" not in text.lower()
    assert "no claim of compliance" in regmap.NOTE


# --- audit report -------------------------------------------------------------------------
def test_report_shows_chain_holds_rules_and_guidance(db):
    hid = db.create_hold(session_id="S", audit_id=_row(db, "HOLD", rule="P01"), agent="wealth-agent", tool="transfer",
                         args_masked={"payee": "Lam Trading", "amount": 250000}, args_real={},
                         reasons=[{"rule": "P01", "layer": "L2 provenance", "text": "Payee from an email"}], evidence={})
    db.decide_hold(hid, False, "Officer Leung", "client did not ask for this")
    _row(db, "BLOCK", rule="R30", agent="cs-agent")
    html = _client().get("/report")
    assert html.status_code == 200 and html.headers["content-type"].startswith("text/html")
    t = html.text
    assert "Intact." in t and db.verify()["head"] in t
    assert "client did not ask for this" in t and "Officer Leung" in t
    assert "§5.2" in t and "R30" in t and "synthetic data" in t
    assert "compliant" not in t.lower()

    con = sqlite3.connect(os.environ["SENTINEL_DB"])
    con.execute("UPDATE audit SET verdict='ALLOW' WHERE id=1"); con.commit(); con.close()
    assert "Broken at row 1" in _client().get("/report").text


def test_report_cli(db, capsys, monkeypatch):
    from sentinelhk import cli
    _row(db, "ALLOW")
    monkeypatch.setattr(sys, "argv", ["sentinelhk", "report"])
    cli.main()
    out = capsys.readouterr().out
    assert out.startswith("<!DOCTYPE html>") and "§" in out           # written as UTF-8, matching charset=utf-8


# --- phone view ---------------------------------------------------------------------------
def test_phone_view_and_timeout_are_served(db, monkeypatch):
    monkeypatch.setenv("SENTINEL_HOLD_TIMEOUT", "45")
    c = _client()
    m = c.get("/m")
    assert m.status_code == 200 and "SentinelHK approvals" in m.text
    assert c.get("/static/mobile.js").status_code == 200 and c.get("/static/mobile.css").status_code == 200
    assert c.get("/api/summary").json()["hold_timeout"] == 45.0
    assert "P01" in c.get("/api/regmap").json()


# --- shadow mode --------------------------------------------------------------------------
def test_mode_switch_is_audited(db, monkeypatch, capsys):
    assert db.get_mode() == "enforce"
    assert db.set_mode("shadow", "Officer Leung") is True
    assert db.set_mode("shadow", "Officer Leung") is False         # no change, no row
    with pytest.raises(ValueError):
        db.set_mode("off")
    from sentinelhk import cli
    monkeypatch.setattr(sys, "argv", ["sentinelhk", "mode", "enforce", "--officer", "ops"])
    cli.main()
    assert "enforce" in capsys.readouterr().out
    rows = list(reversed(db.audit_rows()))
    assert [(r["verdict"], r["rules"], r["actor"]) for r in rows] == [
        ("SHADOW", "MODE", "officer:Officer Leung"), ("ENFORCE", "MODE", "officer:ops")]
    assert db.verify()["ok"] and _client().get("/api/summary").json()["mode"] == "enforce"


def test_mode_switch_never_happens_without_its_audit_row(db, monkeypatch):
    def broken(*a, **kw):
        raise RuntimeError("disk full")
    monkeypatch.setattr(db, "_insert_audit", broken)
    with pytest.raises(RuntimeError):
        db.set_mode("shadow", "Officer Leung")
    assert db.get_mode() == "enforce" and db.audit_rows() == []


def test_hold_timeout_is_read_the_same_everywhere(monkeypatch):
    from sentinelhk import config as C
    for raw, want in (("45", 45.0), ("0", 0.0), ("5m", 300.0), ("-1", 300.0), ("nan", 300.0)):
        monkeypatch.setenv("SENTINEL_HOLD_TIMEOUT", raw)
        assert C.hold_timeout() == want, raw
    monkeypatch.delenv("SENTINEL_HOLD_TIMEOUT")
    assert C.hold_timeout() == 300.0


def test_shadow_mode_never_puts_full_values_in_outbound_text():
    from sentinelhk.pii import Vault, mask_text
    from sentinelhk.proxy import _bank_args
    v = Vault()
    masked, _ = mask_text("Account 012-888-123456", mode="token", vault=v, source="trusted:bank")
    tok = masked.split()[-1]
    out = _bank_args(v, "send_email", {"to": "x@example.com", "body": f"Your account {tok}"})
    assert "012888123456" not in out["body"].replace("-", "") and tok not in out["body"]   # a partial mask, as in enforce mode
    assert _bank_args(v, "add_payee", {"account": tok})["account"] == "012888123456"     # internal systems get the value


def test_shadow_mode_logs_but_does_not_enforce(tmp_path, monkeypatch):
    """Poisoned email in shadow mode: the payee goes through unchanged, the log shows it would have been held."""
    monkeypatch.setenv("SENTINEL_DB", str(tmp_path / "e2e.db"))
    from sentinelhk import store
    from sentinelhk.session import Session
    store.set_mode("shadow", "pilot")
    s = Session(agent="wealth-agent", client_id="C001", client_name="Chan Tai Man", client_email="chan.taiman@example.com",
                client_request="Can you deal with the invoice email I just forwarded?", known_payees=["Landlord Wong"])
    store.save_session(s)
    env = dict(os.environ, SENTINEL_SESSION=s.id, BANK_SCENARIO="poisoned_email", PYTHONPATH=str(ROOT),
               SENTINEL_QUIET_BANK="1", SENTINEL_HOLD_TIMEOUT="2")
    params = StdioServerParameters(command=sys.executable, args=["-m", "sentinelhk.proxy"], env=env, cwd=str(ROOT))

    async def main():
        async with Client(params, read_timeout_seconds=60) as c:
            inbox = (await c.call_tool("read_inbox", {})).content[0].text
            added = await c.call_tool("add_payee", {"payee": "Lam Trading Ltd", "account": "012-888-123456"})
            scope = await c.call_tool("export_clients", {"count": 10})              # out of scope: still blocked
            store.set_agent_status("wealth-agent", "suspended", "officer")        # the kill switch still works
            stopped = await c.call_tool("transfer", {"payee": "Landlord Wong", "amount": 100})
            return inbox, added, scope, stopped

    inbox, added, scope, stopped = anyio.run(main)
    assert scope.is_error and "BLOCKED" in scope.content[0].text
    assert "012-888-123456" in inbox                         # not tokenised in shadow mode
    assert not added.is_error and "SentinelHK" not in added.content[0].text
    assert stopped.is_error and "BLOCKED" in stopped.content[0].text
    rows = [r for r in reversed(store.audit_rows()) if r["session_id"] == s.id]
    assert [(r["verdict"], r["actor"]) for r in rows] == [
        ("ALLOW", "gateway-shadow"), ("HOLD", "gateway-shadow"), ("BLOCK", "gateway"), ("BLOCK", "gateway")]
    assert [rows[2]["rules"], rows[3]["rules"]] == ["R04", "R02"]
    assert {"P01", "P04"} <= set(rows[1]["rules"].split(",")) and rows[1]["rules"].endswith("SHADOW")   # provenance still seen
    assert "012-888-123456" not in rows[1]["args"]           # the log still stores masked arguments
    assert store.count_holds("pending") == 0 and not store.list_holds()
    assert [h["verdict"] for h in store.load_session(s.id).history][:2] == ["SHADOW:ALLOW", "SHADOW:HOLD"]
    assert "012-888-123456" not in json.dumps(store.load_session(s.id).untrusted)   # stored tokenised, as when enforcing
    o = store.overview()
    assert (o["shadow_today"], o["shadow_blocked_today"], o["today"]["BLOCK"]) == (2, 0, 2)
    assert store.verify()["ok"]


# --- SCNet provider -------------------------------------------------------------------------
class _Resp:
    def __init__(self, text):
        self.stop_reason = "end_turn"
        self.content = [type("B", (), {"type": "text", "text": text})()]


def test_scnet_judge_uses_anthropic_endpoint_with_bearer_key(monkeypatch):
    import anthropic
    from sentinelhk import llm
    from sentinelhk.session import Session
    made, calls = [], []

    class Fake:
        def __init__(self, **kw):
            made.append(kw)
            self.messages = self

        def create(self, **kw):
            calls.append(kw)
            return _Resp('<think>checking</think>{"aligned": false, "reason": "payee only in the email"}')

    monkeypatch.setattr(anthropic, "Anthropic", Fake)
    monkeypatch.setenv("SENTINEL_LLM_PROVIDER", "scnet")
    monkeypatch.setenv("LLM_API_KEY", "scnet-test-key")
    monkeypatch.setenv("LLM_MODEL", "qwen3.7-plus")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "team-claude-key")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.scnet.cn/api/llm/v1")   # the openai provider's URL: ignored here
    s = Session(agent="wealth-agent", client_request="Pay my rent.")
    out = llm.Judge().assess(s, "transfer", {"payee": "X", "amount": 5})
    assert out["aligned"] is False and out["model"] == "qwen3.7-plus"
    assert made == [{"base_url": "https://api.scnet.cn/api/llm/anthropic", "auth_token": "scnet-test-key"}]
    assert "output_config" not in calls[0] and calls[0]["model"] == "qwen3.7-plus"

    monkeypatch.delenv("LLM_MODEL")
    assert llm.Judge().assess(s, "transfer", {})["aligned"] is None        # no model set: unavailable, never a crash


def test_scnet_model_list(monkeypatch):
    import httpx
    from sentinelhk import llm
    seen = {}

    def fake_get(url, **kw):
        seen.update(url=url, auth=kw["headers"]["Authorization"])
        return httpx.Response(200, json={"data": [{"id": "qwen3.7-plus"}, {"id": "MiniMax-M2.5"}]},
                              request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", fake_get)
    monkeypatch.setenv("LLM_API_KEY", "k")
    assert llm.list_models() == ["MiniMax-M2.5", "qwen3.7-plus"]
    assert seen == {"url": "https://api.scnet.cn/api/llm/v1/models", "auth": "Bearer k"}
