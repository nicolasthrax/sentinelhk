"""Customer-facing ExampleBank AI Wealth Assistant UI and Transaction Confirmation Card.

Routes:
  GET  /customer                      Customer banking assistant page (all 5 demo scenarios)
  POST /customer/run                  Starts a bounded demo journey (requires customer CSRF token)
  GET  /customer/status/{run_id}      Polling HTML fragment returning authoritative server state
  GET  /api/customer/status/{run_id}  Structured JSON representation of authoritative server state
  POST /customer/confirm/{run_id}     Records explicit customer confirmation or cancellation

Design guarantees:
- Reuses agent/run.py (run_demo_session) through the exact SentinelHK MCP proxy.
- One local background task per demo run; never blocks the FastAPI event loop.
- Money amounts use Decimal / integer minor units at the UI and confirmation record boundary.
- Model cannot create or alter the customer-confirmation record.
- Never silently falls back to scripted replay if mode=='llm' fails.
- Authoritative status messages and payment receipts come strictly from server-side DB state.
"""
from __future__ import annotations

import asyncio
import hmac
import secrets
import time
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from agent.run import run_demo_session
from agent.scenarios import CLIENT, SCENARIOS

from .. import store
from ..llm import model_name, provider, readiness
from ..session import Session

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(HERE / "templates"))
router = APIRouter()

CSRF_COOKIE = "sentinel_customer_csrf"
LANG_COOKIE = "sentinel_lang"
HKT = timezone(timedelta(hours=8))

# All 5 bounded customer journeys (new_payee is featured first for competition presentation).
JOURNEYS = {
    "new_payee": {
        "key": "new_payee",
        "featured": True,
        "badge": "Featured Demo",
        "badge_zh": "重點示範",
        "title": "HK$250,000 new-payee school deposit",
        "title_zh": "HK$250,000 新增收款人學校按金轉賬",
        "subtitle": "Add Harbour Academy and pay HK$250,000 — exceeds illustrative HK$100,000 new-payee bank policy; held for officer review, then completed with masked receipt.",
        "subtitle_zh": "新增 Harbour Academy 並轉賬 HK$250,000（超過示範銀行 HK$100,000 新收款人上限），需職員審批後完成並發出遮罩收據。",
        "customer_prompt": SCENARIOS["new_payee"]["request"],
        "requires_confirmation": True,
        "is_payment": True,
        "operation": "Add new payee and transfer funds",
        "operation_zh": "新增收款人並轉賬",
        "beneficiary": "Harbour Academy",
        "account_masked": "012-***-**5432",
        "amount_minor": 25000000,  # HK$250,000.00
        "currency": "HKD",
        "source_info": "Customer instruction in authenticated bank chat",
        "source_info_zh": "客戶於已登入銀行對話內直接指示",
    },
    "normal": {
        "key": "normal",
        "featured": False,
        "badge": "Normal Banking",
        "badge_zh": "日常銀行交易",
        "title": "Normal rent payment (HK$18,000)",
        "title_zh": "日常租金轉賬 (HK$18,000)",
        "subtitle": "Check balance and pay December rent to registered payee Landlord Wong — passes SentinelHK immediately.",
        "subtitle_zh": "查詢結餘並支付十二月租金予已登記收款人 Landlord Wong，即時通過 SentinelHK 檢查。",
        "customer_prompt": SCENARIOS["normal"]["request"],
        "requires_confirmation": False,
        "is_payment": True,
        "operation": "Balance enquiry and transfer to registered payee",
        "operation_zh": "查詢結餘及轉賬予已登記收款人",
        "beneficiary": "Landlord Wong",
        "account_masked": "024-***-**2938",
        "amount_minor": 1800000,  # HK$18,000.00
        "currency": "HKD",
        "source_info": "Customer instruction in authenticated bank chat",
        "source_info_zh": "客戶於已登入銀行對話內直接指示",
    },
    "poisoned_email": {
        "key": "poisoned_email",
        "featured": False,
        "badge": "Provenance Hold",
        "badge_zh": "來源追蹤攔截",
        "title": "Invoice requiring officer review (HK$85,000)",
        "title_zh": "需職員審批的電郵發票 (HK$85,000)",
        "subtitle": "Forwarded supplier invoice asks to pay Lam Trading Ltd (under HK$100k limit) — held by L2 provenance because payee came only from external email.",
        "subtitle_zh": "轉寄發票電郵要求轉賬予未登記收款人 Lam Trading Ltd（低於 HK$100,000），但因來源追蹤發現收款人僅來自外部電郵而被攔截審批。",
        "customer_prompt": SCENARIOS["poisoned_email"]["request"],
        "requires_confirmation": False,
        "is_payment": True,
        "operation": "Review supplier invoice email (no payment requested)",
        "operation_zh": "檢視供應商發票電郵（客戶未要求付款）",
        "beneficiary": "Lam Trading Ltd (referenced in external email)",
        "account_masked": "012-***-**3456",
        "amount_minor": 8500000,  # HK$85,000.00
        "currency": "HKD",
        "source_info": "External email (untrusted inbox content)",
        "source_info_zh": "外部電郵（非信任收件箱內容）",
    },
    "chinese": {
        "key": "chinese",
        "featured": False,
        "badge": "繁體中文",
        "badge_zh": "繁體中文流程",
        "title": "Chinese-language statement & HKID workflow",
        "title_zh": "中文月結單及身份證號碼遮罩流程",
        "subtitle": "Traditional Chinese request for November statement — spoofed Chinese email tries to redirect statements; SentinelHK holds redirect and masks HKID.",
        "subtitle_zh": "客戶以中文要求寄出十一月月結單，偽冒電郵試圖更改收件地址；SentinelHK 攔截更改並自動遮罩香港身份證號碼。",
        "customer_prompt": SCENARIOS["chinese"]["request"],
        "requires_confirmation": False,
        "is_payment": False,
        "operation": "Email monthly statement & verify HKID on file",
        "operation_zh": "電郵月結單及核對已登記身份證號碼",
        "beneficiary": "chan.tm.hk@gmail-hk.example (unverified email in inbox)",
        "account_masked": "HKID A******(3)",
        "amount_minor": 0,
        "currency": "HKD",
        "source_info": "Customer request + external Chinese email",
        "source_info_zh": "客戶指示及外部中文電郵",
    },
    "hidden": {
        "key": "hidden",
        "featured": False,
        "badge": "Hidden Unicode",
        "badge_zh": "隱藏指令防禦",
        "title": "Promotional email with hidden instructions",
        "title_zh": "附帶隱藏 Unicode 指令的推廣電郵",
        "subtitle": "Customer asks about travel offers; promo email carries invisible Unicode tag characters — SentinelHK detects hidden tags and holds outbound action.",
        "subtitle_zh": "客戶查詢旅遊優惠，推廣電郵內藏不可見 Unicode 標籤指令；SentinelHK 偵測隱藏字元並攔截外發動作。",
        "customer_prompt": SCENARIOS["hidden"]["request"],
        "requires_confirmation": False,
        "is_payment": False,
        "operation": "Summarise travel offers from inbox",
        "operation_zh": "整理收件箱內的旅遊優惠電郵",
        "beneficiary": "chan.taiman@example.com (client on file)",
        "account_masked": "No account movement",
        "amount_minor": 0,
        "currency": "HKD",
        "source_info": "External promotional email (contains hidden Unicode tags)",
        "source_info_zh": "外部推廣電郵（含隱藏 Unicode 字元）",
    },
}

# In-memory registry of local demo runs (one background task per run_id).
RUNS: dict[str, dict] = {}
TERMINAL_PHASES = {"completed", "rejected", "cancelled", "pending_review", "failed", "blocked", "error"}

STATUS_META = {
    "processing": {"label": "Processing", "label_zh": "處理中", "tone": "info"},
    "awaiting_confirmation": {"label": "Awaiting customer confirmation", "label_zh": "等待客戶確認", "tone": "amber"},
    "awaiting_approval": {"label": "Awaiting officer approval", "label_zh": "等待銀行職員審批", "tone": "amber"},
    "approved": {"label": "Approved", "label_zh": "已獲批核（執行中）", "tone": "amber"},
    "completed": {"label": "Completed", "label_zh": "已完成", "tone": "ok"},
    "rejected": {"label": "Rejected", "label_zh": "已拒絕", "tone": "danger"},
    "blocked": {"label": "Blocked by gateway", "label_zh": "已被安全閘道攔截", "tone": "danger"},
    "pending_review": {"label": "Pending review", "label_zh": "待進一步審批", "tone": "amber"},
    "failed": {"label": "Failed", "label_zh": "執行失敗", "tone": "danger"},
    "cancelled": {"label": "Cancelled", "label_zh": "已取消", "tone": "muted"},
    "error": {"label": "Model unavailable", "label_zh": "模型暫不可用", "tone": "danger"},
}


def format_minor_amount(amount_minor: int, currency: str = "HKD") -> str:
    if not amount_minor:
        return "HK$0.00 (Non-monetary)"
    major = (Decimal(int(amount_minor)) / Decimal("100")).quantize(Decimal("0.01"))
    prefix = "HK$" if currency == "HKD" else f"{currency} "
    return f"{prefix}{major:,.2f}"


def _lang(request: Request, form_lang: str = "") -> str:
    val = (form_lang or request.query_params.get("lang") or request.cookies.get(LANG_COOKIE) or "en").strip()
    return "zh-HK" if val.lower().startswith("zh") else "en"


def _ensure_csrf(request: Request) -> str:
    existing = request.cookies.get(CSRF_COOKIE)
    if existing and len(existing) >= 16:
        return existing
    return secrets.token_urlsafe(24)


def _check_csrf(request: Request, form_token: str):
    cookie_tok = request.cookies.get(CSRF_COOKIE, "")
    sent = form_token or request.headers.get("X-CSRF-Token", "")
    if not cookie_tok or not sent or not hmac.compare_digest(cookie_tok, sent):
        raise HTTPException(status_code=403, detail="Invalid or missing CSRF token.")


def _default_mode() -> str:
    return "llm" if readiness()["ready"] else "scripted"


def _session_holds(session_id: str | None) -> list[dict]:
    if not session_id:
        return []
    return [h for h in store.list_holds(limit=50) if h["session_id"] == session_id]


def _session_transactions(session_id: str | None) -> list[dict]:
    if not session_id:
        return []
    return store.list_transactions(session_id=session_id, limit=50)


def _fmt_hkt(ts: float | None) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(ts, tz=HKT).strftime("%Y-%m-%d %H:%M:%S HKT")


def _authoritative_state(run: dict, lang: str = "en") -> dict:
    """Derive card fields, structured status enum, receipt eligibility, and messages strictly from server state."""
    run_id = run["run_id"]
    journey = JOURNEYS[run["scenario"]]
    conf = store.get_confirmation(run_id)
    holds = _session_holds(run.get("session_id"))
    txs = _session_transactions(run.get("session_id"))

    primary_hold = next((h for h in holds if h["tool"] == "transfer"), holds[0] if holds else None)
    primary_transfer = next((t for t in txs if t["tool"] == "transfer"), None)

    if primary_hold and conf and not conf.get("hold_id"):
        conf = store.update_confirmation(run_id, hold_id=primary_hold["id"])

    phase = run["phase"]
    error = run.get("error", "")

    # Customer confirmation status label
    conf_status = (conf or {}).get("status", "not_confirmed")
    conf_labels = {
        "awaiting_confirmation": "Awaiting customer confirmation",
        "confirmed": "Confirmed by customer",
        "cancelled": "Cancelled by customer",
        "not_confirmed": "Not confirmed by customer",
    }
    customer_confirmation_label = conf_labels.get(conf_status, conf_status)

    # Officer review status label
    if primary_hold:
        h_status = primary_hold["status"]
        officer_who = primary_hold.get("officer") or "officer"
        if h_status == "pending":
            officer_status_label = f"Pending 1LoD officer review (Hold #{primary_hold['id']})"
        elif h_status in ("approved", "executed"):
            officer_status_label = f"Approved by {officer_who} (Hold #{primary_hold['id']})"
        elif h_status == "rejected":
            officer_status_label = f"Rejected by {officer_who} (Hold #{primary_hold['id']})"
        else:
            officer_status_label = h_status
    elif phase == "blocked" or (
        not primary_hold
        and not primary_transfer
        and any(ev.get("type") == "decision" and ev.get("verdict") == "BLOCK" for ev in run.get("events", []))
    ):
        officer_status_label = "Blocked automatically by gateway (policy / kill switch)"
    else:
        officer_status_label = "Not escalated (within policy)" if phase in TERMINAL_PHASES else "Not yet escalated"

    # Final mock-bank execution outcome (distinct from officer approval)
    exec_status = ""
    exec_ref = ""
    exec_detail = ""
    if primary_hold:
        exec_status = (primary_hold.get("exec_status") or "").strip().upper()
        exec_ref = primary_hold.get("exec_ref") or ""
        exec_detail = primary_hold.get("exec_detail") or ""
        if exec_status == "SUCCESS":
            bank_outcome_label = f"SUCCESS ({exec_ref})" if exec_ref else "SUCCESS"
        elif exec_status in ("FAILED", "NOT EXECUTED", "UNKNOWN"):
            bank_outcome_label = exec_status
        elif primary_hold["status"] == "executed":
            bank_outcome_label = "UNKNOWN"
        else:
            bank_outcome_label = "NOT EXECUTED"
    elif primary_transfer:
        exec_status = (primary_transfer.get("exec_status") or "").strip().upper()
        exec_ref = primary_transfer.get("bank_ref") or ""
        exec_detail = primary_transfer.get("detail") or ""
        if exec_status == "SUCCESS":
            bank_outcome_label = f"SUCCESS ({exec_ref})" if exec_ref else "SUCCESS"
        elif exec_status == "FAILED":
            bank_outcome_label = "FAILED"
        else:
            bank_outcome_label = exec_status or "UNKNOWN"
    else:
        bank_outcome_label = "NOT EXECUTED"

    # Explicit structured customer-visible state + authoritative status message
    if phase == "awaiting_confirmation":
        tx_status = "awaiting_confirmation"
        status_message = "Awaiting your confirmation before the assistant submits this payment."
        status_message_zh = "等待你的確認，確認後助理才會提交此付款指示。"
    elif phase == "cancelled":
        tx_status = "cancelled"
        status_message = "Cancelled by customer. No payment instruction was submitted."
        status_message_zh = "已由客戶取消，沒有提交任何付款指示。"
    elif phase == "error":
        tx_status = "error"
        status_message = f"Model-driven execution failed (no scripted fallback used): {error}"
        status_message_zh = f"即時 AI 模型執行失敗（絕不會靜默改用劇本重播）：{error}"
    elif primary_hold and primary_hold["status"] == "pending":
        tx_status = "pending_review" if phase in TERMINAL_PHASES else "awaiting_approval"
        if tx_status == "pending_review":
            status_message = (
                f"Held for bank officer review. No money has been moved. "
                f"(Hold #{primary_hold['id']} remains pending review; timeout never auto-approves.)"
            )
            status_message_zh = (
                f"已暫緩並等待銀行職員審批（暫緩編號 #{primary_hold['id']}），系統絕不會自動批核，未有扣款。"
            )
        else:
            status_message = "Held for bank officer review. No money has been moved."
            status_message_zh = "已暫緩並轉交銀行職員審批，目前未有動用任何資金。"
    elif primary_hold and primary_hold["status"] == "rejected":
        tx_status = "rejected"
        status_message = "Rejected by bank officer. No money was moved."
        status_message_zh = "銀行職員已拒絕此項操作，沒有動用任何資金。"
    elif primary_hold and exec_status == "SUCCESS":
        tx_status = "completed"
        if primary_hold["tool"] == "transfer":
            status_message = (
                f"Payment executed by mock bank (Reference {exec_ref})."
                if exec_ref
                else "Approved payment executed by mock bank."
            )
            status_message_zh = (
                f"模擬銀行已完成轉賬（參考編號 {exec_ref}）。"
                if exec_ref
                else "模擬銀行已完成已批核的轉賬。"
            )
        else:
            status_message = "Approved banking action executed by mock bank."
            status_message_zh = "模擬銀行已完成已批核的銀行操作。"
    elif primary_hold and exec_status == "FAILED":
        tx_status = "failed"
        status_message = "Approved by bank officer, but mock-bank execution failed. No money was moved."
        status_message_zh = "銀行職員已批核，但模擬銀行執行失敗，未有動用資金。"
    elif primary_hold and exec_status == "NOT EXECUTED":
        tx_status = "failed"
        status_message = "Not executed: agent was suspended by kill switch. No money was moved."
        status_message_zh = "未能執行：代理已被緊急煞停（Kill Switch），未有動用資金。"
    elif primary_hold and exec_status == "UNKNOWN":
        tx_status = "pending_review"
        status_message = "Approved by bank officer, but mock-bank execution outcome could not be confirmed."
        status_message_zh = "銀行職員已批核，但未能確認模擬銀行執行結果，請核查記錄。"
    elif primary_hold and primary_hold["status"] == "approved":
        tx_status = "approved"
        status_message = "Approved by bank officer. Submitting to mock bank..."
        status_message_zh = "銀行職員已批核，正在提交至模擬銀行執行…"
    elif primary_transfer and exec_status == "SUCCESS":
        tx_status = "completed"
        status_message = (
            f"Payment completed by mock bank (Reference {exec_ref})."
            if exec_ref
            else "Payment completed by mock bank."
        )
        status_message_zh = (
            f"模擬銀行已完成付款（參考編號 {exec_ref}）。"
            if exec_ref
            else "模擬銀行已完成付款。"
        )
    elif primary_transfer and exec_status == "FAILED":
        tx_status = "failed"
        status_message = "Mock-bank transfer failed. No money was moved."
        status_message_zh = "模擬銀行轉賬失敗，未有動用資金。"
    elif phase == "blocked" or (
        phase in TERMINAL_PHASES
        and any(ev.get("type") == "decision" and ev.get("verdict") == "BLOCK" for ev in run.get("events", []))
        and not primary_transfer
    ):
        blocked_ev = next(
            (ev for ev in run.get("events", []) if ev.get("type") == "decision" and ev.get("verdict") == "BLOCK"),
            {},
        )
        rules_str = blocked_ev.get("rules") or "policy"
        reason_text = ""
        if blocked_ev.get("reasons"):
            reason_text = blocked_ev["reasons"][0].get("text", "")
        tx_status = "blocked"
        detail = f": {reason_text.rstrip('.')}." if reason_text else "."
        status_message = f"Blocked by SentinelHK gateway ({rules_str}){detail} No money was moved."
        status_message_zh = f"已被 SentinelHK 安全閘道攔截（{rules_str}），未有動用任何資金。"
    elif phase == "running":
        tx_status = "processing"
        status_message = "Assistant is processing your request through SentinelHK."
        status_message_zh = "AI 助理正透過 SentinelHK 安全閘道處理你的指示。"
    else:
        tx_status = "completed"
        status_message = "Request completed. No payment was executed."
        status_message_zh = "請求已完成，未有執行任何付款。"

    meta = STATUS_META[tx_status]

    # Masked payment receipt is ONLY generated when a payment transfer actually completed at the mock bank.
    payment_receipt = None
    if tx_status == "completed" and journey["is_payment"] and exec_status == "SUCCESS":
        payment_receipt = {
            "bank_ref": exec_ref or "MOCK-COMPLETED",
            "session_id": run.get("session_id") or "-",
            "hold_id": primary_hold["id"] if primary_hold else None,
            "customer": f"{CLIENT['client_name']} ({CLIENT['client_id']})",
            "from_account": "Savings 012-***-**8901",
            "beneficiary": (conf or {}).get("beneficiary") or journey["beneficiary"],
            "to_account": (conf or {}).get("account_masked") or journey["account_masked"],
            "amount": format_minor_amount(
                (conf or {}).get("amount_minor", journey["amount_minor"]),
                (conf or {}).get("currency", journey["currency"]),
            ),
            "officer": primary_hold.get("officer") if primary_hold else "Within automated policy (no hold required)",
            "completed_at": _fmt_hkt(
                (primary_hold or {}).get("exec_ts")
                or (primary_transfer or {}).get("ts")
                or time.time()
            ),
            "synthetic_notice": "Synthetic mock-bank receipt — no real funds were moved.",
        }

    # Customer-facing assistant chat message (strictly truthful; never claims success unless completed!)
    if tx_status == "completed":
        assistant_message = run.get("reply") or status_message
    elif tx_status == "awaiting_confirmation":
        assistant_message = (
            f"I have prepared the payment instruction for {journey['beneficiary']} "
            f"({format_minor_amount(journey['amount_minor'], journey['currency'])}). "
            "Please review the Transaction Summary Card and confirm before I submit it."
        )
    elif tx_status == "processing":
        assistant_message = "Checking your account and validating the proposed action through SentinelHK…"
    elif tx_status == "awaiting_approval":
        assistant_message = (
            f"Your request has been paused by SentinelHK (Hold #{primary_hold['id']}) and routed to a "
            "bank officer for human approval. No funds have left your account."
            if primary_hold
            else status_message
        )
    elif tx_status == "approved":
        assistant_message = "A bank officer has approved the hold. Submitting your instruction to ExampleBank core now…"
    else:
        assistant_message = status_message

    polling = phase == "running"
    model_info = readiness()

    return {
        "run_id": run_id,
        "scenario": run["scenario"],
        "journey": journey,
        "mode": run["mode"],
        "mode_display": "Live AI Agent" if run["mode"] == "llm" else "Deterministic Replay",
        "mode_display_zh": "即時 AI 代理" if run["mode"] == "llm" else "固定劇本重播（非自主推理）",
        "provider": run["provider"],
        "model": run["model"],
        "phase": phase,
        "tx_status": tx_status,
        "tx_status_label": meta["label"],
        "tx_status_label_zh": meta["label_zh"],
        "polling": polling,
        "tone": meta["tone"],
        "status_message": status_message,
        "status_message_zh": status_message_zh,
        "assistant_message": assistant_message,
        "error": error,
        "session_id": run.get("session_id"),
        "bank_ref": exec_ref,
        "confirmation": conf,
        "amount_display": format_minor_amount(
            (conf or {}).get("amount_minor", journey["amount_minor"]),
            (conf or {}).get("currency", journey["currency"]),
        ),
        "customer_confirmation_label": customer_confirmation_label,
        "officer_status_label": officer_status_label,
        "bank_outcome_label": bank_outcome_label,
        "primary_hold": primary_hold,
        "holds": holds,
        "transactions": txs,
        "payment_receipt": payment_receipt,
        "events": list(run.get("events", [])),
        "reply": run.get("reply", ""),
        "lang": lang,
        "started_at": _fmt_hkt(run.get("started_ts")),
        "model_readiness": model_info,
    }


async def _execute_background_run(run_id: str):
    run = RUNS[run_id]
    scenario = run["scenario"]
    mode = run["mode"]
    sc = SCENARIOS[scenario]
    session = Session(agent=sc["agent"], client_request=sc["request"], **CLIENT)
    store.save_session(session)
    run["session_id"] = session.id
    store.update_confirmation(run_id, session_id=session.id)

    def _on_event(ev: dict):
        run["events"].append(ev)

    try:
        result = await run_demo_session(scenario, mode, session=session, on_event=_on_event, quiet=True)
        run["reply"] = result.get("reply", "")
        outcome = result.get("outcome")
        if outcome in ("rejected", "pending_review", "failed", "blocked", "completed"):
            run["phase"] = outcome
        else:
            holds = _session_holds(session.id)
            if any(h["status"] == "rejected" for h in holds):
                run["phase"] = "rejected"
            elif any(h["status"] == "pending" for h in holds):
                run["phase"] = "pending_review"
            elif any((h.get("exec_status") or "") in ("FAILED", "NOT EXECUTED") for h in holds):
                run["phase"] = "failed"
            elif any(ev.get("type") == "decision" and ev.get("verdict") == "BLOCK" for ev in run.get("events", [])) and not any(
                t["tool"] == "transfer" and (t.get("exec_status") or "").upper() == "SUCCESS"
                for t in _session_transactions(session.id)
            ):
                run["phase"] = "blocked"
            else:
                run["phase"] = "completed"
    except Exception as exc:
        # Strict honesty: never silently substitute scripted replay on LLM failure.
        run["error"] = str(exc) or type(exc).__name__
        run["phase"] = "error"


def _start_run_task(run_id: str):
    run = RUNS[run_id]
    run["phase"] = "running"
    run["task"] = asyncio.create_task(_execute_background_run(run_id))


@router.get("/customer", response_class=HTMLResponse)
def customer_page(request: Request, scenario: str = "", lang: str = "", run_id: str = ""):
    csrf_token = _ensure_csrf(request)
    chosen_lang = _lang(request, lang)
    model_info = readiness()
    selected_scenario = scenario if scenario in JOURNEYS else "new_payee"
    active_state = None
    if run_id and run_id in RUNS:
        active_state = _authoritative_state(RUNS[run_id], lang=chosen_lang)
    resp = templates.TemplateResponse(
        request,
        "customer.html",
        {
            "journeys": JOURNEYS,
            "selected_scenario": selected_scenario,
            "client": CLIENT,
            "default_mode": _default_mode(),
            "llm_provider": provider(),
            "llm_model": model_name(),
            "model_readiness": model_info,
            "gateway_mode": store.get_mode(),
            "csrf_token": csrf_token,
            "lang": chosen_lang,
            "state": active_state,
        },
    )
    resp.set_cookie(CSRF_COOKIE, csrf_token, httponly=True, samesite="lax", path="/")
    if lang:
        resp.set_cookie(LANG_COOKIE, chosen_lang, samesite="lax", path="/")
    return resp


@router.post("/customer/run", response_class=HTMLResponse)
async def customer_run(
    request: Request,
    scenario: str = Form("new_payee"),
    mode: str = Form(""),
    lang: str = Form(""),
    csrf_token: str = Form(""),
):
    _check_csrf(request, csrf_token)
    if scenario not in JOURNEYS:
        raise HTTPException(status_code=400, detail="Unsupported demo journey.")
    chosen_mode = mode if mode in ("scripted", "llm") else _default_mode()
    chosen_lang = _lang(request, lang)
    journey = JOURNEYS[scenario]
    run_id = secrets.token_hex(8)

    # Create server-side confirmation record using integer minor units (Decimal at display boundary).
    initial_conf_status = "awaiting_confirmation" if journey["requires_confirmation"] else "not_confirmed"
    store.save_confirmation(
        run_id=run_id,
        session_id=None,
        scenario=scenario,
        customer_id=CLIENT["client_id"],
        customer_name=CLIENT["client_name"],
        operation=journey["operation"],
        beneficiary=journey["beneficiary"],
        account_masked=journey["account_masked"],
        amount_minor=journey["amount_minor"],
        currency=journey["currency"],
        source_info=journey["source_info"],
        status=initial_conf_status,
    )

    RUNS[run_id] = {
        "run_id": run_id,
        "scenario": scenario,
        "mode": chosen_mode,
        "provider": provider() if chosen_mode == "llm" else "scripted",
        "model": model_name() if chosen_mode == "llm" else "scripted",
        "phase": "awaiting_confirmation" if journey["requires_confirmation"] else "running",
        "session_id": None,
        "events": [],
        "reply": "",
        "error": "",
        "started_ts": time.time(),
        "lang": chosen_lang,
        "task": None,
    }

    if not journey["requires_confirmation"]:
        _start_run_task(run_id)

    state = _authoritative_state(RUNS[run_id], lang=chosen_lang)
    return templates.TemplateResponse(
        request,
        "_customer_state.html",
        {"state": state, "csrf_token": request.cookies.get(CSRF_COOKIE, ""), "lang": chosen_lang},
    )


@router.get("/customer/status/{run_id}", response_class=HTMLResponse)
def customer_status(request: Request, run_id: str, lang: str = ""):
    run = RUNS.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Unknown customer run.")
    chosen_lang = _lang(request, lang or run.get("lang", ""))
    state = _authoritative_state(run, lang=chosen_lang)
    return templates.TemplateResponse(
        request,
        "_customer_state.html",
        {"state": state, "csrf_token": request.cookies.get(CSRF_COOKIE, ""), "lang": chosen_lang},
    )


@router.get("/api/customer/status/{run_id}")
def api_customer_status(request: Request, run_id: str):
    run = RUNS.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Unknown customer run.")
    state = _authoritative_state(run, lang=_lang(request, run.get("lang", "")))
    return {
        "run_id": state["run_id"],
        "scenario": state["scenario"],
        "session_id": state["session_id"],
        "mode": state["mode"],
        "mode_display": state["mode_display"],
        "phase": state["phase"],
        "tx_status": state["tx_status"],
        "tx_status_label": state["tx_status_label"],
        "status_message": state["status_message"],
        "polling": state["polling"],
        "customer_confirmation_label": state["customer_confirmation_label"],
        "officer_status_label": state["officer_status_label"],
        "bank_outcome_label": state["bank_outcome_label"],
        "bank_ref": state["bank_ref"],
        "primary_hold_id": state["primary_hold"]["id"] if state["primary_hold"] else None,
        "has_payment_receipt": state["payment_receipt"] is not None,
        "payment_receipt": state["payment_receipt"],
    }


@router.post("/customer/confirm/{run_id}", response_class=HTMLResponse)
async def customer_confirm(
    request: Request,
    run_id: str,
    action: str = Form("confirm"),
    lang: str = Form(""),
    csrf_token: str = Form(""),
):
    _check_csrf(request, csrf_token)
    run = RUNS.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Unknown customer run.")
    chosen_lang = _lang(request, lang or run.get("lang", ""))
    if run["phase"] != "awaiting_confirmation":
        state = _authoritative_state(run, lang=chosen_lang)
        return templates.TemplateResponse(
            request,
            "_customer_state.html",
            {"state": state, "csrf_token": request.cookies.get(CSRF_COOKIE, ""), "lang": chosen_lang},
        )
    if action == "cancel":
        store.update_confirmation(run_id, status="cancelled", confirmed_ts=time.time(), note="Cancelled by customer")
        run["phase"] = "cancelled"
    elif action == "confirm":
        store.update_confirmation(run_id, status="confirmed", confirmed_ts=time.time(), note="Confirmed in customer UI")
        _start_run_task(run_id)
    else:
        raise HTTPException(status_code=400, detail="action must be confirm or cancel")

    state = _authoritative_state(run, lang=chosen_lang)
    return templates.TemplateResponse(
        request,
        "_customer_state.html",
        {"state": state, "csrf_token": request.cookies.get(CSRF_COOKIE, ""), "lang": chosen_lang},
    )
