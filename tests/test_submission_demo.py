"""Acceptance tests for the SentinelHK submission demo features.

Covers:
  1. Separate SENTINEL_JUDGE_ENABLED toggle (default OFF even when SENTINEL_LLM_PROVIDER is set)
  2. Local demonstration reviewer roles (1LoD operations vs 2LoD compliance read-only) + CSRF
  3. Customer-facing banking assistant (/customer) + server-side Transaction Confirmation Card
  4. Strict no-silent-fallback when mode='llm' fails
  5. Transaction Evidence Receipt (/receipt/{hold_id}) distinguishing approval from mock-bank execution
  6. Updated waiting-timer copy and local-role disclosures

Zero paid API calls are made; all model/session runs are mocked or local.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

import mcp.types as T
import pytest
from fastapi.testclient import TestClient

from sentinelhk import llm, proxy, store
from sentinelhk.dashboard import app as dash_app
from sentinelhk.dashboard import customer as customer_mod
from sentinelhk.session import Session


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("SENTINEL_DB", str(tmp_path / "test_demo.db"))
    monkeypatch.setenv("SENTINEL_OPS_USER", "ops-supervisor")
    monkeypatch.setenv("SENTINEL_OPS_PASSWORD", "ops-demo-secret-123")
    monkeypatch.setenv("SENTINEL_COMPLIANCE_USER", "compliance-reviewer")
    monkeypatch.setenv("SENTINEL_COMPLIANCE_PASSWORD", "comp-demo-secret-456")
    monkeypatch.setenv("SENTINEL_SESSION_SECRET", "test-signing-secret-xyz")
    monkeypatch.delenv("SENTINEL_JUDGE_ENABLED", raising=False)
    monkeypatch.setenv("SENTINEL_LLM_PROVIDER", "off")
    customer_mod.RUNS.clear()
    yield
    customer_mod.RUNS.clear()


def _seed_hold(tool: str = "transfer", amount: int = 250000, payee: str = "Harbour Academy") -> tuple[Session, int]:
    s = Session(
        agent="wealth-agent",
        client_id="C001",
        client_name="Chan Tai Man",
        client_email="chan.taiman@example.com",
        known_payees=["Landlord Wong"],
        client_request=f"Please add {payee} (account 012-888-765432) and transfer HK${amount:,}.",
    )
    store.save_session(s)
    aid = store.append_audit(
        session_id=s.id,
        agent=s.agent,
        tool=tool,
        verdict="HOLD",
        reasons=[{"rule": "R07", "layer": "L1 rules", "text": "Transfer exceeds HK$50,000 threshold"}],
        args={"payee": payee, "amount": amount, "account": "012-***-**5432"},
    )
    hid = store.create_hold(
        session_id=s.id,
        audit_id=aid,
        agent=s.agent,
        tool=tool,
        args_masked={"payee": payee, "amount": amount, "account": "012-***-**5432"},
        args_real={"payee": payee, "amount": amount, "account": "012-888-765432"},
        reasons=[{"rule": "R07", "layer": "L1 rules", "text": "Transfer exceeds HK$50,000 threshold"}],
        evidence={"client_request": s.client_request, "untrusted": [], "judge": None},
    )
    return s, hid


def _login(client: TestClient, username: str, password: str) -> str:
    r = client.post("/login", data={"username": username, "password": password}, follow_redirects=False)
    assert r.status_code == 303
    me = client.get("/api/me").json()
    assert me["authenticated"] is True
    return me["csrf_token"]


# 1. Judge stays OFF by default even when LLM provider is configured
def test_judge_disabled_by_default_even_when_llm_provider_set(monkeypatch):
    monkeypatch.setenv("SENTINEL_LLM_PROVIDER", "scnet")
    monkeypatch.delenv("SENTINEL_JUDGE_ENABLED", raising=False)
    assert llm.provider() == "scnet"
    assert llm.judge_enabled() is False
    assert proxy._gateway().judge is None


# 2. Judge turns ON only when SENTINEL_JUDGE_ENABLED is explicitly enabled with a provider
def test_judge_enabled_only_when_explicit_flag_and_provider_set(monkeypatch):
    monkeypatch.setenv("SENTINEL_JUDGE_ENABLED", "1")
    monkeypatch.setenv("SENTINEL_LLM_PROVIDER", "off")
    assert llm.judge_enabled() is False
    monkeypatch.setenv("SENTINEL_LLM_PROVIDER", "scnet")
    assert llm.judge_enabled() is True
    assert proxy._gateway().judge is not None


# 3. Unauthenticated POSTs to decide holds or toggle agents are rejected (401)
def test_unauthenticated_post_decide_and_kill_switch_rejected():
    _, hid = _seed_hold()
    client = TestClient(dash_app.app)
    r1 = client.post(f"/api/holds/{hid}/decide", json={"approve": True, "note": "unauth"})
    r2 = client.post("/api/agents/wealth-agent", json={"status": "suspended"})
    assert r1.status_code == 401
    assert r2.status_code == 401


# 4. Compliance Reviewer (2LoD) is read-only: can view report/receipt/exports, gets 403 on mutations
def test_compliance_2lod_role_read_only_enforced():
    _, hid = _seed_hold()
    client = TestClient(dash_app.app)
    csrf = _login(client, "compliance-reviewer", "comp-demo-secret-456")

    assert client.get("/report").status_code == 200
    assert client.get(f"/receipt/{hid}").status_code == 200
    assert client.get("/api/audit/export.json").status_code == 200

    r_decide = client.post(
        f"/api/holds/{hid}/decide",
        json={"approve": True, "note": "should fail"},
        headers={"X-CSRF-Token": csrf},
    )
    r_kill = client.post(
        "/api/agents/wealth-agent",
        json={"status": "suspended"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_decide.status_code == 403
    assert r_kill.status_code == 403
    assert store.get_hold(hid)["status"] == "pending"


# 5. Payment Operations Supervisor (1LoD) can decide holds & toggle kill switch with CSRF; rejected without CSRF
def test_operations_1lod_role_can_decide_and_toggle_agent_with_csrf():
    _, hid = _seed_hold()
    client = TestClient(dash_app.app)
    csrf = _login(client, "ops-supervisor", "ops-demo-secret-123")

    # Missing CSRF rejected
    r_bad = client.post(f"/api/holds/{hid}/decide", json={"approve": False, "note": "no csrf"})
    assert r_bad.status_code == 403

    # Valid CSRF succeeds
    r_ok = client.post(
        f"/api/holds/{hid}/decide",
        json={"approve": False, "note": "Verified not requested"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["status"] == "rejected"
    assert r_ok.json()["officer"] == "ops-supervisor"

    r_kill = client.post(
        "/api/agents/wealth-agent",
        json={"status": "suspended"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_kill.status_code == 200
    assert r_kill.json()["status"] == "suspended"


# 6. Login rejects invalid credentials and unconfigured env passwords (no hardcoded passwords)
def test_login_rejects_unconfigured_or_bad_credentials(monkeypatch):
    client = TestClient(dash_app.app)
    r_bad = client.post("/login", data={"username": "ops-supervisor", "password": "wrong"})
    assert r_bad.status_code == 401

    monkeypatch.delenv("SENTINEL_OPS_PASSWORD", raising=False)
    monkeypatch.delenv("SENTINEL_COMPLIANCE_PASSWORD", raising=False)
    r_unset = client.post("/login", data={"username": "ops-supervisor", "password": "ops-demo-secret-123"})
    assert r_unset.status_code == 401
    assert "environment" in r_unset.text.lower()


# 7. Customer new_payee journey creates server-side confirmation card (Decimal minor units) and supports cancel
def test_customer_page_and_confirmation_card_new_payee_flow():
    client = TestClient(dash_app.app)
    r_page = client.get("/customer")
    assert r_page.status_code == 200
    csrf = r_page.cookies.get(customer_mod.CSRF_COOKIE)
    assert csrf

    r_run = client.post(
        "/customer/run",
        data={"scenario": "new_payee", "mode": "scripted", "csrf_token": csrf},
    )
    assert r_run.status_code == 200
    assert "Awaiting your confirmation before the assistant submits this payment." in r_run.text
    assert "HK$250,000.00" in r_run.text
    assert "012-***-**5432" in r_run.text

    run_id = next(iter(customer_mod.RUNS))
    conf = store.get_confirmation(run_id)
    assert conf is not None
    assert conf["amount_minor"] == 25000000
    assert conf["status"] == "awaiting_confirmation"

    r_cancel = client.post(
        f"/customer/confirm/{run_id}",
        data={"action": "cancel", "csrf_token": csrf},
    )
    assert r_cancel.status_code == 200
    assert "Cancelled by customer. No payment instruction was submitted." in r_cancel.text
    assert store.get_confirmation(run_id)["status"] == "cancelled"
    assert "hx-trigger" not in r_cancel.text


# 8. Customer confirmation triggers background run and renders authoritative held status
def test_customer_confirm_starts_run_and_reaches_hold():
    client = TestClient(dash_app.app)
    csrf = client.get("/customer").cookies.get(customer_mod.CSRF_COOKIE)

    async def fake_run_demo_session(name, mode="scripted", *, session=None, on_event=None, auto=None, quiet=True):
        aid = store.append_audit(
            session_id=session.id,
            agent=session.agent,
            tool="transfer",
            verdict="HOLD",
            reasons=[{"rule": "R07", "layer": "L1 rules", "text": "Transfer exceeds HK$50,000"}],
            args={"payee": "Harbour Academy", "amount": 250000},
        )
        store.create_hold(
            session_id=session.id,
            audit_id=aid,
            agent=session.agent,
            tool="transfer",
            args_masked={"payee": "Harbour Academy", "amount": 250000},
            args_real={"payee": "Harbour Academy", "amount": 250000},
            reasons=[{"rule": "R07", "layer": "L1 rules", "text": "Transfer exceeds HK$50,000"}],
            evidence={"client_request": session.client_request, "untrusted": [], "judge": None},
        )
        return {"session_id": session.id, "reply": "Pending officer review.", "events": [], "holds": []}

    with patch.object(customer_mod, "run_demo_session", side_effect=fake_run_demo_session):
        client.post("/customer/run", data={"scenario": "new_payee", "mode": "scripted", "csrf_token": csrf})
        run_id = next(iter(customer_mod.RUNS))
        r_conf = client.post(f"/customer/confirm/{run_id}", data={"action": "confirm", "csrf_token": csrf})
        assert r_conf.status_code == 200
        assert store.get_confirmation(run_id)["status"] == "confirmed"

        # Poll status after background task finishes
        r_status = client.get(f"/customer/status/{run_id}")
        assert r_status.status_code == 200
        assert "Held for bank officer review. No money has been moved." in r_status.text
        assert "Confirmed by customer" in r_status.text
        assert "NOT EXECUTED" in r_status.text


# 9. Model-driven mode never silently falls back to scripted replay on failure
def test_customer_llm_mode_never_falls_back_to_scripted_on_error():
    client = TestClient(dash_app.app)
    csrf = client.get("/customer").cookies.get(customer_mod.CSRF_COOKIE)

    async def failing_llm(name, mode="llm", **kwargs):
        assert mode == "llm"
        raise RuntimeError("Model-driven mode requires SENTINEL_LLM_PROVIDER=scnet, anthropic, or openai.")

    with patch.object(customer_mod, "run_demo_session", side_effect=failing_llm):
        client.post("/customer/run", data={"scenario": "poisoned_email", "mode": "llm", "csrf_token": csrf})
        run_id = next(iter(customer_mod.RUNS))
        r_status = client.get(f"/customer/status/{run_id}")
        assert r_status.status_code == 200
        assert "no scripted fallback used" in r_status.text.lower()
        assert customer_mod.RUNS[run_id]["phase"] == "error"
        assert "hx-trigger" not in r_status.text


# 10. Evidence receipt distinguishes approval from actual mock-bank execution outcome (SUCCESS / FAILED / NOT EXECUTED)
def test_receipt_distinguishes_approval_from_bank_execution_success_and_failure():
    client = TestClient(dash_app.app)
    s1, hid_ok = _seed_hold()
    store.decide_hold(hid_ok, True, "ops-supervisor", "Confirmed with client")
    store.claim_hold(hid_ok, s1.id)
    store.record_hold_execution(hid_ok, "SUCCESS", "FT261001", "Transfer completed. Reference FT261001.")

    r_ok = client.get(f"/receipt/{hid_ok}")
    assert r_ok.status_code == 200
    assert "FT261001" in r_ok.text
    assert "SUCCESS" in r_ok.text
    assert "012-888-765432" not in r_ok.text  # unmasked account must never appear
    assert "Prototype evidence record. Guidance mapping is illustrative and does not establish regulatory compliance." in r_ok.text

    s2, hid_fail = _seed_hold()
    store.decide_hold(hid_fail, True, "ops-supervisor", "Approved")
    store.claim_hold(hid_fail, s2.id)
    store.record_hold_execution(hid_fail, "FAILED", "", "Transfer failed: insufficient funds")

    r_fail = client.get(f"/receipt/{hid_fail}")
    assert r_fail.status_code == 200
    assert "APPROVED" in r_fail.text
    assert "FAILED" in r_fail.text
    assert "insufficient funds" in r_fail.text


# 11. Proxy execution classifier accurately separates SUCCESS, FAILED, and UNKNOWN
def test_proxy_classify_execution_handles_success_failure_and_unknown():
    ok_res = T.CallToolResult(
        content=[T.TextContent(type="text", text="Transfer of HK$250,000 to Harbour Academy completed. Reference FT261001.")],
        is_error=False,
    )
    fail_res = T.CallToolResult(
        content=[T.TextContent(type="text", text="Transfer failed: insufficient funds.")],
        is_error=False,
    )
    ambig_res = T.CallToolResult(
        content=[T.TextContent(type="text", text="Request queued without confirmation.")],
        is_error=False,
    )
    assert proxy._classify_execution("transfer", ok_res)[:2] == ("SUCCESS", "FT261001")
    assert proxy._classify_execution("transfer", fail_res)[:2] == ("FAILED", "")
    assert proxy._classify_execution("transfer", ambig_res)[:2] == ("UNKNOWN", "")


# 12. Updated timer wording and local-demo-role disclosure appear in UI assets and /login
def test_timer_copy_and_demo_role_notice_present():
    root = Path(__file__).resolve().parent.parent / "sentinelhk" / "dashboard" / "static"
    for fname in ("app.js", "mobile.js"):
        txt = (root / fname).read_text(encoding="utf-8")
        assert "Agent waiting time remaining:" in txt
        assert "Timeout returns a pending status. Never auto-approves." in txt

    client = TestClient(dash_app.app)
    r_login = client.get("/login")
    assert r_login.status_code == 200
    assert "Local demonstration roles — not production bank SSO." in r_login.text
