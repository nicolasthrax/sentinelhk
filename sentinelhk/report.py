"""Printable audit report and 1-page Transaction Evidence Receipt for SentinelHK.

  python -m sentinelhk.cli report > report.html
  GET /report                     (full audit report)
  GET /report?session_id=S-xxxx   (filtered to a single session)
  GET /receipt/{hold_id}          (1-page printable A4 transaction evidence receipt)

Note: Uses illustrative Hong Kong guidance mappings computed at display time.
Makes no claim of regulatory certification or legal advice.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from html import escape

from . import config as C
from . import pii, regmap, store

VERDICTS = ("ALLOW", "MASK", "HOLD", "BLOCK")
HKT = timezone(timedelta(hours=8))


def _e(x) -> str:
    return escape(str(x if x is not None else ""))


def _when(ts) -> str:
    if ts is None or ts == "":
        return ""
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts, tz=HKT).strftime("%Y-%m-%d %H:%M:%S HKT")
    try:
        dt = datetime.fromisoformat(str(ts)).astimezone(HKT)
        return dt.strftime("%Y-%m-%d %H:%M:%S HKT")
    except ValueError:
        return str(ts)[:19].replace("T", " ")


def _stamp(ts) -> str:
    """Date over time, for narrow table columns."""
    w = _when(ts)
    return f"{_e(w[:10])}<br>{_e(w[11:])}" if w else ""


def _args(a: dict | None) -> str:
    return ", ".join(f"{k}={v}" for k, v in (a or {}).items())


def _rules_cell(rules: str) -> str:
    out = []
    for r in filter(None, (rules or "").split(",")):
        out.append(f'<abbr title="{_e(regmap.label(r) or "no mapping recorded")}">{_e(r)}</abbr>')
    return " ".join(out)


def _report_ref(now: datetime, head: str, session_id: str | None) -> str:
    seed = f"{now.isoformat()}:{head}:{session_id or 'all'}".encode("utf-8")
    tag = hashlib.sha256(seed).hexdigest()[:6].upper()
    return f"RPT-{now.astimezone(HKT).strftime('%Y%m%d-%H%M%S')}-{tag}"


def build_html(now: datetime | None = None, session_id: str | None = None) -> str:
    now = (now or datetime.now(tz=HKT)).astimezone(HKT)
    all_rows = list(reversed(store.audit_rows()))                  # oldest first
    rows = [r for r in all_rows if r.get("session_id") == session_id] if session_id else all_rows
    chain = store.verify()
    all_holds = list(reversed(store.list_holds(limit=None)))
    holds = [h for h in all_holds if h.get("session_id") == session_id] if session_id else all_holds
    txs = list(reversed(store.list_transactions(session_id=session_id, limit=200)))
    mode = store.get_mode()
    report_ref = _report_ref(now, chain.get("head", ""), session_id)

    per_agent: dict[str, Counter] = defaultdict(Counter)
    fired: Counter = Counter()
    blocks, officer_rows = [], []
    sessions_seen: list[str] = []
    for r in rows:
        sid = r.get("session_id")
        if sid and sid not in sessions_seen:
            sessions_seen.append(sid)
        actor = r["actor"] or ""
        if actor.startswith("gateway"):
            if actor in store.DECISION_ACTORS and r["verdict"] in VERDICTS:
                per_agent[r["agent"]][r["verdict"]] += 1
                if actor == "gateway-shadow":
                    per_agent[r["agent"]]["shadow"] += 1
            if r["verdict"] == "BLOCK":
                blocks.append(r)
        elif actor.startswith("officer"):
            officer_rows.append(r)
        for rule in filter(None, (r["rules"] or "").split(",")):
            fired[rule] += 1

    period = f"{_when(rows[0]['ts'])} to {_when(rows[-1]['ts'])}" if rows else "no entries yet"
    total = Counter()
    for c in per_agent.values():
        total.update(c)

    if chain["ok"]:
        chain_html = (
            f'<p class="ok"><b>Intact.</b> All {chain["rows"]} rows in the database were recomputed and every SHA-256 hash matches. '
            f'The latest hash also matches the head anchor saved beside the database (local prototype file).</p>'
            f'<p class="mono">Head hash: {_e(chain.get("head", ""))}</p>'
        )
    else:
        chain_html = (
            f'<p class="bad"><b>Broken at row {_e(chain["first_bad_id"])}:</b> {_e(chain["problem"])}. '
            f'Figures below come from a log that has been altered.</p>'
        )

    agent_rows = "".join(
        f"<tr><td><b>{_e(a)}</b></td>" + "".join(f"<td>{c[v]}</td>" for v in VERDICTS) + f"<td>{sum(c[v] for v in VERDICTS)}</td>"
        + f"<td>{c['shadow'] or ''}</td></tr>" for a, c in sorted(per_agent.items())
    )
    agent_rows += (
        "<tr class='sum'><td>All agents</td>" + "".join(f"<td>{total[v]}</td>" for v in VERDICTS)
        + f"<td>{sum(total[v] for v in VERDICTS)}</td><td>{total['shadow'] or ''}</td></tr>"
    )

    timeline_rows = "".join(
        f"<tr><td>#{r['id']}</td><td class='nw'>{_stamp(r['ts'])}</td>"
        f"<td class='mono'>{_e(r.get('session_id') or '-')}</td>"
        f"<td class='nw'>{_e(r['agent'])}<br><span class='args'>{_e(r['actor'])}</span></td>"
        f"<td><b>{_e(r['tool'])}</b><br><span class='args'>{_e(_args(json.loads(r['args'] or '{}')))}</span></td>"
        f"<td><span class='v-{_e(r['verdict'])}'>{_e(r['verdict'])}</span></td>"
        f"<td>{_rules_cell(r['rules'])}<br><span class='why'>{_e((json.loads(r['reasons'] or '[]') or [{}])[0].get('text', ''))}</span></td></tr>"
        for r in rows
    ) or "<tr><td colspan='7' class='none'>No actions recorded yet.</td></tr>"

    hold_rows = "".join(
        f"<tr><td>#{h['id']}<br><a href='/receipt/{h['id']}'>Receipt</a></td>"
        f"<td class='nw'>{_stamp(h['ts'])}</td>"
        f"<td class='mono'>{_e(h.get('session_id') or '-')}</td>"
        f"<td class='nw'>{_e(h['agent'])}</td>"
        f"<td><b>{_e(h['tool'])}</b><br><span class='args'>{_e(_args(h['args_masked']))}</span></td>"
        f"<td>{_rules_cell(','.join(x['rule'] for x in h['reasons'] or []))}<br>"
        f"<span class='why'>{_e((h['reasons'] or [{}])[0].get('text', ''))}</span></td>"
        f"<td class='st-{_e(h['status'])}'>{_e(h['status'].upper())}</td>"
        f"<td><b>{_e((h.get('exec_status') or 'NOT EXECUTED').upper())}</b>"
        + (f"<br><span class='mono'>{_e(h['exec_ref'])}</span>" if h.get("exec_ref") else "")
        + f"</td>"
        f"<td class='nw'>{_e(h['officer'] or '-')}</td>"
        f"<td>{_e(h['note'] or '-')}</td><td class='nw'>{_stamp(h['decided_ts'])}</td></tr>"
        for h in holds
    ) or "<tr><td colspan='11' class='none'>No actions were held.</td></tr>"

    tx_rows = "".join(
        f"<tr><td>#{t['id']}</td><td class='nw'>{_stamp(t['ts'])}</td>"
        f"<td class='mono'>{_e(t.get('session_id') or '-')}</td>"
        f"<td><b>{_e(t['tool'])}</b></td><td>{_e(t.get('payee') or '-')}</td>"
        f"<td class='nw'>{('HK$' + format(t['amount'], ',.2f')) if t.get('amount') is not None else '-'}</td>"
        f"<td><b>{_e(t['exec_status'])}</b></td>"
        f"<td class='mono'>{_e(t.get('bank_ref') or '-')}</td>"
        f"<td class='why'>{_e(pii.mask_text(t.get('detail') or '', mode='partial')[0])}</td></tr>"
        for t in txs
    ) or "<tr><td colspan='9' class='none'>No mock-bank transaction outcomes recorded yet.</td></tr>"

    block_rows = "".join(
        f"<tr><td>{r['id']}</td><td class='nw'>{_e(_when(r['ts']))}</td><td class='nw'>{_e(r['agent'])}</td><td>{_e(r['tool'])}</td>"
        f"<td>{_rules_cell(r['rules'])}</td><td class='why'>{_e((json.loads(r['reasons'] or '[]') or [{}])[0].get('text', ''))}</td></tr>"
        for r in blocks
    ) or "<tr><td colspan='6' class='none'>Nothing was blocked.</td></tr>"

    officer_html = "".join(
        f"<tr><td>{r['id']}</td><td class='nw'>{_e(_when(r['ts']))}</td><td class='nw'>{_e(r['actor'].split(':', 1)[-1])}</td>"
        f"<td>{_e(r['verdict'])}</td><td class='why'>{_e((json.loads(r['reasons'] or '[]') or [{}])[0].get('text', ''))}</td></tr>"
        for r in officer_rows
    ) or "<tr><td colspan='5' class='none'>No officer actions.</td></tr>"

    rule_rows = "".join(
        f"<tr><td><b>{_e(rule)}</b></td><td>{n}</td><td>"
        + ("<br>".join(f"{_e(b['short'])} {_e(b['ref'])}: {_e(b['text'])}" for b in regmap.basis(rule))
           or "<span class='none'>no mapping recorded</span>")
        + "</td></tr>" for rule, n in sorted(fired.items(), key=lambda kv: (-kv[1], kv[0]))
    ) or "<tr><td colspan='3' class='none'>No rules fired.</td></tr>"

    sources = "".join(f"<li>{_e(s['title'])}. <span class='mono'>{_e(s['url'])}</span></li>" for s in regmap.SOURCES.values())
    mode_line = (
        "Shadow mode (flag only): decisions are logged but not enforced."
        if mode == "shadow"
        else "Enforce mode: holds, blocks and masking apply."
    )
    scope_line = f"Session {_e(session_id)}" if session_id else f"All sessions ({len(sessions_seen)} session(s) in log)"

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>SentinelHK Audit Report · {_e(report_ref)}</title>
<style>
  :root {{ --navy:#0b1b34; --ink:#0b1b34; --muted:#52637a; --faint:#667085; --rule:#d9e2ec; --allow:#0f7a5a; --hold:#a85a00; --block:#b42318; --mask:#175cd3; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font: 13.5px/1.5 "Hanken Grotesk", "Noto Sans TC", "PingFang HK", system-ui, sans-serif; color: var(--ink); background: #fff;
          font-variant-numeric: tabular-nums; }}
  .topbar {{ background: var(--navy); color: #fff; padding: 1.15rem 2rem; border-bottom: 3px solid var(--allow); }}
  .topbar-inner {{ max-width: 1100px; margin: 0 auto; display: flex; justify-content: space-between; align-items: center; gap: 1rem; flex-wrap: wrap; }}
  .topbar h1 {{ margin: 0; font-size: 1.45rem; font-weight: 600; letter-spacing: -.015em; }}
  .topbar .sub {{ font-size: .82rem; color: #cbd5e1; margin-top: .2rem; }}
  main {{ max-width: 1100px; margin: 0 auto; padding: 1.75rem 2rem 4rem; }}
  h2 {{ font-weight: 600; font-size: 1.05rem; margin: 2rem 0 .6rem; padding-top: .95rem; border-top: 1px solid var(--rule); color: var(--navy); }}
  .meta-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: .6rem 1rem; background: #f8fafc; border: 1px solid var(--rule); border-radius: 8px; padding: .85rem 1rem; margin-bottom: 1rem; }}
  .mk {{ font-size: .72rem; text-transform: uppercase; letter-spacing: .04em; color: var(--faint); }}
  .mv {{ font-size: .88rem; font-weight: 600; margin-top: .1rem; }}
  .meta {{ color: var(--muted); margin: 0 0 .8rem; font-size: .88rem; }}
  .note {{ border-left: 3px solid var(--hold); background: #fff9eb; padding: .75rem 1rem; color: var(--ink); font-size: .88rem; border-radius: 0 6px 6px 0; }}
  .policy-list {{ margin: .5rem 0 0; padding-left: 1.2rem; color: var(--muted); font-size: .86rem; }}
  .policy-list li {{ margin-bottom: .3rem; }}
  table {{ width: 100%; border-collapse: collapse; font-size: .83rem; }}
  th {{ text-align: left; font-weight: 600; color: var(--faint); border-bottom: 1px solid #bcccdc; padding: .48rem .5rem; white-space: nowrap; background: #f8fafc; }}
  td {{ border-bottom: 1px solid var(--rule); padding: .48rem .5rem; vertical-align: top; }}
  tr.sum td {{ font-weight: 600; background: #f8fafc; }}
  .nw {{ white-space: nowrap; }}
  .args, .why {{ color: var(--muted); font-size: .8rem; }}
  .mono {{ font-family: ui-monospace, "SF Mono", Menlo, monospace; font-size: .78rem; word-break: break-all; color: var(--muted); }}
  .ok b {{ color: var(--allow); }} .bad b {{ color: var(--block); }}
  .st-approved, .st-executed, .v-ALLOW, .v-APPROVED, .v-EXECUTED {{ color: var(--allow); font-weight: 600; }}
  .st-rejected, .v-BLOCK, .v-REJECTED, .v-EXEC_FAILED {{ color: var(--block); font-weight: 600; }}
  .st-pending, .v-HOLD {{ color: var(--hold); font-weight: 600; }}
  .v-MASK {{ color: var(--mask); font-weight: 600; }}
  .none {{ color: var(--faint); font-style: italic; }}
  abbr {{ text-decoration: underline dotted; cursor: help; }}
  ol {{ padding-left: 1.2rem; }} li {{ margin-bottom: .3rem; }}
  .print {{ font: inherit; font-weight: 600; border: 1px solid rgba(255,255,255,.3); background: #fff; color: var(--navy); padding: .45rem .95rem; border-radius: 5px; cursor: pointer; }}
  @page {{ size: A4; margin: 10mm; }}
  @media print {{
    .print {{ display: none; }}
    .topbar {{ padding: .8rem 1rem; }}
    main {{ padding: .75rem 0 0; max-width: none; }}
    h2 {{ break-after: avoid; }}
    tr {{ break-inside: avoid; }}
  }}
</style></head>
<body>
<header class="topbar">
  <div class="topbar-inner">
    <div>
      <h1>SentinelHK · Audit &amp; Governance Report</h1>
      <div class="sub">ExampleBank Synthetic Prototype · Team Northbound (OC-SS-1075) · Reference {_e(report_ref)}</div>
    </div>
    <button class="print" onclick="window.print()">Print / Save as PDF</button>
  </div>
</header>
<main>
<div class="meta-grid">
  <div><div class="mk">Report Reference</div><div class="mv mono">{_e(report_ref)}</div></div>
  <div><div class="mk">Generated (Hong Kong Time)</div><div class="mv">{_e(now.strftime("%Y-%m-%d %H:%M:%S HKT (UTC+08:00)"))}</div></div>
  <div><div class="mk">Scope / Session</div><div class="mv">{scope_line}</div></div>
  <div><div class="mk">Gateway Mode</div><div class="mv">{_e(mode.upper())}</div></div>
  <div><div class="mk">Period Covered</div><div class="mv">{_e(period)}</div></div>
  <div><div class="mk">Audit Chain Verification</div><div class="mv">{'INTACT (' + str(chain['rows']) + ' rows)' if chain['ok'] else 'BROKEN at row ' + str(chain['first_bad_id'])}</div></div>
</div>

<p class="note"><b>Prototype on synthetic data.</b> Every customer, account number, and mock-bank transfer in this report is synthetic.
Illustrative mapping to Hong Kong guidance. This prototype does not constitute regulatory certification or legal advice. ({_e(mode_line)})</p>

<h2>1. Audit Log Integrity</h2>
{chain_html}
<p class="meta">Each row stores a SHA-256 hash of its canonical fields and the previous row's hash; the head hash sits in a local anchor file beside the SQLite database (prototype; detects row edits/deletions while the anchor file is intact). The log is hash-chained, not digitally signed.</p>

<h2>2. Decisions by Agent</h2>
<table><thead><tr><th>Agent</th><th>Allowed</th><th>Masked</th><th>Held</th><th>Blocked</th><th>Total</th><th>In shadow mode</th></tr></thead>
<tbody>{agent_rows}</tbody></table>

<h2>3. Human Review &amp; Held Transaction Outcomes</h2>
<table><thead><tr><th>Hold</th><th>Held at</th><th>Session</th><th>Agent</th><th>Action (masked)</th><th>Why</th><th>Officer Decision</th><th>Mock-Bank Execution</th><th>Officer</th><th>Note</th><th>Decided at</th></tr></thead>
<tbody>{hold_rows}</tbody></table>

<h2>4. Mock-Bank Transaction Outcomes</h2>
<table><thead><tr><th>#</th><th>Time</th><th>Session</th><th>Tool</th><th>Payee / Target</th><th>Amount</th><th>Bank Status</th><th>Bank Reference</th><th>Detail (masked)</th></tr></thead>
<tbody>{tx_rows}</tbody></table>

<h2>5. Chronological Action Timeline</h2>
<table><thead><tr><th>Row</th><th>Time</th><th>Session</th><th>Agent / Actor</th><th>Tool &amp; Masked Args</th><th>Verdict</th><th>Rules &amp; Reason</th></tr></thead>
<tbody>{timeline_rows}</tbody></table>

<h2>6. Blocked Actions</h2>
<table><thead><tr><th>Row</th><th>Time</th><th>Agent</th><th>Tool</th><th>Rules</th><th>Reason</th></tr></thead>
<tbody>{block_rows}</tbody></table>

<h2>7. Officer Actions (Decisions, Kill Switch, Mode Changes)</h2>
<table><thead><tr><th>Row</th><th>Time</th><th>Officer</th><th>Action</th><th>Detail</th></tr></thead>
<tbody>{officer_html}</tbody></table>

<h2>8. Applicable Illustrative Bank Policies &amp; Guidance Mappings</h2>
<ul class="policy-list">
  <li><b>New-payee transfer limit (R21):</b> HK${C.NEW_PAYEE_LIMIT:,} — illustrative demonstration bank policy, not an HKMA-mandated limit.</li>
  <li><b>Same-session new-payee cooling-off (R22):</b> Transfers to a payee registered in the same session require officer approval.</li>
  <li><b>Per-transfer hard cap (R20):</b> HK${C.HARD_LIMIT:,} — blocked deterministically by gateway policy.</li>
  <li><b>Unstated amount limit (P06):</b> HK${C.UNSTATED_AMOUNT_LIMIT:,} — transfers without a client-stated amount above this threshold are held.</li>
</ul>
<table style="margin-top:.8rem;"><thead><tr><th>Rule</th><th>Times Fired</th><th>Illustrative Hong Kong Guidance Mapping</th></tr></thead>
<tbody>{rule_rows}</tbody></table>

<h2>9. Reference Sources</h2>
<ol>{sources}</ol>
<p class="meta" style="margin-top:1.2rem;">Illustrative mapping to Hong Kong guidance. This prototype does not constitute regulatory certification or legal advice. · SentinelHK {_e(C.VERSION)}</p>
</main></body></html>"""


def build_receipt_context(hold_id: int, now: datetime | None = None) -> dict | None:
    """Build a masked, four-stage Transaction Evidence Receipt view model for GET /receipt/{hold_id}.
    Distinguishes gateway decision, customer confirmation, officer decision, and actual bank execution."""
    h = store.get_hold(hold_id)
    if not h:
        return None
    now = (now or datetime.now(tz=HKT)).astimezone(HKT)
    session = store.load_session(h["session_id"]) if h.get("session_id") else None
    conf = store.get_confirmation_for_hold(hold_id, h.get("session_id"))
    chain = store.verify()
    ev = h.get("evidence") or {}
    reasons = h.get("reasons") or []
    rules_list = [r["rule"] for r in reasons if r.get("rule")]

    if conf:
        c_st = conf.get("status", "not_confirmed")
        if c_st == "confirmed":
            conf_status, conf_tone = "Confirmed by customer", "ok"
            conf_detail = f"Run {conf['run_id']} confirmed at {_when(conf.get('confirmed_ts'))} ({conf.get('source_info') or ''})"
        elif c_st == "cancelled":
            conf_status, conf_tone = "Cancelled by customer", "danger"
            conf_detail = f"Run {conf['run_id']} cancelled at {_when(conf.get('confirmed_ts'))}"
        elif c_st == "awaiting_confirmation":
            conf_status, conf_tone = "Awaiting customer confirmation", "warn"
            conf_detail = f"Run {conf['run_id']}"
        else:
            conf_status, conf_tone = "Not confirmed by customer", "danger"
            conf_detail = f"Run {conf['run_id']} ({conf.get('source_info') or 'external trigger'})"
    else:
        conf_status, conf_tone = "Not recorded (CLI / non-chat session)", "muted"
        conf_detail = "No customer confirmation card was submitted for this session."

    h_st = h.get("status") or "pending"
    if h_st in ("approved", "executed"):
        officer_status, officer_tone = "APPROVED", "ok"
    elif h_st == "rejected":
        officer_status, officer_tone = "REJECTED", "danger"
    else:
        officer_status, officer_tone = "PENDING", "warn"

    raw_exec = (h.get("exec_status") or "").strip().upper()
    if raw_exec == "SUCCESS":
        exec_status, exec_tone = "SUCCESS", "ok"
    elif raw_exec == "FAILED":
        exec_status, exec_tone = "FAILED", "danger"
    elif raw_exec == "NOT EXECUTED":
        exec_status, exec_tone = "NOT EXECUTED", "muted"
    elif raw_exec == "UNKNOWN":
        exec_status, exec_tone = "UNKNOWN", "warn"
    elif h_st == "executed":
        exec_status, exec_tone = "UNKNOWN", "warn"
    else:
        exec_status, exec_tone = "NOT EXECUTED", "muted"

    guidance_items = []
    for rule in dict.fromkeys(rules_list):
        basis = regmap.basis(rule)
        if basis:
            guidance_items.append({
                "rule": rule,
                "text": "; ".join(f"{b['short']} {b['ref']}: {b['text']}" for b in basis),
            })

    untrusted = ev.get("untrusted") or []
    sources_txt = ", ".join(dict.fromkeys(u.get("source", "unknown") for u in untrusted)) or "None recorded"

    return {
        "hold_id": h["id"],
        "audit_id": h.get("audit_id") or "-",
        "session_id": h.get("session_id") or "-",
        "agent": h.get("agent") or "-",
        "tool": h.get("tool") or "-",
        "customer_label": f"{session.client_name} ({session.client_id})" if session else "Unknown",
        "held_at": _when(h.get("ts")),
        "generated_at": now.strftime("%Y-%m-%d %H:%M:%S HKT (UTC+08:00)"),
        "mode": store.get_mode(),
        "rules_list": rules_list,
        "primary_reason": reasons[0].get("text", "") if reasons else "",
        "confirmation_status": conf_status,
        "confirmation_tone": conf_tone,
        "confirmation_detail": conf_detail,
        "officer_status": officer_status,
        "officer_tone": officer_tone,
        "officer": h.get("officer") or "",
        "officer_note": h.get("note") or "",
        "decided_at": _when(h.get("decided_ts")),
        "exec_status": exec_status,
        "exec_tone": exec_tone,
        "exec_ref": h.get("exec_ref") or "",
        "exec_detail": pii.mask_text(h.get("exec_detail") or ("No bank execution attempted." if exec_status == "NOT EXECUTED" else ""), mode="partial")[0],
        "args_masked_text": pii.mask_text(_args(h.get("args_masked")) or "(none)", mode="partial")[0],
        "client_request": pii.mask_text(ev.get("client_request") or "(none on record)", mode="partial")[0],
        "untrusted_sources": pii.mask_text(sources_txt, mode="partial")[0],
        "guidance_items": guidance_items,
        "chain_status": "Intact" if chain["ok"] else f"Broken at row {chain['first_bad_id']}",
        "chain_rows": chain.get("rows", 0),
        "chain_head": chain.get("head", "") or "(unavailable)",
        "version": C.VERSION,
    }
