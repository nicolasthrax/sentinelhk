"""SentinelHK command line.

  python -m sentinelhk.cli demo [--port 8700] [--fresh]  start the competition demo centre & console
  python -m sentinelhk.cli dashboard [--port 8700]       officer console (uses SENTINEL_DB / data/sentinel.db)
  python -m sentinelhk.cli verify                        check the audit hash chain
  python -m sentinelhk.cli export --format csv|json      write the audit log to stdout
  python -m sentinelhk.cli tamper-demo                   change one audit row and verify again
  python -m sentinelhk.cli report > report.html          printable audit report (chain check, holds, rules and guidance)
  python -m sentinelhk.cli mode [shadow|enforce]         show or switch the gateway mode (every switch is audited)
  python -m sentinelhk.cli reset                         delete the active database
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sqlite3
import sys
from pathlib import Path

from . import llm, store

DEMO_DB = Path(__file__).resolve().parent.parent / "data" / "demo.db"


def _port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def demo_readiness(port: int = 8700, host: str = "127.0.0.1") -> dict:
    """Perform ordinary local readiness checks without destructive changes or paid API calls."""
    errors: list[str] = []
    db_file = store.db_path()
    try:
        store.registry()
        chain = store.verify()
    except Exception as exc:
        chain = {"ok": False, "rows": 0, "problem": str(exc)}
        errors.append(f"Database check failed ({db_file}): {exc}")

    port_ok = _port_free(host, port)
    if not port_ok:
        errors.append(f"Port {port} on {host} is already in use. Stop the existing server or pass --port.")

    model_info = llm.readiness()
    ops_configured = bool(os.environ.get("SENTINEL_OPS_PASSWORD"))
    comp_configured = bool(os.environ.get("SENTINEL_COMPLIANCE_PASSWORD"))
    base = f"http://{host}:{port}"
    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "db_path": str(db_file),
        "gateway_mode": store.get_mode(),
        "chain": chain,
        "model": model_info,
        "ops_configured": ops_configured,
        "compliance_configured": comp_configured,
        "urls": {
            "demo_centre": f"{base}/demo",
            "customer": f"{base}/customer",
            "officer_console": f"{base}/",
            "mobile_preview": f"{base}/m",
            "audit_report": f"{base}/report",
            "reviewer_login": f"{base}/login",
        },
    }


def main():
    ap = argparse.ArgumentParser(prog="sentinelhk", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    dm = sub.add_parser("demo", help="launch the local SentinelHK competition demo server")
    dm.add_argument("--port", type=int, default=8700)
    dm.add_argument("--db", default="", help="database path (defaults to isolated data/demo.db unless SENTINEL_DB is set)")
    dm.add_argument("--fresh", action="store_true", help="explicitly clear the isolated demo DB before starting")
    dm.add_argument("--check-only", action="store_true", help="run readiness checks and print status without starting the server")
    d = sub.add_parser("dashboard"); d.add_argument("--port", type=int, default=8700)
    sub.add_parser("verify")
    e = sub.add_parser("export"); e.add_argument("--format", choices=["csv", "json"], default="csv")
    t = sub.add_parser("tamper-demo"); t.add_argument("--row", type=int, help="row to alter (default: the first REJECTED row)")
    sub.add_parser("reset")
    sub.add_parser("report")
    m = sub.add_parser("mode"); m.add_argument("mode", nargs="?", choices=list(store.MODES))
    m.add_argument("--officer", default="cli", help="name recorded in the audit log")
    a = ap.parse_args()

    if a.cmd == "demo":
        # Use isolated synthetic demo DB by default so existing data/sentinel.db is never modified.
        if a.db:
            os.environ["SENTINEL_DB"] = a.db
        elif not os.environ.get("SENTINEL_DB"):
            os.environ["SENTINEL_DB"] = str(DEMO_DB)
        if a.fresh:
            target_db = store.db_path().resolve()
            if target_db == store.DEFAULT_DB.resolve():
                sys.exit("Refusing --fresh on default data/sentinel.db. Pass --db data/demo.db or use `sentinelhk.cli reset` explicitly.")
            store.reset()
        info = demo_readiness(port=a.port)
        print("=" * 72)
        print(" SentinelHK — Competition Demo Launcher (Synthetic ExampleBank Prototype)")
        print("=" * 72)
        print(f" Database:     {info['db_path']}")
        print(f" Gateway mode: {info['gateway_mode']}")
        print(f" Audit chain:  {'INTACT' if info['chain']['ok'] else 'BROKEN'} ({info['chain'].get('rows', 0)} rows)")
        print(f" Agent mode:   {info['model']['mode_label']} — {info['model']['status_label']}")
        if not info["ops_configured"]:
            print(" Reviewer 1LoD: NOT CONFIGURED — set SENTINEL_OPS_PASSWORD before signing in at /login")
        else:
            print(f" Reviewer 1LoD: configured (user: {os.environ.get('SENTINEL_OPS_USER', 'ops-supervisor')})")
        print("-" * 72)
        for label, url in (
            ("Demo Centre:         ", info["urls"]["demo_centre"]),
            ("Customer Assistant:  ", info["urls"]["customer"]),
            ("Officer Console:     ", info["urls"]["officer_console"]),
            ("Mobile Preview:      ", info["urls"]["mobile_preview"]),
            ("Printable Report:    ", info["urls"]["audit_report"]),
            ("Reviewer Sign-In:    ", info["urls"]["reviewer_login"]),
        ):
            print(f" {label}{url}")
        print("=" * 72)
        if a.check_only:
            sys.exit(0 if info["ok"] else 1)
        if not info["ok"]:
            for err in info["errors"]:
                print(f"ERROR: {err}", file=sys.stderr)
            sys.exit(1)
        import uvicorn
        uvicorn.run("sentinelhk.dashboard.app:app", host="127.0.0.1", port=a.port, log_level="warning")
    elif a.cmd == "dashboard":
        import uvicorn
        print(f"Officer console: http://127.0.0.1:{a.port}   (database {store.db_path()})")
        uvicorn.run("sentinelhk.dashboard.app:app", host="127.0.0.1", port=a.port, log_level="warning")
    elif a.cmd == "verify":
        v = store.verify()
        print(json.dumps(v, indent=1))
        sys.exit(0 if v["ok"] else 1)
    elif a.cmd == "export":
        sys.stdout.write(store.export(a.format))
    elif a.cmd == "tamper-demo":
        rows = list(reversed(store.audit_rows()))
        target = next((r for r in rows if r["id"] == a.row), None) if a.row else \
            next((r for r in rows if r["verdict"] == "REJECTED"), next((r for r in rows if r["verdict"] == "HOLD"), rows[0] if rows else None))
        if not target:
            sys.exit("Audit log is empty: run the demo first.")
        print(f"Before: {json.dumps(store.verify())}")
        new = "APPROVED" if target["verdict"] == "REJECTED" else "ALLOW"
        print(f"An insider edits row {target['id']} directly in the database: verdict {target['verdict']} -> {new}")
        con = sqlite3.connect(store.db_path())
        con.execute("UPDATE audit SET verdict=? WHERE id=?", (new, target["id"]))
        con.commit(); con.close()
        v = store.verify()
        print(f"After:  {json.dumps(v)}")
        print("The chain is broken at that row, so the edit is detected." if not v["ok"] else "Not detected (unexpected).")
    elif a.cmd == "report":
        from .report import build_html
        html = build_html()
        out = getattr(sys.stdout, "buffer", None)
        if out is None:
            sys.stdout.write(html)
        else:
            sys.stdout.flush()
            out.write(html.encode("utf-8"))
            out.flush()
    elif a.cmd == "mode":
        if a.mode:
            changed = store.set_mode(a.mode, a.officer)
            print(f"Gateway mode: {a.mode}" + ("" if changed else " (unchanged)"))
        else:
            print(f"Gateway mode: {store.get_mode()}")
    elif a.cmd == "reset":
        store.reset()
        print(f"Deleted {store.db_path()}")


if __name__ == "__main__":
    main()
