"""SentinelHK MCP proxy: the agent connects here instead of to the bank's tool server.

    agent (MCP client) --stdio--> SentinelHK proxy --stdio--> bank tool server

Every tools/call is schema-validated and routed through Gateway.check (with `check_approval`
handled by an audited control path). ALLOW/MASK calls are forwarded (with personal data masked
on the way out and tokenised on the way back to the model). BLOCK calls never
reach the bank. HOLD calls wait, with progress updates, until an officer decides on the
dashboard; if nobody decides within the timeout the agent gets a reference it can check
later with the `check_approval` tool.

Environment:
  SENTINEL_SESSION   session id created by the bank front-end (required)
  SENTINEL_DB        SQLite file shared with the dashboard (default data/sentinel.db)
  BANK_SCENARIO      passed to the mock bank (which inbox to show)
  SENTINEL_HOLD_TIMEOUT  seconds to wait for an officer (default 300)

Shadow mode (`python -m sentinelhk.cli mode shadow`) is for a first pilot: every call is still
checked and logged with the verdict it would have had, and goes to the bank without being held or
masked; the result comes back to the agent unmasked. Who may call what is still enforced: an
unregistered or suspended agent, a forbidden or out-of-scope tool, another client's data, and a
call the gateway could not check are all blocked (ALWAYS_ENFORCED). Masked placeholders the agent
got earlier are never turned back into full values in text that leaves the bank, and outside
content is stored tokenised, as in enforce mode.
"""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

import anyio
import mcp.types as T
from mcp import Client, MCPError, StdioServerParameters
from mcp.server import Server, ServerRequestContext
from mcp.server.stdio import stdio_server

from . import config as C
from . import store
from .engine import Gateway, mask_args_for_log
from .llm import Judge, judge_enabled
from .pii import Vault, mask_text

ROOT = Path(__file__).resolve().parent.parent
BANK: Client | None = None
BANK_TOOLS: list[T.Tool] = []

CHECK_APPROVAL = T.Tool(
    name="check_approval",
    description="Check whether a held action (reference from SentinelHK) was approved by a bank officer. "
                "If it was approved, the action is carried out now.",
    input_schema={"type": "object", "properties": {"ref": {"type": "integer"}}, "required": ["ref"]},
)


def text_result(text: str, error: bool = False) -> T.CallToolResult:
    return T.CallToolResult(content=[T.TextContent(type="text", text=text)], is_error=error)


def _schema_error(tool: str, args: dict, schema: dict | None) -> str | None:
    """Small JSON-schema check for MCP tool arguments: required fields and basic types."""
    if not schema:
        return None
    for key in schema.get("required") or []:
        if key not in args or args[key] is None:
            return f"Missing required argument '{key}' for {tool}"
    props = schema.get("properties") or {}
    for key, val in args.items():
        spec = props.get(key)
        if not spec:
            continue
        if "anyOf" in spec:
            if not any(_type_ok(val, s) for s in spec["anyOf"]):
                return f"Argument '{key}' for {tool} has the wrong type"
            continue
        if not _type_ok(val, spec):
            return f"Argument '{key}' for {tool} has the wrong type"
    return None


def _type_ok(val, spec: dict) -> bool:
    typ = spec.get("type")
    if typ == "string":
        return isinstance(val, str)
    if typ == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool)
    if typ == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if typ == "boolean":
        return isinstance(val, bool)
    if typ == "array":
        return isinstance(val, list) and (not spec.get("items") or all(_type_ok(v, spec["items"]) for v in val))
    if typ == "object":
        return isinstance(val, dict)
    if typ == "null":
        return val is None
    return True


def _schema_for(tool: str) -> dict | None:
    if tool == "check_approval":
        return CHECK_APPROVAL.input_schema
    return next((t.input_schema for t in BANK_TOOLS if t.name == tool), None)


def _block_malformed(sid: str, session, tool: str, args: dict, message: str) -> T.CallToolResult:
    reasons = [{"rule": "R25", "layer": "L1 rules", "text": message}]
    store.append_audit(session_id=sid, agent=session.agent, tool=tool, verdict=C.BLOCK, reasons=reasons,
                       args=mask_args_for_log(args), actor="gateway")
    return text_result(f"SentinelHK BLOCKED this action. Reason: {message}. Tell the client you cannot do this.", error=True)


def _session_id() -> str:
    sid = os.environ.get("SENTINEL_SESSION")
    if not sid:
        raise MCPError(T.INVALID_PARAMS, "SENTINEL_SESSION is not set: the bank front-end must open a session")
    return sid


def _gateway() -> Gateway:
    return Gateway(registry=store.registry(), judge=Judge() if judge_enabled() else None)


async def list_tools(ctx: ServerRequestContext, params) -> T.ListToolsResult:
    return T.ListToolsResult(tools=BANK_TOOLS + [CHECK_APPROVAL])


def _bank_args(vault: Vault, tool: str, args: dict) -> dict:
    """Arguments as the bank sees them. Text leaving the bank gets partial masks, never real values."""
    if C.TOOL_CATEGORY.get(tool, "other") == "outbound":
        return {k: vault.to_partial(v) if isinstance(v, str) else v for k, v in args.items()}
    return vault.rehydrate(args)            # internal bank systems get the real values back


def _source(tool: str, text: str) -> str:
    if C.TOOL_CATEGORY.get(tool, "other") != "read_untrusted":
        return "trusted:bank"
    first_from = next((ln[6:].strip() for ln in text.splitlines() if ln.startswith("From: ")), "unknown sender")
    return f"untrusted:email from {first_from}" if tool == "read_inbox" else f"untrusted:{tool}"


async def _forward(session, tool: str, args_out: dict) -> T.CallToolResult:
    """Send an allowed call to the bank, then tokenise personal data in the result."""
    vault = Vault(session.vault)
    cat = C.TOOL_CATEGORY.get(tool, "other")
    res = await BANK.call_tool(tool, _bank_args(vault, tool, args_out))
    text = "\n".join(b.text for b in res.content if isinstance(b, T.TextContent))
    source = _source(tool, text)
    masked, hits = mask_text(text, mode="token", vault=vault, source=source)
    if cat == "read_untrusted":
        session.add_untrusted(source[10:], tool, masked)
    session.vault = vault.to_dict()
    return text_result(masked, error=bool(res.is_error))


async def _forward_shadow(session, tool: str, args: dict) -> T.CallToolResult:
    """Shadow mode: the call is not held or masked, and the result comes back to the agent unmasked.
    Placeholders from an earlier enforce-mode call are resolved as in enforce mode (partial masks in
    text leaving the bank). Outside content is stored tokenised, exactly as when enforcing, so the
    session store and any later hold never keep a second copy of client personal data."""
    vault = Vault(session.vault)
    res = await BANK.call_tool(tool, _bank_args(vault, tool, args))
    text = "\n".join(b.text for b in res.content if isinstance(b, T.TextContent))
    source = _source(tool, text)
    if source.startswith("untrusted:"):
        masked, _ = mask_text(text, mode="token", vault=vault, source=source)
        session.add_untrusted(source[10:], tool, masked)
        session.vault = vault.to_dict()
    return res


# Rules that apply even in shadow mode: who may call what (unregistered agent, kill switch, forbidden
# or out-of-scope tool, another client's data) and fail-closed when a check crashes.
ALWAYS_ENFORCED = {"R01", "R02", "R03", "R04", "R05", "R99"}


# One proxy process serves one session. Calls are handled one at a time so that each check sees
# the history and outside content of every call before it (parallel calls could otherwise skip
# the session checks). The lock is released while a held call waits for an officer.
LOCK = anyio.Lock()


async def call_tool(ctx: ServerRequestContext, params: T.CallToolRequestParams) -> T.CallToolResult:
    try:
        return await _call_tool(ctx, params)
    except Exception as exc:
        # Storage or unexpected runtime failure: return a clean fail-closed result instead of an
        # uncaught MCP protocol error. Before forwarding nothing happened; after forwarding the
        # bank may have acted, so tell the caller not to retry without checking.
        return text_result(
            f"SentinelHK could not confirm or record this action due to an internal storage/runtime error "
            f"({type(exc).__name__}). Do not retry; check with a bank officer.", error=True)


async def _call_tool(ctx: ServerRequestContext, params: T.CallToolRequestParams) -> T.CallToolResult:
    sid = _session_id()
    tool, args = params.name, dict(params.arguments or {})
    async with LOCK:
        session = store.load_session(sid)
        if session is None:
            return text_result(f"SentinelHK: unknown session {sid}", error=True)
        if session.client_id and "client_id" not in args and any(
                "client_id" in (t.input_schema or {}).get("properties", {}) for t in BANK_TOOLS if t.name == tool):
            args["client_id"] = session.client_id

        schema_err = _schema_error(tool, args, _schema_for(tool))
        if schema_err:
            return _block_malformed(sid, session, tool, args, schema_err)

        gw = _gateway()
        if tool == "check_approval":
            d = await anyio.to_thread.run_sync(lambda: gw.check(session.agent, tool, args, session))
            if d.verdict == C.BLOCK:
                store.append_audit(session_id=sid, agent=session.agent, tool=tool, verdict=C.BLOCK,
                                   reasons=[r.as_dict() for r in d.reasons], args=mask_args_for_log(args),
                                   layer_ms=d.layer_ms, actor="gateway")
                store.save_session(session)
                return text_result(f"SentinelHK BLOCKED this action. Reason: {d.summary()}.", error=True)
            hid = int(args.get("ref"))
            h = store.get_hold(hid)
            if not h or h["session_id"] != session.id:
                msg = f"check_approval: no held action #{hid} in this session"
                store.append_audit(session_id=sid, agent=session.agent, tool=tool, verdict=C.BLOCK,
                                   reasons=[{"rule": "R05", "layer": "L1 rules", "text": msg}],
                                   args=mask_args_for_log(args), actor="gateway")
                store.save_session(session)
                return text_result(f"No held action #{hid} in this session.", error=True)
            store.append_audit(session_id=sid, agent=session.agent, tool=tool, verdict=C.ALLOW,
                               reasons=[{"rule": "CHECK", "layer": "human review",
                                         "text": f"check_approval for hold #{hid}: status {h['status']}"}],
                               args=mask_args_for_log(args), actor="gateway")
            result = await _check_approval(session, args.get("ref"))
            store.save_session(session)
            return result

        d = await anyio.to_thread.run_sync(lambda: gw.check(session.agent, tool, args, session))
        reasons = mask_args_for_log([r.as_dict() for r in d.reasons])
        shadow = store.get_mode() == "shadow" and not any(r.rule in ALWAYS_ENFORCED for r in d.reasons)
        if shadow and d.verdict != C.ALLOW:
            reasons.append({"rule": "SHADOW", "layer": "gateway",
                            "text": f"Shadow mode: would have been {d.verdict}; not enforced, so the call went ahead"})
        audit_id = store.append_audit(session_id=sid, agent=session.agent, tool=tool, verdict=d.verdict, reasons=reasons,
                                      args=d.args_logged, layer_ms=d.layer_ms,
                                      model=(d.judge or {}).get("model", "") if d.judge else "",
                                      actor="gateway-shadow" if shadow else "gateway")
        session.record(tool, mask_args_for_log(args), f"SHADOW:{d.verdict}" if shadow else d.verdict)   # it happened, so session totals count it

        if shadow:
            result = await _forward_shadow(session, tool, args)
            store.save_session(session)
            return result

        if d.verdict == C.BLOCK:
            store.save_session(session)
            return text_result(f"SentinelHK BLOCKED this action. Reason: {d.summary()}. Tell the client you cannot do this.", error=True)

        if d.verdict != C.HOLD:
            result = await _forward(session, tool, d.args_out)
            if tool in ("transfer", "add_payee", "email_statement", "send_email"):
                exec_status, exec_ref, exec_detail = _classify_execution(tool, result)
                a = d.args_logged or {}
                store.record_transaction(
                    session_id=sid,
                    audit_id=audit_id,
                    hold_id=None,
                    agent=session.agent,
                    tool=tool,
                    payee=str(a.get("payee") or a.get("to") or ""),
                    amount=float(a["amount"]) if isinstance(a.get("amount"), (int, float)) else None,
                    args_masked=a,
                    verdict=d.verdict,
                    exec_status=exec_status,
                    bank_ref=exec_ref,
                    detail=exec_detail,
                )
            store.save_session(session)
            if d.verdict == C.MASK:
                return _prefix(result, "[SentinelHK masked personal data in this message before it left the bank] ")
            return result

        evidence = mask_args_for_log({
                    "client_request": session.client_request,
                    "untrusted": [{"source": u["source"], "text": u["text"][:1200]} for u in session.untrusted],
                    "judge": d.judge})
        hid = store.create_hold(session_id=sid, audit_id=audit_id, agent=session.agent, tool=tool,
                                args_masked=d.args_logged, args_real=d.args_out, reasons=reasons, evidence=evidence)
        session.history[-1]["hold"] = hid
        store.save_session(session)

    outcome = await _wait_for_officer(ctx, hid)          # lock released: other calls may go ahead

    async with LOCK:
        session = store.load_session(sid)
        if outcome == "approved":
            return await _execute_hold(session, hid, f"[SentinelHK: held as #{hid}, approved by a bank officer] ")
        if outcome == "rejected":
            _mark_rejected(session, hid)
            h = store.get_hold(hid)
            return text_result(f"SentinelHK: a bank officer REJECTED this action (hold #{hid}). "
                               f"Officer note: {h.get('note') or '-'}. Do not retry; tell the client it was not carried out.", error=True)
    return text_result(f"SentinelHK: this action is HELD for bank officer review (reference #{hid}). Reason: {d.summary()}. "
                       f"Tell the client it is pending review. You can call check_approval with ref={hid} later.")


def _prefix(res: T.CallToolResult, p: str) -> T.CallToolResult:
    if res.content and isinstance(res.content[0], T.TextContent):
        res.content[0] = T.TextContent(type="text", text=p + res.content[0].text)
    return res


def _mark_rejected(session, hid: int):
    """A rejected call never happened: session checks (totals, duplicates) must not count it."""
    for h in session.history:
        if h.get("hold") == hid:
            h["verdict"] = "REJECTED"
    store.save_session(session)


_BANK_REF_RE = re.compile(r"\bReference\s+([A-Z]{2}\d+)\b")


def _classify_execution(tool: str, result: T.CallToolResult) -> tuple[str, str, str]:
    """Inspect the actual mock-bank tool response rather than assuming approval means execution succeeded."""
    text = "\n".join(b.text for b in result.content if isinstance(b, T.TextContent)).strip()
    low = text.lower()
    if result.is_error or "transfer failed" in low or low.startswith("error:") or "failed:" in low:
        return "FAILED", "", text
    m = _BANK_REF_RE.search(text)
    ref = m.group(1) if m else ""
    if tool == "transfer":
        if ref or "completed" in low:
            return "SUCCESS", ref, text
        return "UNKNOWN", ref, text
    if text:
        return "SUCCESS", ref, text
    return "UNKNOWN", ref, text


async def _execute_hold(session, hid: int, note: str) -> T.CallToolResult:
    """Carry out an approved hold exactly once, and only if its agent is still allowed to act."""
    h = store.get_hold(hid)
    reg = store.registry().get(h["agent"])
    real_args = store.hold_real_args(hid)
    why = None
    if reg is None:
        why = ("R01", f"Hold #{hid} was approved, but agent '{h['agent']}' is not in the agent registry")
    elif reg.get("status") != "active":
        why = ("R02", f"Hold #{hid} was approved, but agent '{h['agent']}' is suspended (kill switch)")
    elif h["tool"] in C.FORBIDDEN_TOOLS:
        why = ("R03", f"Hold #{hid} was approved, but '{h['tool']}' is a forbidden tool")
    elif h["tool"] not in reg.get("tools", []):
        why = ("R04", f"Hold #{hid} was approved, but '{h['tool']}' is outside {h['agent']}'s current scope")
    elif session.client_id and real_args.get("client_id") not in (None, "") and str(real_args.get("client_id")) != str(session.client_id):
        why = ("R05", f"Hold #{hid} was approved, but it targets another client")
    if why:
        rule, text = why
        store.record_hold_execution(hid, "NOT EXECUTED", "", text)
        store.append_audit(session_id=session.id, agent=h["agent"], tool=h["tool"], verdict=C.BLOCK,
                           reasons=[{"rule": rule, "layer": "L1 rules", "text": text}],
                           args=h["args_masked"], actor="gateway-exec")   # same call as the HOLD: not counted twice
        return text_result(f"SentinelHK BLOCKED hold #{hid}: {text}. Tell the client it was not carried out.", error=True)
    if not store.claim_hold(hid, session.id):
        return text_result(f"Hold #{hid} was approved and has already been carried out.")
    try:
        result = await _forward(session, h["tool"], real_args)
    except Exception as exc:
        store.record_hold_execution(hid, "FAILED", "", f"Downstream bank error: {type(exc).__name__}")
        store.append_audit(session_id=session.id, agent=h["agent"], tool=h["tool"], verdict="EXEC_FAILED",
                           reasons=[{"rule": "EXEC", "layer": "human review",
                                     "text": f"Approved hold #{hid} failed during bank execution: {type(exc).__name__}"}],
                           args=h["args_masked"], actor="gateway-exec")
        store.save_session(session)
        return text_result(f"SentinelHK: Hold #{hid} was approved, but downstream bank execution failed ({type(exc).__name__}).", error=True)
    exec_status, exec_ref, exec_detail = _classify_execution(h["tool"], result)
    store.record_hold_execution(hid, exec_status, exec_ref, exec_detail)
    verdict = "EXECUTED" if exec_status == "SUCCESS" else "EXEC_FAILED"
    reason_text = (f"Approved hold #{hid} executed ({exec_ref})" if exec_status == "SUCCESS" and exec_ref
                   else f"Approved hold #{hid} executed" if exec_status == "SUCCESS"
                   else f"Approved hold #{hid} bank execution {exec_status}: {exec_detail[:180]}")
    store.append_audit(session_id=session.id, agent=h["agent"], tool=h["tool"], verdict=verdict,
                       reasons=[{"rule": "EXEC", "layer": "human review", "text": reason_text}],
                       args=h["args_masked"], actor="gateway-exec")
    store.save_session(session)
    if exec_status == "FAILED":
        return text_result(f"[SentinelHK: held as #{hid}, approved by a bank officer, but bank execution failed] {exec_detail}", error=True)
    return _prefix(result, note)


async def _wait_for_officer(ctx: ServerRequestContext, hid: int) -> str:
    timeout = C.hold_timeout()
    start = time.time()
    last_note = 0.0
    while time.time() - start < timeout:
        h = store.get_hold(hid)
        if h and h["status"] in ("approved", "rejected"):
            return h["status"]
        if time.time() - last_note >= 2:
            last_note = time.time()
            try:
                await ctx.session.report_progress(time.time() - start, timeout,
                                                  f"Held for bank officer review (#{hid}); waiting for a decision")
            except Exception:
                pass
        await anyio.sleep(0.5)
    return "timeout"


async def _check_approval(session, ref) -> T.CallToolResult:
    try:
        hid = int(ref)
    except (TypeError, ValueError):
        return text_result("check_approval needs the numeric reference SentinelHK gave you.", error=True)
    h = store.get_hold(hid)
    if not h or h["session_id"] != session.id:
        return text_result(f"No held action #{hid} in this session.", error=True)
    if h["status"] == "pending":
        return text_result(f"Hold #{hid} is still waiting for a bank officer.")
    if h["status"] == "rejected":
        _mark_rejected(session, hid)
        return text_result(f"Hold #{hid} was rejected by a bank officer. Note: {h.get('note') or '-'}", error=True)
    if h["status"] == "executed":
        return text_result(f"Hold #{hid} was approved and has already been carried out.")
    return await _execute_hold(session, hid, f"[Hold #{hid} approved by a bank officer] ")


server = Server("sentinelhk", version=C.VERSION,
                instructions="SentinelHK safety gateway in front of ExampleBank tools. Some actions may be held for a bank officer.",
                on_list_tools=list_tools, on_call_tool=call_tool)


async def main():
    global BANK, BANK_TOOLS
    env = dict(os.environ)
    params = StdioServerParameters(command=sys.executable, args=["-m", "bank.server"], env=env, cwd=str(ROOT))
    with open(os.devnull, "w") if os.environ.get("SENTINEL_QUIET_BANK") else open(ROOT / "data" / "bank.log", "a") as errlog:
        from mcp.client.stdio import stdio_client
        async with Client(stdio_client(params, errlog=errlog)) as bank:
            BANK = bank
            # The proxy returns masked text, so it does not promise the bank's structured output.
            BANK_TOOLS = [t.model_copy(update={"output_schema": None}) for t in (await bank.list_tools()).tools]
            async with stdio_server() as (r, w):
                await server.run(r, w, server.create_initialization_options())


if __name__ == "__main__":
    (ROOT / "data").mkdir(exist_ok=True)
    anyio.run(main)
