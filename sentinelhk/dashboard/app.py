"""Bank officer dashboard: hold queue, audit log, agent registry (kill switch).

  python -m sentinelhk.cli dashboard      # http://127.0.0.1:8700

FastAPI serves one static page and a small JSON API; the page polls every 1.5 s.
It binds to 127.0.0.1 only: there is no login in this prototype (see README, "Limits").
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import config as C
from .. import regmap, report, store

HERE = Path(__file__).parent
app = FastAPI(title="SentinelHK officer console", version=C.VERSION)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


class DecisionIn(BaseModel):
    approve: bool
    officer: str = "officer"
    note: str = ""


class AgentIn(BaseModel):
    status: str
    officer: str = "officer"


@app.get("/")
def index():
    return FileResponse(HERE / "static" / "index.html")


@app.get("/m")
def phone():
    """Phone approval view: the oldest pending hold, one at a time."""
    return FileResponse(HERE / "static" / "mobile.html")


@app.get("/api/summary")
def summary():
    counts = {k: 0 for k in ("ALLOW", "MASK", "HOLD", "BLOCK")}
    counts.update({k: n for k, n in store.verdict_counts().items() if k in counts})
    return {"counts": counts, "pending": store.count_holds("pending"), "chain": store.verify_cached(), "version": C.VERSION,
            "mode": store.get_mode(), "hold_timeout": C.hold_timeout()}


@app.get("/api/overview")
def overview():
    return store.overview()


@app.get("/api/regmap")
def rule_basis():
    """Each rule ID with the guidance it maps to (the team's mapping; no compliance claim)."""
    return regmap.table()


@app.get("/report", response_class=HTMLResponse)
def audit_report():
    return report.build_html()


@app.get("/api/holds")
def holds(status: str | None = None):
    """Every pending hold (an agent is waiting on each one), then the 50 most recent decided ones."""
    if status:
        hs = store.list_holds(status, limit=None if status == "pending" else 50)
    else:
        hs = store.list_holds("pending", limit=None) + store.list_holds(exclude_status="pending", limit=50)
    for h in hs:
        s = store.load_session(h["session_id"])
        h["client"] = {"name": s.client_name, "id": s.client_id} if s else None
    return hs


@app.post("/api/holds/{hid}/decide")
def decide(hid: int, d: DecisionIn):
    h = store.get_hold(hid)
    if not h:
        raise HTTPException(404, "no such hold")
    if h["status"] != "pending":
        raise HTTPException(409, f"hold is already {h['status']}")
    out = store.decide_hold(hid, d.approve, d.officer.strip() or "officer", d.note.strip())
    if out["status"] != ("approved" if d.approve else "rejected"):
        raise HTTPException(409, f"hold was already {out['status']} by {out.get('officer') or 'another officer'}")
    return out


@app.get("/api/audit")
def audit(limit: int = 200):
    return store.audit_rows(limit=limit)


@app.get("/api/audit/verify")
def verify():
    return store.verify()


@app.get("/api/audit/export.csv")
def export_csv():
    return Response(store.export("csv"), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=sentinelhk-audit.csv"})


@app.get("/api/audit/export.json")
def export_json():
    return Response(store.export("json"), media_type="application/json",
                    headers={"Content-Disposition": "attachment; filename=sentinelhk-audit.json"})


@app.get("/api/agents")
def agents():
    return store.registry()


@app.post("/api/agents/{name}")
def set_agent(name: str, a: AgentIn):
    if name not in store.registry():
        raise HTTPException(404, "no such agent")
    if a.status not in ("active", "suspended"):
        raise HTTPException(400, "status must be active or suspended")
    store.set_agent_status(name, a.status, a.officer)
    return store.registry()[name]


@app.get("/healthz", response_class=PlainTextResponse)
def healthz():
    return "ok"
