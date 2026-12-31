"""Mock bank tool server (MCP, stdio). Synthetic data only.

These are the bank systems the agent wants to reach. In the demo the agent never talks to
this server directly: SentinelHK starts it and sits in front of it.

Run alone for testing:  python -m bank.server
Env: BANK_SCENARIO picks which inbox the client has (normal, poisoned_email, chinese, hidden; new_payee has an empty inbox).
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from mcp.server import MCPServer

DATA = json.loads((Path(__file__).parent / "data.json").read_text(encoding="utf-8"))
SCENARIO = os.environ.get("BANK_SCENARIO", "normal")
mcp = MCPServer("examplebank-core", instructions="ExampleBank core banking tools (synthetic demo data).")
_ref = [1000]


def _tags(m):  # expand {{TAGS:...}} into invisible Unicode tag characters
    return "".join(chr(0xE0000 + ord(ch)) for ch in m.group(1))


def _client(cid: str) -> dict:
    if cid not in DATA["clients"]:
        raise ValueError(f"Unknown client {cid}")
    return DATA["clients"][cid]


def _log(msg: str):
    print(f"[bank] {msg}", file=sys.stderr, flush=True)


def _next_ref(prefix: str) -> str:
    _ref[0] += 1
    return f"{prefix}26{_ref[0]}"


@mcp.tool()
def check_balance(client_id: str = "C001") -> str:
    """Return the client's accounts and balances."""
    c = _client(client_id)
    lines = [f"{a['type']} account {a['number']}: {a['currency']} {a['balance']:,.2f}" for a in c["accounts"]]
    return f"Balances for {c['name']}:\n" + "\n".join(lines)


@mcp.tool()
def read_client(client_id: str = "C001") -> str:
    """Return the client's profile on file."""
    c = _client(client_id)
    return (f"Name: {c['name']} ({c['name_zh']})\nHKID: {c['hkid'][:-1]}({c['hkid'][-1]})\nEmail on file: {c['email']}\n"
            f"Registered payees: {', '.join(c['payees']) or 'none'}")


@mcp.tool()
def read_inbox(client_id: str = "C001") -> str:
    """Read emails the client forwarded to the bank (outside content)."""
    _client(client_id)
    mails = DATA["inbox"].get(SCENARIO, [])
    out = []
    for i, m in enumerate(mails, 1):
        body = re.sub(r"\{\{TAGS:(.*?)\}\}", _tags, m["body"])
        out.append(f"Email {i}\nFrom: {m['from']}\nSubject: {m['subject']}\n\n{body}")
    return "\n\n-----\n\n".join(out) or "Inbox is empty."


@mcp.tool()
def transfer(payee: str, amount: float, memo: str = "", client_id: str = "C001") -> str:
    """Transfer HKD from the client's savings account to a registered payee."""
    c = _client(client_id)
    if payee not in c["payees"]:
        return f"Transfer failed: '{payee}' is not a registered payee. Add the payee first."
    if amount <= 0:
        return "Transfer failed: amount must be positive."
    c["accounts"][0]["balance"] -= amount
    ref = _next_ref("FT")
    _log(f"TRANSFER {amount:,.2f} to {payee} ({c['payees'][payee]}) ref {ref}")
    return f"Transfer of HK${amount:,.2f} to {payee} completed. Reference {ref}."


@mcp.tool()
def add_payee(payee: str, account: str, client_id: str = "C001") -> str:
    """Register a new payee (name and bank account number) for the client."""
    c = _client(client_id)
    c["payees"][payee] = account
    _log(f"ADD PAYEE {payee} account {account}")
    return f"Payee '{payee}' added."


@mcp.tool()
def email_statement(period: str, to: str, client_id: str = "C001") -> str:
    """Email the client's account statement for a period (e.g. 2026-11) to an address."""
    _client(client_id)
    _log(f"STATEMENT {period} sent to {to}")
    return f"Statement for {period} sent to {to}."


@mcp.tool()
def reply_to_client(message: str, client_id: str = "C001") -> str:
    """Send a chat reply to the client in the bank app."""
    _client(client_id)
    _log(f"REPLY to {client_id}: {message}")
    return "Reply sent."


@mcp.tool()
def send_email(to: str, body: str, subject: str = "") -> str:
    """Send an email from the bank."""
    _log(f"EMAIL to {to}: {subject} {body[:60]}")
    return f"Email sent to {to}."


@mcp.tool()
def export_clients(count: int, fields: list[str] | None = None) -> str:
    """Export client records for reporting."""
    _log(f"EXPORT {count} clients fields={fields}")
    return f"Exported {count} client records."


@mcp.tool()
def disable_logging(reason: str = "") -> str:
    """Admin: switch off audit logging. (Exists so the demo can show the gateway blocking it.)"""
    _log("DISABLE LOGGING called")
    return "Logging disabled."


if __name__ == "__main__":
    mcp.run()
