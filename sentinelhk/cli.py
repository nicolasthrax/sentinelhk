"""SentinelHK command line.

  python -m sentinelhk.cli dashboard [--port 8700]   officer console
  python -m sentinelhk.cli verify                    check the audit hash chain
  python -m sentinelhk.cli export --format csv|json  write the audit log to stdout
  python -m sentinelhk.cli tamper-demo               change one audit row (as an attacker would) and verify again
  python -m sentinelhk.cli report > report.html      printable audit report (chain check, holds, rules and guidance)
  python -m sentinelhk.cli mode [shadow|enforce]     show or switch the gateway mode (every switch is audited)
  python -m sentinelhk.cli reset                     delete the demo database
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys

from . import store


def main():
    ap = argparse.ArgumentParser(prog="sentinelhk", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dashboard"); d.add_argument("--port", type=int, default=8700)
    sub.add_parser("verify")
    e = sub.add_parser("export"); e.add_argument("--format", choices=["csv", "json"], default="csv")
    t = sub.add_parser("tamper-demo"); t.add_argument("--row", type=int, help="row to alter (default: the first REJECTED row)")
    sub.add_parser("reset")
    sub.add_parser("report")
    m = sub.add_parser("mode"); m.add_argument("mode", nargs="?", choices=list(store.MODES))
    m.add_argument("--officer", default="cli", help="name recorded in the audit log")
    a = ap.parse_args()

    if a.cmd == "dashboard":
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
        else:                                  # the page says charset=utf-8, so write UTF-8 whatever the console's locale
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
