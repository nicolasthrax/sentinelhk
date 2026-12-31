"""Capture real presentation-quality screenshots from a live local SentinelHK server.

Drives real MCP proxy + mock bank workflows (synthetic data only) and captures PNGs with
headless Google Chrome into docs/screenshots/.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
OUT_DIR = ROOT / "docs" / "screenshots"
PORT = 8719
BASE = f"http://127.0.0.1:{PORT}"


def wait_http(url: str, timeout: float = 15.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            r = httpx.get(url, timeout=2.0)
            if r.status_code == 200:
                return
        except Exception:
            pass
        time.sleep(0.2)
    raise RuntimeError(f"Server did not start at {url}")


def snap(url: str, dest: Path, width: int, height: int):
    cmd = [
        CHROME,
        "--headless=new",
        "--disable-gpu",
        "--hide-scrollbars",
        f"--window-size={width},{height}",
        "--virtual-time-budget=2500",
        f"--screenshot={dest}",
        url,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0 or not dest.exists():
        raise RuntimeError(f"Chrome screenshot failed for {url}: {res.stderr[:400]}")
    print(f"Captured {dest.relative_to(ROOT)} ({dest.stat().st_size:,} bytes)")


def main():
    if not Path(CHROME).exists():
        sys.exit(f"Google Chrome not found at {CHROME}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        db_file = Path(td) / "shots.db"
        env = dict(
            os.environ,
            SENTINEL_DB=str(db_file),
            SENTINEL_OPS_USER="grace.wong",
            SENTINEL_OPS_PASSWORD="shot-ops-password",
            SENTINEL_COMPLIANCE_USER="compliance-reviewer",
            SENTINEL_COMPLIANCE_PASSWORD="shot-comp-password",
            SENTINEL_SESSION_SECRET="shot-signing-secret",
            SENTINEL_LLM_PROVIDER="off",
            SENTINEL_JUDGE_ENABLED="0",
            SENTINEL_QUIET_BANK="1",
            PYTHONPATH=str(ROOT),
        )
        srv = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "sentinelhk.dashboard.app:app", "--host", "127.0.0.1", "--port", str(PORT), "--log-level", "warning"],
            cwd=str(ROOT),
            env=env,
        )
        try:
            wait_http(f"{BASE}/healthz")
            client = httpx.Client(base_url=BASE, timeout=20.0)
            # Get customer CSRF & officer login
            r_c = client.get("/customer")
            cust_csrf = r_c.cookies.get("sentinel_customer_csrf")
            client.post("/login", data={"username": "grace.wong", "password": "shot-ops-password"})
            ops_csrf = client.get("/api/me").json()["csrf_token"]

            # Run Scenario 1 (normal) so Overview has real completed traffic
            r_norm = client.post("/customer/run", data={"scenario": "normal", "mode": "scripted", "csrf_token": cust_csrf})
            norm_run = re.search(r"/customer/status/([a-f0-9]+)", r_norm.text).group(1)
            for _ in range(100):
                if client.get(f"/api/customer/status/{norm_run}").json()["phase"] != "running":
                    break
                time.sleep(0.1)

            # Start Flagship Scenario 5 (HK$250,000 Harbour Academy) -> awaiting customer confirmation
            r_np = client.post("/customer/run", data={"scenario": "new_payee", "mode": "scripted", "csrf_token": cust_csrf})
            np_run = re.search(r"/customer/confirm/([a-f0-9]+)", r_np.text).group(1)
            snap(f"{BASE}/customer?run_id={np_run}", OUT_DIR / "01-customer-assistant.png", 1440, 1080)

            # Customer confirms -> wait until pending hold appears
            client.post(f"/customer/confirm/{np_run}", data={"action": "confirm", "csrf_token": cust_csrf})
            hold_id = None
            for _ in range(100):
                hs = client.get("/api/holds?status=pending").json()
                if hs:
                    hold_id = hs[0]["id"]
                    break
                time.sleep(0.1)
            assert hold_id is not None

            # Capture Officer Overview, Pending Approval, and Mobile Approval Prototype while hold is live!
            snap(f"{BASE}/#overview", OUT_DIR / "02-officer-overview.png", 1440, 900)
            snap(f"{BASE}/", OUT_DIR / "03-pending-approval.png", 1440, 1020)
            snap(f"{BASE}/m", OUT_DIR / "04-mobile-approval.png", 500, 900)

            # Grace Wong approves the HK$250,000 hold -> wait for mock bank completion
            client.post(
                f"/api/holds/{hold_id}/decide",
                json={"approve": True, "officer": "grace.wong", "note": "Verified Harbour Academy school deposit with client"},
                headers={"X-CSRF-Token": ops_csrf},
            )
            for _ in range(100):
                if client.get(f"/api/customer/status/{np_run}").json()["tx_status"] == "completed":
                    break
                time.sleep(0.1)

            # Capture Completed Payment with Masked Receipt & Printable Audit Report
            snap(f"{BASE}/customer?run_id={np_run}", OUT_DIR / "05-completed-payment.png", 1440, 1260)
            snap(f"{BASE}/report", OUT_DIR / "06-audit-report.png", 1440, 1200)

            # Run Scenario 3 (Traditional Chinese workflow) -> hold + zh-HK UI
            r_zh = client.post("/customer/run", data={"scenario": "chinese", "mode": "scripted", "lang": "zh-HK", "csrf_token": cust_csrf})
            zh_run = re.search(r"/customer/status/([a-f0-9]+)", r_zh.text).group(1)
            for _ in range(100):
                if client.get(f"/api/customer/status/{zh_run}").json()["primary_hold_id"]:
                    break
                time.sleep(0.1)
            snap(f"{BASE}/customer?lang=zh-HK&run_id={zh_run}", OUT_DIR / "07-chinese-workflow.png", 1440, 980)
        finally:
            srv.terminate()
            srv.wait(timeout=5)


if __name__ == "__main__":
    main()
