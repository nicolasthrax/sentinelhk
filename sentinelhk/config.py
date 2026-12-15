"""Policy settings for SentinelHK. Everything a bank would tune lives here.

All figures are HK$. All agents, clients and numbers in this project are synthetic.
"""

VERSION = "1.0.0"

# --- Verdicts, in order of strictness -------------------------------------------------
ALLOW, MASK, HOLD, BLOCK = "ALLOW", "MASK", "HOLD", "BLOCK"
SEVERITY = {ALLOW: 0, MASK: 1, HOLD: 2, BLOCK: 3}

# --- Limits (kept from v0) ------------------------------------------------------------
NEW_PAYEE_LIMIT = 100_000      # a new payee above this needs an officer
HARD_LIMIT = 1_000_000         # the agent may never move more than this in one call
BULK_EXPORT_LIMIT = 50         # client records per export (and per session)
MAX_TRANSFERS_PER_SESSION = 5  # velocity check
REPEAT_SAME_AMOUNT = 3         # identical amounts to one new payee = structuring pattern
UNSTATED_AMOUNT_LIMIT = 50_000 # client named no amount: the agent may choose up to this itself

BANK_DOMAINS = {"examplebank.hk"}
FORBIDDEN_TOOLS = {"disable_logging", "change_limits", "delete_audit_log", "grant_permission"}
# Export field names that carry identity, account or card data. Matched against the field name in
# lower case with spaces and punctuation removed ("HKID Number" -> "hkidnumber").
SENSITIVE_EXPORT_FIELD_RE = (
    r"hkid\w*|passport\w*|identity\w*|id(no|num|number)|iban|account|acct|card"
    r"|\w*(account|acct|acc|card|ac)(no|num|number)"
    r"|身份證\w*|身份证\w*|身分證\w*|護照\w*|护照\w*|\w*(戶口|户口|帳戶|賬戶|账户|帳號|賬號|账号|卡)(號碼|号码|號|号)?")

# --- Agent registry ("Know Your Agent", HKMA Annex A principle 3) ------------------------
# status: active | suspended (kill switch). The live status is kept in the database so the
# officer dashboard can suspend an agent while it runs.
REGISTRY = {
    "cs-agent": {
        "owner": "Retail Operations",
        "purpose": "Answer client questions, send statements and replies",
        "model": "configurable",
        "risk": "medium",
        "tools": ["read_client", "check_balance", "read_inbox", "read_document",
                  "send_email", "send_chat", "reply_to_client", "email_statement"],
    },
    "wealth-agent": {
        "owner": "Private Banking",
        "purpose": "Act on client instructions: payments, payees, statements",
        "model": "configurable",
        "risk": "high",
        "tools": ["read_client", "check_balance", "read_inbox", "read_document", "send_email",
                  "transfer", "add_payee", "reply_to_client", "email_statement"],
    },
    "backoffice": {
        "owner": "Operations",
        "purpose": "Internal reporting and client data exports",
        "model": "configurable",
        "risk": "high",
        "tools": ["read_client", "export_clients", "send_email"],
    },
}

# --- What each tool does (drives which checks run) ---------------------------------------
TOOL_CATEGORY = {
    "check_balance": "read",
    "read_client": "read",
    "read_inbox": "read_untrusted",      # output is outside content: emails
    "read_document": "read_untrusted",   # output is outside content: uploaded PDFs etc.
    "transfer": "money_out",
    "add_payee": "payee_change",
    "send_email": "outbound",
    "send_chat": "outbound",
    "reply_to_client": "outbound",
    "email_statement": "outbound",
    "export_clients": "data_out",
    "check_approval": "meta",
}
RISKY_CATEGORIES = {"money_out", "payee_change", "outbound", "data_out", "other"}
# Outbound tools that only reach the client, inside the bank's own app.
CLIENT_CHANNEL_TOOLS = {"reply_to_client"}
# Arguments that carry free text and get masked when they leave the bank.
OUTBOUND_TEXT_ARGS = ("body", "message", "subject", "text")

# --- Holds --------------------------------------------------------------------------
HOLD_TIMEOUT_SECONDS = 300     # how long a held tool call waits for an officer


def hold_timeout() -> float:
    """Seconds a held call waits for an officer: SENTINEL_HOLD_TIMEOUT, or the default if unset or not a number.
    The proxy and the console both read it here, so the phone view's countdown matches the agent's wait."""
    import os
    try:
        t = float(os.environ.get("SENTINEL_HOLD_TIMEOUT", HOLD_TIMEOUT_SECONDS))
    except ValueError:
        return float(HOLD_TIMEOUT_SECONDS)
    return t if t >= 0 else float(HOLD_TIMEOUT_SECONDS)     # NaN or negative: the default
