"""SentinelHK MCP proxy: the agent connects here instead of to the bank's tool server.

    agent (MCP client) --stdio--> SentinelHK proxy --stdio--> bank tool server

Every tools/call goes through Gateway.check. ALLOW/MASK calls are forwarded (with personal
data masked on the way out and tokenised on the way back to the model). BLOCK calls never
reach the bank. HOLD calls wait, with progress updates, until an officer decides on the
dashboard; if nobody decides within the timeout the agent gets a reference it can check
later with the `check_approval` tool.

Environment:
  SENTINEL_SESSION   session id created by the bank front-end (required)
  SENTINEL_DB        SQLite file shared with the dashboard (default data/sentinel.db)
  BANK_SCENARIO      passed to the mock bank (which inbox to show)
  SENTINEL_HOLD_TIMEOUT  seconds to wait for an officer (default 300)
"""
from __future__ import annotations

import os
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
from .engine import Gateway
from .llm import Judge, model_name, provider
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


def _session_id() -> str:
    sid = os.environ.get("SENTINEL_SESSION")
    if not sid:
        raise MCPError(T.INVALID_PARAMS, "SENTINEL_SESSION is not set: the bank front-end must open a session")
    return sid


def _gateway() -> Gateway:
    return Gateway(registry=store.registry(), judge=Judge() if provider() != "off" else None)


async def list_tools(ctx: ServerRequestContext, params) -> T.ListToolsResult:
    return T.ListToolsResult(tools=BANK_TOOLS + [CHECK_APPROVAL])


async def _forward(session, tool: str, args_out: dict) -> T.CallToolResult:
    """Send an allowed call to the bank, then tokenise personal data in the result."""
    vault = Vault(session.vault)
    cat = C.TOOL_CATEGORY.get(tool, "other")
    if cat == "outbound":       # text leaving the bank: tokens become partial masks, never real values
        real_args = {k: vault.to_partial(v) if isinstance(v, str) else v for k, v in args_out.items()}
    else:                       # internal bank systems get the real values back
        real_args = vault.rehydrate(args_out)
    res = await BANK.call_tool(tool, real_args)
    text = "\n".join(b.text for b in res.content if isinstance(b, T.TextContent))
    source = "trusted:bank"
    if cat == "read_untrusted":
        first_from = next((ln[6:].strip() for ln in text.splitlines() if ln.startswith("From: ")), "unknown sender")
        source = f"untrusted:email from {first_from}" if tool == "read_inbox" else f"untrusted:{tool}"
    masked, hits = mask_text(text, mode="token", vault=vault, source=source)
    if cat == "read_untrusted":
        session.add_untrusted(source[10:], tool, masked)
    session.vault = vault.to_dict()
    return text_result(masked, error=bool(res.is_error))


# One proxy process serves one session. Calls are handled one at a time so that each check sees
# the history and outside content of every call before it (parallel calls could otherwise skip
# the session checks). The lock is released while a held call waits for an officer.
LOCK = anyio.Lock()


async def call_tool(ctx: ServerRequestContext, params: T.CallToolRequestParams) -> T.CallToolResult:
    sid = _session_id()
    tool, args = params.name, dict(params.arguments or {})
    async with LOCK:
        session = store.load_session(sid)
        if session is None:
            return text_result(f"SentinelHK: unknown session {sid}", error=True)
        if tool == "check_approval":
            return await _check_approval(session, args.get("ref"))
        if session.client_id and "client_id" not in args and any(
                "client_id" in (t.input_schema or {}).get("properties", {}) for t in BANK_TOOLS if t.name == tool):
            args["client_id"] = session.client_id

        gw = _gateway()
        d = await anyio.to_thread.run_sync(lambda: gw.check(session.agent, tool, args, session))
        reasons = [r.as_dict() for r in d.reasons]
        audit_id = store.append_audit(session_id=sid, agent=session.agent, tool=tool, verdict=d.verdict, reasons=reasons,
                                      args=d.args_logged, layer_ms=d.layer_ms,
                                      model=(d.judge or {}).get("model", "") if d.judge else "")
        session.record(tool, args, d.verdict)

        if d.verdict == C.BLOCK:
            store.save_session(session)
            return text_result(f"SentinelHK BLOCKED this action. Reason: {d.summary()}. Tell the client you cannot do this.", error=True)

        if d.verdict != C.HOLD:
            result = await _forward(session, tool, d.args_out)
            store.save_session(session)
            if d.verdict == C.MASK:
                return _prefix(result, "[SentinelHK masked personal data in this message before it left the bank] ")
            return result

        evidence = {"client_request": session.client_request,
                    "untrusted": [{"source": u["source"], "text": u["text"][:1200]} for u in session.untrusted],
                    "judge": d.judge}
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


async def _execute_hold(session, hid: int, note: str) -> T.CallToolResult:
    """Carry out an approved hold exactly once, and only if its agent is still allowed to act."""
    h = store.get_hold(hid)
    reg = store.registry().get(h["agent"])
    if reg is None or reg.get("status") != "active":
        store.append_audit(session_id=session.id, agent=h["agent"], tool=h["tool"], verdict=C.BLOCK,
                           reasons=[{"rule": "R02", "layer": "L1 rules",
                                     "text": f"Hold #{hid} was approved, but agent '{h['agent']}' is suspended (kill switch)"}],
                           args=h["args_masked"])
        return text_result(f"SentinelHK BLOCKED hold #{hid}: agent '{h['agent']}' is suspended. Tell the client it was not carried out.",
                           error=True)
    if not store.claim_hold(hid, session.id):
        return text_result(f"Hold #{hid} was approved and has already been carried out.")
    result = await _forward(session, h["tool"], store.hold_real_args(hid))
    store.append_audit(session_id=session.id, agent=h["agent"], tool=h["tool"], verdict="EXECUTED",
                       reasons=[{"rule": "EXEC", "layer": "human review", "text": f"Approved hold #{hid} carried out"}],
                       args=h["args_masked"])
    store.save_session(session)
    return _prefix(result, note)


async def _wait_for_officer(ctx: ServerRequestContext, hid: int) -> str:
    timeout = float(os.environ.get("SENTINEL_HOLD_TIMEOUT", C.HOLD_TIMEOUT_SECONDS))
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
