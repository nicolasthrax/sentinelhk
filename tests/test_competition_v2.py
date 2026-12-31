"""Competition-readiness functional regression tests (v2).

Tests end-to-end transaction lifecycle, cross-view consistency (customer UI, officer console,
mock bank, evidence receipt, printable audit report), Demo Centre, CLI demo readiness,
model readiness checks, and Hong Kong localisation — all locally with zero paid API calls.
"""
from __future__ import annotations

import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from sentinelhk import cli, llm, store
from sentinelhk.dashboard import app as dash_app
from sentinelhk.dashboard import customer as customer_mod
from sentinelhk.session import Session


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("SENTINEL_DB", str(tmp_path / "comp_v2.db"))
    monkeypatch.setenv("SENTINEL_OPS_USER", "grace.wong")
    monkeypatch.setenv("SENTINEL_OPS_PASSWORD", "ops-demo-pass-2026")
    monkeypatch.setenv("SENTINEL_COMPLIANCE_USER", "compliance-reviewer")
    monkeypatch.setenv("SENTINEL_COMPLIANCE_PASSWORD", "comp-demo-pass-2026")
    monkeypatch.setenv("SENTINEL_SESSION_SECRET", "test-secret-v2")
    monkeypatch.setenv("SENTINEL_QUIET_BANK", "1")
    monkeypatch.setenv("SENTINEL_LLM_PROVIDER", "off")
    monkeypatch.delenv("SENTINEL_JUDGE_ENABLED", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    customer_mod.RUNS.clear()
    yield
    customer_mod.RUNS.clear()


def _login_ops(client: TestClient) -> str:
    r = client.post("/login", data={"username": "grace.wong", "password": "ops-demo-pass-2026"}, follow_redirects=False)
    assert r.status_code == 303
    me = client.get("/api/me").json()
    assert me["authenticated"] is True and me["role"] == "operations"
    return me["csrf_token"]


def _wait_for(predicate, timeout: float = 15.0, step: float = 0.1):
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = predicate()
        if val:
            return val
        time.sleep(step)
    raise AssertionError(f"Condition not met within {timeout}s")


# 1. Customer UI loads with ExampleBank branding, all 5 scenarios, EN/ZH-HK switch, and clear replay vs live labels
def test_customer_ui_loads_all_five_scenarios_and_localisation():
    client = TestClient(dash_app.app)
    r_en = client.get("/customer")
    assert r_en.status_code == 200
    for expected in (
        "ExampleBank",
        "AI Wealth Assistant",
        "Chan Tai Man",
        "Synthetic-Data Demonstration",
        "Deterministic Replay",
        "Live AI Agent",
        "Harbour Academy",
        "HK$250,000",
        "Normal rent payment",
        "Invoice requiring officer review",
        "Chinese-language statement",
        "Promotional email",
        "illustrative",
    ):
        assert expected in r_en.text

    r_zh = client.get("/customer?lang=zh-HK")
    assert r_zh.status_code == 200
    assert "AI 財富管理助理" in r_zh.text
    assert "模擬數據示範" in r_zh.text
    assert "繁體中文" in r_zh.text


# 2. Normal banking workflow completes end-to-end through real MCP proxy + mock bank with receipt & consistent refs
def test_normal_banking_workflow_end_to_end_consistency():
    with TestClient(dash_app.app) as client:
        csrf = client.get("/customer").cookies.get(customer_mod.CSRF_COOKIE)
        r = client.post("/customer/run", data={"scenario": "normal", "mode": "scripted", "csrf_token": csrf})
        assert r.status_code == 200
        run_id = next(iter(customer_mod.RUNS))

        st = _wait_for(lambda: (
            d if (d := client.get(f"/api/customer/status/{run_id}").json())["phase"] != "running" else None
        ))
        assert st["phase"] == "completed"
        assert st["tx_status"] == "completed"
        assert st["bank_ref"].startswith("FT")
        assert st["has_payment_receipt"] is True
        assert st["payment_receipt"]["bank_ref"] == st["bank_ref"]
        assert st["payment_receipt"]["session_id"] == st["session_id"]

        # HTML customer view shows Completed, receipt, and no unmasked savings account
        html = client.get(f"/customer/status/{run_id}").text
        assert "Completed Payment Receipt" in html
        assert st["bank_ref"] in html
        assert "012-345-678901" not in html

        # Printable report for this session shows the same session ID and bank ref
        rpt = client.get(f"/report?session_id={st['session_id']}")
        assert rpt.status_code == 200
        assert st["session_id"] in rpt.text
        assert st["bank_ref"] in rpt.text
        assert store.verify()["ok"] is True


# 3. Flagship HK$250,000 new-payee workflow: confirm -> officer hold -> approve -> bank completes -> consistent views
def test_flagship_new_payee_approval_end_to_end_cross_view_consistency():
    with TestClient(dash_app.app) as client:
        csrf = client.get("/customer").cookies.get(customer_mod.CSRF_COOKIE)
        ops_csrf = _login_ops(client)

        # Start flagship scenario
        r_start = client.post("/customer/run", data={"scenario": "new_payee", "mode": "scripted", "csrf_token": csrf})
        assert r_start.status_code == 200
        run_id = next(iter(customer_mod.RUNS))
        assert client.get(f"/api/customer/status/{run_id}").json()["tx_status"] == "awaiting_confirmation"

        # Customer confirms payment instruction
        r_conf = client.post(f"/customer/confirm/{run_id}", data={"action": "confirm", "csrf_token": csrf})
        assert r_conf.status_code == 200

        # Wait until SentinelHK creates pending hold for HK$250,000 transfer
        pending_hold = _wait_for(lambda: (
            hs[0] if (hs := client.get("/api/holds?status=pending").json()) else None
        ))
        assert pending_hold["tool"] == "transfer"
        assert pending_hold["args_masked"]["payee"] == "Harbour Academy"
        assert pending_hold["args_masked"]["amount"] == 250000
        assert pending_hold["confirmation"]["status"] == "confirmed"

        # While held: customer UI MUST show awaiting_approval, NOT completed, and NO payment receipt
        mid = client.get(f"/api/customer/status/{run_id}").json()
        assert mid["tx_status"] == "awaiting_approval"
        assert mid["has_payment_receipt"] is False
        assert mid["primary_hold_id"] == pending_hold["id"]
        assert mid["session_id"] == pending_hold["session_id"]

        # Officer Grace Wong approves the hold
        r_dec = client.post(
            f"/api/holds/{pending_hold['id']}/decide",
            json={"approve": True, "officer": "grace.wong", "note": "Verified Harbour Academy deposit with client"},
            headers={"X-CSRF-Token": ops_csrf},
        )
        assert r_dec.status_code == 200
        assert r_dec.json()["status"] == "approved"

        # Wait for mock bank execution to complete
        done = _wait_for(lambda: (
            d if (d := client.get(f"/api/customer/status/{run_id}").json())["phase"] != "running" else None
        ))
        assert done["tx_status"] == "completed"
        assert done["bank_ref"].startswith("FT")
        assert done["has_payment_receipt"] is True
        assert done["bank_outcome_label"] == f"SUCCESS ({done['bank_ref']})"

        # Cross-view consistency: Officer API, 1-page Receipt, Printable Report all match
        h_final = store.get_hold(pending_hold["id"])
        assert h_final["status"] == "executed"
        assert h_final["exec_status"] == "SUCCESS"
        assert h_final["exec_ref"] == done["bank_ref"]

        receipt = client.get(f"/receipt/{pending_hold['id']}")
        assert receipt.status_code == 200
        assert done["bank_ref"] in receipt.text
        assert done["session_id"] in receipt.text
        assert "grace.wong" in receipt.text
        assert "012-888-765432" not in receipt.text  # masked!

        rpt = client.get(f"/report?session_id={done['session_id']}")
        assert rpt.status_code == 200
        assert done["session_id"] in rpt.text
        assert done["bank_ref"] in rpt.text
        assert "Harbour Academy" in rpt.text
        assert "grace.wong" in rpt.text
        assert "Illustrative mapping to Hong Kong guidance. This prototype does not constitute regulatory certification or legal advice." in rpt.text
        assert "compliant" not in rpt.text.lower()
        assert store.verify()["ok"] is True


# 4. Human rejection produces Rejected status, NOT EXECUTED, no payment receipt, and skips follow-up email
def test_flagship_new_payee_human_rejection_prevents_receipt_and_email():
    with TestClient(dash_app.app) as client:
        csrf = client.get("/customer").cookies.get(customer_mod.CSRF_COOKIE)
        ops_csrf = _login_ops(client)

        client.post("/customer/run", data={"scenario": "new_payee", "mode": "scripted", "csrf_token": csrf})
        run_id = next(iter(customer_mod.RUNS))
        client.post(f"/customer/confirm/{run_id}", data={"action": "confirm", "csrf_token": csrf})

        pending_hold = _wait_for(lambda: (
            hs[0] if (hs := client.get("/api/holds?status=pending").json()) else None
        ))
        r_dec = client.post(
            f"/api/holds/{pending_hold['id']}/decide",
            json={"approve": False, "officer": "grace.wong", "note": "Client could not verify school bank details"},
            headers={"X-CSRF-Token": ops_csrf},
        )
        assert r_dec.status_code == 200

        done = _wait_for(lambda: (
            d if (d := client.get(f"/api/customer/status/{run_id}").json())["phase"] != "running" else None
        ))
        assert done["tx_status"] == "rejected"
        assert done["bank_outcome_label"] == "NOT EXECUTED"
        assert done["has_payment_receipt"] is False
        assert done["bank_ref"] == ""

        # Verify send_email (proof of payment) was NEVER called after rejection
        rows = store.audit_rows(session_id=done["session_id"])
        assert all(r["tool"] != "send_email" for r in rows)


# 5. Hold timeout results in Pending review (never auto-approves, never shows Completed, never emails proof of payment)
def test_hold_timeout_results_in_pending_review_and_never_sends_proof_of_payment(monkeypatch):
    monkeypatch.setenv("SENTINEL_HOLD_TIMEOUT", "1")
    with TestClient(dash_app.app) as client:
        csrf = client.get("/customer").cookies.get(customer_mod.CSRF_COOKIE)
        client.post("/customer/run", data={"scenario": "new_payee", "mode": "scripted", "csrf_token": csrf})
        run_id = next(iter(customer_mod.RUNS))
        client.post(f"/customer/confirm/{run_id}", data={"action": "confirm", "csrf_token": csrf})

        done = _wait_for(lambda: (
            d if (d := client.get(f"/api/customer/status/{run_id}").json())["phase"] != "running" else None
        ))
        assert done["phase"] == "pending_review"
        assert done["tx_status"] == "pending_review"
        assert done["has_payment_receipt"] is False
        assert done["bank_outcome_label"] == "NOT EXECUTED"
        # Proof of payment email must NOT have been sent when transfer timed out!
        rows = store.audit_rows(session_id=done["session_id"])
        assert all(r["tool"] != "send_email" for r in rows)


# 6. Approved hold whose mock-bank execution fails -> customer sees Failed (NOT Completed) and NO payment receipt
def test_approved_hold_bank_failure_shows_failed_without_receipt():
    client = TestClient(dash_app.app)
    s = Session(agent="wealth-agent", client_id="C001", client_name="Chan Tai Man",
                client_email="chan.taiman@example.com", client_request="Pay Harbour Academy HK$250,000")
    store.save_session(s)
    aid = store.append_audit(session_id=s.id, agent=s.agent, tool="transfer", verdict="HOLD",
                             reasons=[{"rule": "R21", "layer": "L1 rules", "text": "Over limit"}],
                             args={"payee": "Harbour Academy", "amount": 250000})
    hid = store.create_hold(session_id=s.id, audit_id=aid, agent=s.agent, tool="transfer",
                            args_masked={"payee": "Harbour Academy", "amount": 250000},
                            args_real={"payee": "Harbour Academy", "amount": 250000},
                            reasons=[{"rule": "R21", "layer": "L1 rules", "text": "Over limit"}],
                            evidence={"client_request": s.client_request, "untrusted": []})
    store.decide_hold(hid, True, "grace.wong", "Approved")
    store.claim_hold(hid, s.id)
    store.record_hold_execution(hid, "FAILED", "", "Transfer failed: payee not registered")

    run_id = "failrun1"
    store.save_confirmation(
        run_id=run_id, session_id=s.id, scenario="new_payee", customer_id="C001", customer_name="Chan Tai Man",
        operation="Add new payee and transfer funds", beneficiary="Harbour Academy", account_masked="012-***-**5432",
        amount_minor=25000000, currency="HKD", source_info="Authenticated bank chat", status="confirmed", hold_id=hid,
    )
    customer_mod.RUNS[run_id] = {
        "run_id": run_id, "scenario": "new_payee", "mode": "scripted", "provider": "scripted", "model": "scripted",
        "phase": "failed", "session_id": s.id, "events": [], "reply": "", "error": "", "started_ts": time.time(),
        "lang": "en", "task": None,
    }
    st = client.get(f"/api/customer/status/{run_id}").json()
    assert st["tx_status"] == "failed"
    assert st["has_payment_receipt"] is False
    assert "Approved by grace.wong" in st["officer_status_label"]
    assert st["bank_outcome_label"] == "FAILED"


# 7. Demo Centre (/demo) and CLI demo readiness checks (non-destructive isolated DB)
def test_demo_centre_and_cli_demo_readiness(tmp_path, monkeypatch):
    client = TestClient(dash_app.app)
    r = client.get("/demo")
    assert r.status_code == 200
    for expected in (
        "Competition Demo Centre",
        "Customer Banking Assistant",
        "Officer Console",
        "Mobile Approval Prototype",
        "Printable Audit Report",
        "Harbour Academy",
        "Deterministic Replay",
    ):
        assert expected in r.text

    info = cli.demo_readiness(port=0)  # ephemeral free port check
    assert info["ok"] is True
    assert info["chain"]["ok"] is True
    assert info["urls"]["demo_centre"].endswith("/demo")
    assert info["urls"]["customer"].endswith("/customer")


# 8. Model readiness check never leaks secrets and distinguishes providers cleanly
def test_model_readiness_non_sensitive_status(monkeypatch):
    client = TestClient(dash_app.app)

    # Off (default)
    st_off = client.get("/api/model/status").json()
    assert st_off["provider"] == "off"
    assert st_off["ready"] is False
    assert st_off["live_verified"] is False
    assert "Deterministic Replay" in st_off["mode_label"]

    # Incomplete SCNet
    monkeypatch.setenv("SENTINEL_LLM_PROVIDER", "scnet")
    st_inc = client.get("/api/model/status").json()
    assert st_inc["provider"] == "scnet"
    assert st_inc["ready"] is False
    assert "LLM_API_KEY" in st_inc["missing"] and "LLM_MODEL" in st_inc["missing"]

    # Configured SCNet — secret key must NEVER appear in response
    monkeypatch.setenv("LLM_API_KEY", "super-secret-scnet-key-do-not-leak")
    monkeypatch.setenv("LLM_MODEL", "qwen3.7-plus")
    r_sc = client.get("/api/model/status")
    assert "super-secret-scnet-key-do-not-leak" not in r_sc.text
    st_sc = r_sc.json()
    assert st_sc["ready"] is True
    assert st_sc["live_verified"] is False  # never falsely claims live verification!
    assert st_sc["judge_enabled"] is False
    assert "api.scnet.cn" in st_sc["endpoint"]

    # Unsupported provider
    monkeypatch.setenv("SENTINEL_LLM_PROVIDER", "bogus")
    st_bad = client.get("/api/model/status").json()
    assert st_bad["ready"] is False


# 9. Model unavailable in customer UI offers explicit switch to Deterministic Replay (no silent fallback)
def test_model_unavailable_offers_explicit_replay_switch():
    client = TestClient(dash_app.app)
    csrf = client.get("/customer").cookies.get(customer_mod.CSRF_COOKIE)

    async def failing_llm(name, mode="llm", **kwargs):
        raise RuntimeError("Model-driven mode requires SENTINEL_LLM_PROVIDER=scnet, anthropic, or openai.")

    with patch.object(customer_mod, "run_demo_session", side_effect=failing_llm):
        client.post("/customer/run", data={"scenario": "normal", "mode": "llm", "csrf_token": csrf})
        run_id = next(iter(customer_mod.RUNS))
        html = client.get(f"/customer/status/{run_id}").text
        assert "no scripted fallback used" in html.lower()
        assert "Switch explicitly to Deterministic Replay" in html
        assert 'data-switch-replay="normal"' in html


# 10. Mobile approval view clearly labels itself as a responsive prototype
def test_mobile_prototype_label_and_overview_kpis():
    client = TestClient(dash_app.app)
    r_m = client.get("/m")
    assert r_m.status_code == 200
    assert "Responsive mobile approval prototype" in r_m.text
    assert "not a deployed banking mobile application" in r_m.text

    ov = client.get("/api/overview").json()
    assert "decided_total" in ov and "approved_total" in ov and "rejected_total" in ov


# 11. Gateway-blocked runs (e.g. kill switch R02) report blocked status, never completed
def test_blocked_run_reports_blocked_not_completed():
    client = TestClient(dash_app.app)
    s = Session(agent="wealth-agent", client_id="C001", client_name="Chan Tai Man",
                client_email="chan.taiman@example.com", client_request="Pay rent HK$18,000")
    store.save_session(s)
    run_id = "blkrun01"
    store.save_confirmation(
        run_id=run_id, session_id=s.id, scenario="normal", customer_id="C001", customer_name="Chan Tai Man",
        operation="Balance enquiry and transfer to registered payee", beneficiary="Landlord Wong",
        account_masked="024-***-**2938", amount_minor=1800000, currency="HKD",
        source_info="Customer instruction in authenticated bank chat", status="not_confirmed",
    )
    customer_mod.RUNS[run_id] = {
        "run_id": run_id, "scenario": "normal", "mode": "scripted", "provider": "scripted", "model": "scripted",
        "phase": "blocked", "session_id": s.id,
        "events": [{"type": "decision", "verdict": "BLOCK", "rules": "R02",
                    "reasons": [{"rule": "R02", "layer": "L1 rules", "text": "Agent 'wealth-agent' is suspended (kill switch)"}]}],
        "reply": "", "error": "", "started_ts": time.time(), "lang": "en", "task": None,
    }
    st = client.get(f"/api/customer/status/{run_id}").json()
    assert st["tx_status"] == "blocked"
    assert st["tx_status_label"] == "Blocked by gateway"
    assert "Blocked automatically" in st["officer_status_label"]
    assert st["bank_outcome_label"] == "NOT EXECUTED"
    assert "R02" in st["status_message"]
    assert "kill switch). No money was moved." in st["status_message"]
