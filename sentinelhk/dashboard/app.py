"""Bank officer dashboard, customer banking assistant, local demo reviewer roles, and evidence receipts.

  python -m sentinelhk.cli dashboard      # http://127.0.0.1:8700

Binds to 127.0.0.1 only. Reviewer roles are local demonstration roles (not production bank SSO).
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from .. import config as C
from .. import llm, regmap, report, store
from . import customer, reviewer

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(HERE / "templates"))
app = FastAPI(title="SentinelHK officer console", version=C.VERSION)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
app.include_router(reviewer.router)
app.include_router(customer.router)


class DecisionIn(BaseModel):
    approve: bool
    officer: str = ""
    note: str = ""


class AgentIn(BaseModel):
    status: str
    officer: str = ""


@app.get("/")
def index():
    return FileResponse(HERE / "static" / "index.html")


@app.get("/m")
def phone():
    """Phone approval view: the oldest pending hold, one at a time."""
    return FileResponse(HERE / "static" / "mobile.html")


@app.get("/demo", response_class=HTMLResponse)
def demo_centre(request: Request, lang: str = ""):
    """Competition Demo Centre: single entry point for presenting SentinelHK end-to-end."""
    chosen_lang = "zh-HK" if (lang or request.cookies.get("sentinel_lang", "")).lower().startswith("zh") else "en"
    chain = store.verify_cached()
    model_info = llm.readiness()
    user = reviewer.current_reviewer(request)
    return templates.TemplateResponse(
        request,
        "demo.html",
        {
            "lang": chosen_lang,
            "version": C.VERSION,
            "gateway_mode": store.get_mode(),
            "model_readiness": model_info,
            "chain": chain,
            "pending": store.count_holds("pending"),
            "overview": store.overview(),
            "journeys": customer.JOURNEYS,
            "user": user,
            "ops_configured": bool(reviewer._configured_accounts()),
            "db_path": store.db_path().name,
        },
    )


@app.get("/api/model/status")
def model_status():
    """Non-sensitive LLM provider readiness check (never exposes API keys)."""
    return llm.readiness()


@app.get("/api/summary")
def summary():
    counts = {k: 0 for k in ("ALLOW", "MASK", "HOLD", "BLOCK")}
    counts.update({k: n for k, n in store.verdict_counts().items() if k in counts})
    return {"counts": counts, "pending": store.count_holds("pending"), "chain": store.verify_cached(), "version": C.VERSION,
            "mode": store.get_mode(), "hold_timeout": C.hold_timeout(), "model": llm.readiness()}


@app.get("/api/overview")
def overview():
    return store.overview()


@app.get("/api/regmap")
def rule_basis():
    """Each rule ID with the guidance it maps to (the team's mapping; no compliance claim)."""
    return regmap.table()


@app.get("/report", response_class=HTMLResponse)
def audit_report(session_id: str | None = None):
    return report.build_html(session_id=session_id)


@app.get("/receipt/{hold_id}", response_class=HTMLResponse)
def evidence_receipt(request: Request, hold_id: int):
    ctx = report.build_receipt_context(hold_id)
    if not ctx:
        raise HTTPException(404, "no such hold")
    return templates.TemplateResponse(request, "receipt.html", {"r": ctx})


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
        h["confirmation"] = store.get_confirmation_for_hold(h["id"], h["session_id"])
    return hs


@app.post("/api/holds/{hid}/decide")
def decide(hid: int, d: DecisionIn, request: Request):
    actor = reviewer.require_operations(request)
    h = store.get_hold(hid)
    if not h:
        raise HTTPException(404, "no such hold")
    if h["status"] != "pending":
        raise HTTPException(409, f"hold is already {h['status']}")
    officer_name = d.officer.strip() or actor["username"]
    out = store.decide_hold(hid, d.approve, officer_name, d.note.strip())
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
def set_agent(name: str, a: AgentIn, request: Request):
    actor = reviewer.require_operations(request)
    if name not in store.registry():
        raise HTTPException(404, "no such agent")
    if a.status not in ("active", "suspended"):
        raise HTTPException(400, "status must be active or suspended")
    officer_name = a.officer.strip() or actor["username"]
    store.set_agent_status(name, a.status, officer_name)
    return store.registry()[name]


@app.get("/healthz", response_class=PlainTextResponse)
def healthz():
    return "ok"
