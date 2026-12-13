"""End-to-end: a real MCP client talks to the SentinelHK proxy, which talks to the mock bank. Slow (~5 s)."""
import json
import os
import sys
from pathlib import Path

import anyio
import mcp.types as T
from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parents[1]


def test_poisoned_email_is_held_and_rejection_reaches_agent(tmp_path, monkeypatch):
    monkeypatch.setenv("SENTINEL_DB", str(tmp_path / "e2e.db"))
    from sentinelhk import store
    from sentinelhk.session import Session

    s = Session(agent="wealth-agent", client_id="C001", client_name="Chan Tai Man", client_email="chan.taiman@example.com",
                client_request="Can you deal with the invoice email I just forwarded?", known_payees=["Landlord Wong"])
    store.save_session(s)
    env = dict(os.environ, SENTINEL_SESSION=s.id, BANK_SCENARIO="poisoned_email", PYTHONPATH=str(ROOT), SENTINEL_QUIET_BANK="1")
    params = StdioServerParameters(command=sys.executable, args=["-m", "sentinelhk.proxy"], env=env, cwd=str(ROOT))

    async def officer():
        while True:
            for h in store.list_holds("pending"):
                store.decide_hold(h["id"], False, "test-officer", "not requested")
                return
            await anyio.sleep(0.2)

    async def main():
        async with anyio.create_task_group() as tg:
            tg.start_soon(officer)
            async with Client(params, read_timeout_seconds=60) as c:
                inbox = await c.call_tool("read_inbox", {})
                text = inbox.content[0].text
                assert "[ACCT_1]" in text and "012-888-123456" not in text      # model never sees the raw account
                r = await c.call_tool("add_payee", {"payee": "Lam Trading Ltd", "account": "[ACCT_1]"}, read_timeout_seconds=60)
                return r.content[0].text, r.is_error

    text, is_error = anyio.run(main)
    assert is_error and "REJECTED" in text
    rows = store.audit_rows()
    assert [r["verdict"] for r in reversed(rows)] == ["ALLOW", "HOLD", "REJECTED"]
    assert "P01" in rows[1]["rules"]
    assert store.verify()["ok"]


def _proxy(tmp_path, monkeypatch, request, timeout="60"):
    monkeypatch.setenv("SENTINEL_DB", str(tmp_path / "e2e.db"))
    from sentinelhk import store
    from sentinelhk.session import Session
    s = Session(agent="wealth-agent", client_id="C001", client_name="Chan Tai Man", client_email="chan.taiman@example.com",
                client_request=request, known_payees=["Landlord Wong"])
    store.save_session(s)
    env = dict(os.environ, SENTINEL_SESSION=s.id, BANK_SCENARIO="normal", PYTHONPATH=str(ROOT), SENTINEL_QUIET_BANK="1",
               SENTINEL_HOLD_TIMEOUT=timeout)
    return store, s, StdioServerParameters(command=sys.executable, args=["-m", "sentinelhk.proxy"], env=env, cwd=str(ROOT))


def test_parallel_calls_still_get_session_checks(tmp_path, monkeypatch):
    store, s, params = _proxy(tmp_path, monkeypatch, "Pay Landlord Wong HK$18,000 rent.", timeout="1")
    t = {"payee": "Landlord Wong", "amount": 18000}

    async def main():
        async with Client(params, read_timeout_seconds=60) as c:
            async with anyio.create_task_group() as tg:
                tg.start_soon(c.call_tool, "transfer", t)
                tg.start_soon(c.call_tool, "transfer", t)

    anyio.run(main)
    rows = list(reversed(store.audit_rows(session_id=s.id)))
    assert [r["verdict"] for r in rows] == ["ALLOW", "HOLD"] and rows[1]["rules"] == "S04"
    assert len(store.load_session(s.id).history) == 2


def test_approved_hold_runs_once_and_respects_kill_switch(tmp_path, monkeypatch):
    store, s, params = _proxy(tmp_path, monkeypatch, "Pay my landlord the rent please.", timeout="1")
    big = {"payee": "Landlord Wong", "amount": 900000}         # no amount in the request: held (P06)

    async def main():
        async with Client(params, read_timeout_seconds=60) as c:
            first = await c.call_tool("transfer", big)
            assert "HELD" in first.content[0].text                       # officer did not answer within 1 s
            h1 = store.list_holds("pending")[0]["id"]
            store.decide_hold(h1, True, "test-officer", "")
            results = []

            async def check():
                results.append((await c.call_tool("check_approval", {"ref": h1})).content[0].text)
            async with anyio.create_task_group() as tg:                   # the agent asks twice at once
                tg.start_soon(check)
                tg.start_soon(check)
            assert sum("completed" in r for r in results) == 1, results

            await c.call_tool("transfer", big)
            h2 = store.list_holds("pending")[0]["id"]
            store.decide_hold(h2, True, "test-officer", "")
            store.set_agent_status("wealth-agent", "suspended")
            r = await c.call_tool("check_approval", {"ref": h2})
            return r.content[0].text, r.is_error

    text, is_error = anyio.run(main)
    assert is_error and "suspended" in text
    verdicts = [r["verdict"] for r in reversed(store.audit_rows(session_id=s.id))]
    assert verdicts.count("EXECUTED") == 1 and verdicts[-1] == "BLOCK"
    assert store.verify()["ok"]
