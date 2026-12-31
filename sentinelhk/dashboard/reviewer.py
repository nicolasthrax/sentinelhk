"""Local demonstration reviewer roles for SentinelHK.

Provides two local roles (operations = 1LoD Payment Operations Supervisor,
compliance = 2LoD Compliance Reviewer) with environment-provided credentials,
signed HTTP-only session cookies, and CSRF token verification.

Local demonstration roles — not production bank SSO.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(HERE / "templates"))
router = APIRouter()

COOKIE_NAME = "sentinel_reviewer"
SESSION_TTL_SECONDS = 8 * 3600
_PROCESS_SECRET = secrets.token_hex(32)

ROLE_LABELS = {
    "operations": "Payment Operations Supervisor (1LoD)",
    "compliance": "Compliance Reviewer (2LoD)",
}


def _signing_secret() -> bytes:
    return (os.environ.get("SENTINEL_SESSION_SECRET") or _PROCESS_SECRET).encode("utf-8")


def _sign(payload_b64: str) -> str:
    return hmac.new(_signing_secret(), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()


def encode_session(data: dict) -> str:
    raw = json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii")
    return f"{b64}.{_sign(b64)}"


def decode_session(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    b64, sig = token.rsplit(".", 1)
    if not hmac.compare_digest(_sign(b64), sig):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(b64.encode("ascii")).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    if time.time() - float(data.get("iat", 0)) > SESSION_TTL_SECONDS:
        return None
    if data.get("role") not in ROLE_LABELS:
        return None
    return data


def _configured_accounts() -> dict[str, dict]:
    """Read demo reviewer credentials strictly from environment variables (never hardcoded)."""
    accounts: dict[str, dict] = {}
    ops_pw = os.environ.get("SENTINEL_OPS_PASSWORD", "")
    if ops_pw:
        ops_user = os.environ.get("SENTINEL_OPS_USER", "ops-supervisor").strip() or "ops-supervisor"
        accounts[ops_user] = {"password": ops_pw, "role": "operations", "display_role": ROLE_LABELS["operations"]}
    comp_pw = os.environ.get("SENTINEL_COMPLIANCE_PASSWORD", "")
    if comp_pw:
        comp_user = os.environ.get("SENTINEL_COMPLIANCE_USER", "compliance-reviewer").strip() or "compliance-reviewer"
        accounts[comp_user] = {"password": comp_pw, "role": "compliance", "display_role": ROLE_LABELS["compliance"]}
    return accounts


def current_reviewer(request: Request) -> dict | None:
    return decode_session(request.cookies.get(COOKIE_NAME))


def require_operations(request: Request, csrf_token: str | None = None) -> dict:
    """Enforce 1LoD operations role and CSRF token on state-changing console actions."""
    user = current_reviewer(request)
    if not user:
        raise HTTPException(
            status_code=401,
            detail="Sign in as Payment Operations Supervisor (1LoD) at /login to perform this action.",
        )
    if user.get("role") != "operations":
        raise HTTPException(
            status_code=403,
            detail="Compliance Reviewer (2LoD) is read-only and cannot approve, reject, or change agent status.",
        )
    sent = csrf_token or request.headers.get("X-CSRF-Token", "")
    expected = user.get("csrf_token", "")
    if not sent or not expected or not hmac.compare_digest(sent, expected):
        raise HTTPException(status_code=403, detail="Invalid or missing CSRF token.")
    return user


def _safe_next(next_url: str) -> str:
    if next_url and next_url.startswith("/") and not next_url.startswith("//"):
        return next_url
    return "/"


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/"):
    accounts = _configured_accounts()
    user = current_reviewer(request)
    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "error": "",
            "next_url": _safe_next(next),
            "user": user,
            "ops_configured": bool(os.environ.get("SENTINEL_OPS_PASSWORD")),
            "compliance_configured": bool(os.environ.get("SENTINEL_COMPLIANCE_PASSWORD")),
            "ops_user_hint": os.environ.get("SENTINEL_OPS_USER", "ops-supervisor"),
            "compliance_user_hint": os.environ.get("SENTINEL_COMPLIANCE_USER", "compliance-reviewer"),
            "any_configured": bool(accounts),
        },
    )


@router.post("/login")
def login_submit(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    next: str = Form("/"),
):
    accounts = _configured_accounts()
    acct = accounts.get(username.strip())
    if not acct or not hmac.compare_digest(acct["password"], password):
        error = (
            "No local demo reviewer passwords are set in the environment. "
            "Set SENTINEL_OPS_PASSWORD and/or SENTINEL_COMPLIANCE_PASSWORD before starting the server."
            if not accounts
            else "Invalid username or password."
        )
        return templates.TemplateResponse(
            request,
            "login.html",
            {
                "error": error,
                "next_url": _safe_next(next),
                "user": current_reviewer(request),
                "ops_configured": bool(os.environ.get("SENTINEL_OPS_PASSWORD")),
                "compliance_configured": bool(os.environ.get("SENTINEL_COMPLIANCE_PASSWORD")),
                "ops_user_hint": os.environ.get("SENTINEL_OPS_USER", "ops-supervisor"),
                "compliance_user_hint": os.environ.get("SENTINEL_COMPLIANCE_USER", "compliance-reviewer"),
                "any_configured": bool(accounts),
            },
            status_code=401,
        )
    session_data = {
        "username": username.strip(),
        "role": acct["role"],
        "display_role": acct["display_role"],
        "csrf_token": secrets.token_urlsafe(24),
        "iat": time.time(),
    }
    resp = RedirectResponse(url=_safe_next(next), status_code=303)
    resp.set_cookie(
        key=COOKIE_NAME,
        value=encode_session(session_data),
        httponly=True,
        samesite="lax",
        max_age=SESSION_TTL_SECONDS,
        path="/",
    )
    return resp


@router.post("/logout")
def logout_submit(request: Request, csrf_token: str = Form("")):
    user = current_reviewer(request)
    if user:
        sent = csrf_token or request.headers.get("X-CSRF-Token", "")
        if not sent or not hmac.compare_digest(sent, user.get("csrf_token", "")):
            raise HTTPException(status_code=403, detail="Invalid or missing CSRF token.")
    resp = RedirectResponse(url="/login", status_code=303)
    resp.delete_cookie(COOKIE_NAME, path="/")
    return resp


@router.get("/api/me")
def api_me(request: Request):
    user = current_reviewer(request)
    if not user:
        return {
            "authenticated": False,
            "username": None,
            "role": None,
            "display_role": None,
            "csrf_token": None,
            "notice": "Local demonstration roles — not production bank SSO.",
        }
    return {
        "authenticated": True,
        "username": user["username"],
        "role": user["role"],
        "display_role": user["display_role"],
        "csrf_token": user["csrf_token"],
        "notice": "Local demonstration roles — not production bank SSO.",
    }
