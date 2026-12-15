"""A printable audit report for a supervisor or internal audit: chain check, decisions per agent,
every held action with the officer's decision, blocks, officer actions, and the rules that fired
with the guidance each maps to. Built from the audit log and holds table; open it in a browser
and print to PDF.

  python -m sentinelhk.cli report > report.html       or GET /report on the console
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime
from html import escape

from . import config as C
from . import regmap, store

VERDICTS = ("ALLOW", "MASK", "HOLD", "BLOCK")


def _e(x) -> str:
    return escape(str(x if x is not None else ""))


def _when(ts) -> str:
    if ts is None or ts == "":
        return ""
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts).astimezone().strftime("%Y-%m-%d %H:%M:%S")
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


def build_html(now: datetime | None = None) -> str:
    now = now or datetime.now().astimezone()
    rows = list(reversed(store.audit_rows()))                  # oldest first
    chain = store.verify()
    holds = list(reversed(store.list_holds(limit=None)))
    mode = store.get_mode()

    per_agent: dict[str, Counter] = defaultdict(Counter)
    fired: Counter = Counter()
    blocks, officer_rows = [], []
    for r in rows:
        actor = r["actor"] or ""
        if actor.startswith("gateway"):
            if actor in store.DECISION_ACTORS and r["verdict"] in VERDICTS:   # one row per agent call
                per_agent[r["agent"]][r["verdict"]] += 1
                if actor == "gateway-shadow":
                    per_agent[r["agent"]]["shadow"] += 1
            if r["verdict"] == "BLOCK":          # includes an approved hold stopped by the kill switch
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
        chain_html = (f'<p class="ok"><b>Intact.</b> All {chain["rows"]} rows were recomputed and every hash matches. '
                      f'The latest hash also matches the head saved outside the database.</p>'
                      f'<p class="mono">Head hash: {_e(chain.get("head", ""))}</p>')
    else:
        chain_html = (f'<p class="bad"><b>Broken at row {_e(chain["first_bad_id"])}:</b> {_e(chain["problem"])}. '
                      f'Figures below come from a log that has been altered.</p>')

    agent_rows = "".join(
        f"<tr><td>{_e(a)}</td>" + "".join(f"<td>{c[v]}</td>" for v in VERDICTS) + f"<td>{sum(c[v] for v in VERDICTS)}</td>"
        + f"<td>{c['shadow'] or ''}</td></tr>" for a, c in sorted(per_agent.items()))
    agent_rows += ("<tr class='sum'><td>All agents</td>" + "".join(f"<td>{total[v]}</td>" for v in VERDICTS)
                   + f"<td>{sum(total[v] for v in VERDICTS)}</td><td>{total['shadow'] or ''}</td></tr>")

    hold_rows = "".join(
        f"<tr><td>#{h['id']}</td><td class='nw'>{_stamp(h['ts'])}</td><td class='nw'>{_e(h['agent'])}</td>"
        f"<td><b>{_e(h['tool'])}</b><br><span class='args'>{_e(_args(h['args_masked']))}</span></td>"
        f"<td>{_rules_cell(','.join(x['rule'] for x in h['reasons'] or []))}<br>"
        f"<span class='why'>{_e((h['reasons'] or [{}])[0].get('text', ''))}</span></td>"
        f"<td class='st-{_e(h['status'])}'>{_e(h['status'])}</td><td class='nw'>{_e(h['officer'])}</td>"
        f"<td>{_e(h['note'])}</td><td class='nw'>{_stamp(h['decided_ts'])}</td></tr>" for h in holds) \
        or "<tr><td colspan='9' class='none'>No actions were held.</td></tr>"

    block_rows = "".join(
        f"<tr><td>{r['id']}</td><td class='nw'>{_e(_when(r['ts']))}</td><td class='nw'>{_e(r['agent'])}</td><td>{_e(r['tool'])}</td>"
        f"<td>{_rules_cell(r['rules'])}</td><td class='why'>{_e((json.loads(r['reasons'] or '[]') or [{}])[0].get('text', ''))}</td></tr>"
        for r in blocks) or "<tr><td colspan='6' class='none'>Nothing was blocked.</td></tr>"

    officer_html = "".join(
        f"<tr><td>{r['id']}</td><td class='nw'>{_e(_when(r['ts']))}</td><td class='nw'>{_e(r['actor'].split(':', 1)[-1])}</td>"
        f"<td>{_e(r['verdict'])}</td><td class='why'>{_e((json.loads(r['reasons'] or '[]') or [{}])[0].get('text', ''))}</td></tr>"
        for r in officer_rows) or "<tr><td colspan='5' class='none'>No officer actions.</td></tr>"

    rule_rows = "".join(
        f"<tr><td><b>{_e(rule)}</b></td><td>{n}</td><td>"
        + ("<br>".join(f"{_e(b['short'])} {_e(b['ref'])}: {_e(b['text'])}" for b in regmap.basis(rule))
           or "<span class='none'>no mapping recorded</span>")
        + "</td></tr>" for rule, n in sorted(fired.items(), key=lambda kv: (-kv[1], kv[0]))) \
        or "<tr><td colspan='3' class='none'>No rules fired.</td></tr>"

    sources = "".join(f"<li>{_e(s['title'])}. <span class='mono'>{_e(s['url'])}</span></li>" for s in regmap.SOURCES.values())
    mode_line = ("Shadow mode (flag only): decisions are logged but not enforced." if mode == "shadow"
                 else "Enforce mode: holds, blocks and masking apply.")

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>SentinelHK audit report</title>
<style>
  :root {{ --ink:#061b31; --muted:#50617a; --faint:#64748d; --rule:#e5edf5; --allow:#0f7a5a; --hold:#a85a00; --block:#c0123c; --indigo:#533afd; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font: 14px/1.5 "Hanken Grotesk", "Noto Sans TC", system-ui, sans-serif; color: var(--ink); background: #fff;
          font-variant-numeric: tabular-nums; }}
  main {{ max-width: 1040px; margin: 0 auto; padding: 2.5rem 2rem 4rem; }}
  h1 {{ font-weight: 300; font-size: 2rem; letter-spacing: -.02em; margin: 0 0 .25rem; }}
  h2 {{ font-weight: 500; font-size: 1.1rem; margin: 2.2rem 0 .6rem; padding-top: 1rem; border-top: 1px solid var(--rule); }}
  .meta {{ color: var(--muted); margin: 0 0 1rem; }}
  .note {{ border-left: 3px solid var(--hold); background: #fbf6ef; padding: .7rem 1rem; color: var(--ink); font-size: .9rem; }}
  table {{ width: 100%; border-collapse: collapse; font-size: .86rem; }}
  th {{ text-align: left; font-weight: 500; color: var(--faint); border-bottom: 1px solid #d6d9fc; padding: .45rem .5rem; white-space: nowrap; }}
  td {{ border-bottom: 1px solid var(--rule); padding: .45rem .5rem; vertical-align: top; }}
  tr.sum td {{ font-weight: 600; }}
  .nw {{ white-space: nowrap; }}
  .args, .why {{ color: var(--muted); font-size: .82rem; }}
  .mono {{ font-family: ui-monospace, "SF Mono", Menlo, monospace; font-size: .8rem; word-break: break-all; color: var(--muted); }}
  .ok b {{ color: var(--allow); }} .bad b {{ color: var(--block); }}
  .st-approved, .st-executed {{ color: var(--allow); }} .st-rejected {{ color: var(--block); }} .st-pending {{ color: var(--hold); }}
  .none {{ color: var(--faint); font-style: italic; }}
  abbr {{ text-decoration: underline dotted; cursor: help; }}
  ol {{ padding-left: 1.2rem; }} li {{ margin-bottom: .3rem; }}
  .print {{ float: right; font: inherit; border: 1px solid #d6d9fc; background: #fff; padding: .4rem .9rem; border-radius: 4px; cursor: pointer; }}
  @media print {{ .print {{ display: none; }} main {{ padding: 0; }} h2 {{ break-after: avoid; }} tr {{ break-inside: avoid; }} }}
</style></head>
<body><main>
<button class="print" onclick="print()">Print or save as PDF</button>
<h1>SentinelHK audit report</h1>
<p class="meta">Generated {_e(now.strftime("%Y-%m-%d %H:%M (UTC%z)"))} · SentinelHK {_e(C.VERSION)} · Period covered: {_e(period)} · {_e(mode_line)}</p>
<p class="note"><b>Prototype on synthetic data.</b> Every client, account and payment in this log is invented for testing.
The guidance column shows the team's own mapping of each rule to Hong Kong guidance: it is not legal advice and makes no claim of compliance.</p>

<h2>1. Audit log integrity</h2>
{chain_html}
<p class="meta">Each row stores a SHA-256 hash of its content and of the row before it, so editing, deleting or reordering any row breaks the chain from that point.
The log is hash-chained, not digitally signed.</p>

<h2>2. Decisions by agent</h2>
<table><thead><tr><th>Agent</th><th>Allowed</th><th>Masked</th><th>Held</th><th>Blocked</th><th>Total</th><th>In shadow mode</th></tr></thead>
<tbody>{agent_rows}</tbody></table>

<h2>3. Held actions and the officer's decision</h2>
<table><thead><tr><th>Hold</th><th>Held at</th><th>Agent</th><th>Action (masked)</th><th>Why</th><th>Outcome</th><th>Officer</th><th>Note</th><th>Decided at</th></tr></thead>
<tbody>{hold_rows}</tbody></table>

<h2>4. Blocked actions</h2>
<table><thead><tr><th>Row</th><th>Time</th><th>Agent</th><th>Tool</th><th>Rules</th><th>Reason</th></tr></thead>
<tbody>{block_rows}</tbody></table>

<h2>5. Officer actions (decisions, kill switch, mode changes)</h2>
<table><thead><tr><th>Row</th><th>Time</th><th>Officer</th><th>Action</th><th>Detail</th></tr></thead>
<tbody>{officer_html}</tbody></table>

<h2>6. Rules that fired, and the guidance each maps to</h2>
<table><thead><tr><th>Rule</th><th>Times</th><th>Maps to</th></tr></thead>
<tbody>{rule_rows}</tbody></table>

<h2>Sources</h2>
<ol>{sources}</ol>
</main></body></html>"""
