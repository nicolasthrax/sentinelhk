"""Lightweight reproducible functional performance benchmark for SentinelHK.

Measures actual local application timings (separate from gateway policy-only decision latency):
  1. Local FastAPI app + TestClient initialization / /healthz readiness
  2. Normal scripted workflow end-to-end duration (MCP proxy + mock bank)
  3. Time to create & expose a pending officer review hold (/api/holds)
  4. Time from officer decision POST (/api/holds/{id}/decide) to mock-bank completion & customer status update
  5. Printable audit report generation time (GET /report)
  6. Gateway policy decision-only latency (Gateway.check directly, judge OFF)

Usage:
  .venv/bin/python scripts/benchmark.py --runs 7 --json docs/benchmark_results.json
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from agent.scenarios import CLIENT, SCENARIOS  # noqa: E402
from sentinelhk import store  # noqa: E402
from sentinelhk.dashboard import app as dash_app  # noqa: E402
from sentinelhk.dashboard import customer as customer_mod  # noqa: E402
from sentinelhk.engine import Gateway  # noqa: E402
from sentinelhk.session import Session  # noqa: E402

HKT = timezone(timedelta(hours=8))


def _pct(values: list[float], p: float) -> float:
    s = sorted(values)
    if not s:
        return 0.0
    k = (len(s) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)


def _summary(values: list[float]) -> dict:
    return {
        "n": len(values),
        "min_ms": round(min(values), 2),
        "median_ms": round(statistics.median(values), 2),
        "p95_ms": round(_pct(values, 95), 2),
        "max_ms": round(max(values), 2),
    }


def _wait_for(pred, timeout: float = 15.0, step: float = 0.02):
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        res = pred()
        if res:
            return res
        time.sleep(step)
    raise TimeoutError("Benchmark wait timed out")


def run_benchmark(runs: int = 7) -> dict:
    os.environ["SENTINEL_OPS_USER"] = "grace.wong"
    os.environ["SENTINEL_OPS_PASSWORD"] = "bench-ops-pass"
    os.environ["SENTINEL_SESSION_SECRET"] = "bench-secret"
    os.environ["SENTINEL_QUIET_BANK"] = "1"
    os.environ["SENTINEL_LLM_PROVIDER"] = "off"
    os.environ["SENTINEL_JUDGE_ENABLED"] = "0"

    startup_ms: list[float] = []
    normal_e2e_ms: list[float] = []
    time_to_hold_ms: list[float] = []
    decision_to_customer_ms: list[float] = []
    report_gen_ms: list[float] = []
    gateway_only_ms: list[float] = []

    # Gateway policy decision-only timing (50 calls, judge off)
    gw = Gateway()
    s_pol = Session(agent="wealth-agent", client_request=SCENARIOS["new_payee"]["request"], **CLIENT)
    for _ in range(50):
        t0 = time.perf_counter()
        gw.check("wealth-agent", "transfer", {"payee": "Harbour Academy", "amount": 250000, "memo": "School deposit"}, s_pol)
        gateway_only_ms.append((time.perf_counter() - t0) * 1000.0)

    for i in range(runs):
        with tempfile.TemporaryDirectory() as td:
            os.environ["SENTINEL_DB"] = str(Path(td) / f"bench_{i}.db")
            customer_mod.RUNS.clear()

            # 1. Local app readiness
            t0 = time.perf_counter()
            with TestClient(dash_app.app) as client:
                r = client.get("/healthz")
                assert r.status_code == 200
                startup_ms.append((time.perf_counter() - t0) * 1000.0)

                # Sign in 1LoD officer
                client.post("/login", data={"username": "grace.wong", "password": "bench-ops-pass"}, follow_redirects=False)
                ops_csrf = client.get("/api/me").json()["csrf_token"]
                cust_csrf = client.get("/customer").cookies.get(customer_mod.CSRF_COOKIE)

                # 2. Normal scripted workflow end-to-end
                t1 = time.perf_counter()
                client.post("/customer/run", data={"scenario": "normal", "mode": "scripted", "csrf_token": cust_csrf})
                norm_run = list(customer_mod.RUNS.keys())[-1]
                _wait_for(lambda: client.get(f"/api/customer/status/{norm_run}").json()["phase"] != "running")
                normal_e2e_ms.append((time.perf_counter() - t1) * 1000.0)

                # 3. Time from customer confirmation to pending hold visible in /api/holds
                client.post("/customer/run", data={"scenario": "new_payee", "mode": "scripted", "csrf_token": cust_csrf})
                np_run = list(customer_mod.RUNS.keys())[-1]
                t2 = time.perf_counter()
                client.post(f"/customer/confirm/{np_run}", data={"action": "confirm", "csrf_token": cust_csrf})
                hold = _wait_for(lambda: (hs[0] if (hs := client.get("/api/holds?status=pending").json()) else None))
                time_to_hold_ms.append((time.perf_counter() - t2) * 1000.0)

                # 4. Time from officer approval POST to mock-bank completion visible in customer status
                t3 = time.perf_counter()
                dec = client.post(
                    f"/api/holds/{hold['id']}/decide",
                    json={"approve": True, "officer": "grace.wong", "note": "Benchmark approval"},
                    headers={"X-CSRF-Token": ops_csrf},
                )
                assert dec.status_code == 200
                final_st = _wait_for(lambda: (
                    st if (st := client.get(f"/api/customer/status/{np_run}").json())["tx_status"] == "completed" else None
                ))
                assert final_st["has_payment_receipt"] is True
                decision_to_customer_ms.append((time.perf_counter() - t3) * 1000.0)

                # 5. Printable audit report generation time
                t4 = time.perf_counter()
                rpt = client.get("/report")
                assert rpt.status_code == 200
                report_gen_ms.append((time.perf_counter() - t4) * 1000.0)

            customer_mod.RUNS.clear()

    return {
        "measured_at_hkt": datetime.now(tz=HKT).strftime("%Y-%m-%d %H:%M:%S HKT"),
        "environment": {
            "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "mode": "Deterministic Replay (SENTINEL_LLM_PROVIDER=off, SENTINEL_JUDGE_ENABLED=0)",
        },
        "sample_size": runs,
        "gateway_policy_sample_size": len(gateway_only_ms),
        "metrics": {
            "app_startup_healthz": _summary(startup_ms),
            "normal_scripted_workflow_e2e": _summary(normal_e2e_ms),
            "confirm_to_officer_hold_visible": _summary(time_to_hold_ms),
            "officer_decision_to_customer_completed": _summary(decision_to_customer_ms),
            "audit_report_generation": _summary(report_gen_ms),
            "gateway_policy_decision_only": _summary(gateway_only_ms),
        },
        "notes": [
            "Human review waiting time and external LLM inference latency are excluded from these local application measurements.",
            "End-to-end scripted workflows spawn real MCP proxy + mock bank stdio subprocesses per session, which accounts for the majority of the ~1–2 s workflow time.",
            "Officer decision -> customer completed includes the proxy's 0.5 s hold-poll interval plus mock-bank execution and SQLite commit.",
        ],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs", type=int, default=7, help="number of full end-to-end iterations")
    ap.add_argument("--json", default="", help="optional path to write JSON output")
    a = ap.parse_args()
    out = run_benchmark(runs=a.runs)
    txt = json.dumps(out, indent=2)
    print(txt)
    if a.json:
        Path(a.json).write_text(txt + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
