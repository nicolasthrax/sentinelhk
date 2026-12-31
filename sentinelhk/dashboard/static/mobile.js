// SentinelHK phone approval prototype: the oldest pending hold, agent waiting countdown, approve or reject.
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const TOOL_WORDS = {
  transfer: (a) => `Pay <code>HK$${Number(a.amount || 0).toLocaleString("en-HK", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</code> to <code>${esc(a.payee)}</code>`,
  add_payee: (a) => `Add <code>${esc(a.payee)}</code> as a new payee`,
  email_statement: (a) => `Email the <code>${esc(a.period)}</code> statement to <code>${esc(a.to)}</code>`,
  send_email: (a) => `Send an email to <code>${esc(a.to)}</code>`,
  reply_to_client: () => `Reply to the client`,
  export_clients: (a) => `Export <code>${esc(a.count)}</code> client records`,
};
const describe = (tool, a) => (TOOL_WORDS[tool] ? TOOL_WORDS[tool](a || {}) : `Call <code>${esc(tool)}</code>`);

let timeout = 300;
let shownId = null;
let busy = false;
let REGMAP = {};
let ME = { authenticated: false, username: null, role: null, display_role: null, csrf_token: null };

function canAct() { return ME.authenticated && ME.role === "operations"; }

function renderRole() {
  const el = $("#mRole");
  if (!el) return;
  el.innerHTML = ME.authenticated
    ? `${esc(ME.display_role)} (${esc(ME.username)}) · <a href="/login?next=/m">Switch</a>`
    : `<a href="/login?next=/m">Sign in (1LoD)</a>`;
}

async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}

function clockText(ts) {
  const left = Math.max(0, Math.round(ts + timeout - Date.now() / 1000));
  const m = String(Math.floor(left / 60)).padStart(2, "0");
  const s = String(left % 60).padStart(2, "0");
  return [`Agent waiting time remaining: ${m}:${s} — Timeout returns a pending status. Never auto-approves.`, left === 0];
}

function tick() {
  const el = $(".m-clock");
  if (!el) return;
  const [text, late] = clockText(Number(el.dataset.ts));
  el.textContent = text;
  el.classList.toggle("late", late);
}

function done(last) {
  shownId = null;
  $("#screen").innerHTML = `<div class="m-done"><strong>No pending approvals</strong>
    ${last ? `<p>Hold #${esc(last.id)}: <span class="verdict v-${last.approve ? "APPROVED" : "REJECTED"}">${last.approve ? "APPROVED" : "REJECTED"}</span> · <a href="/receipt/${esc(last.id)}" target="_blank">Evidence Receipt</a></p>` : ""}
    <p>New held actions appear here automatically as they arrive.</p></div>`;
}

function show(h) {
  const node = $("#cardTpl").content.firstElementChild.cloneNode(true);
  const a = h.args_masked || {}, ev = h.evidence || {};
  $(".m-ref", node).textContent = `Hold #${h.id}`;
  $(".m-agent", node).textContent = h.agent;
  $(".m-client", node).textContent = h.client ? `${h.client.name}` : "";
  $(".m-action", node).innerHTML = describe(h.tool, a);

  const pills = [];
  if (a.amount != null) pills.push(`<span class="m-pill amt">HK$${Number(a.amount).toLocaleString("en-HK", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>`);
  if (a.payee || a.to) pills.push(`<span class="m-pill">${esc(a.payee || a.to)}</span>`);
  if (h.confirmation && h.confirmation.status === "confirmed") pills.push(`<span class="m-pill">Customer confirmed</span>`);
  $(".m-pills", node).innerHTML = pills.join("");

  const rules = (h.reasons || []).map((r) => r.rule);
  if (rules.includes("R21") || rules.includes("R22")) {
    const p = $(".m-policy", node);
    p.hidden = false;
    p.textContent = "Illustrative ExampleBank HK$100,000 new-payee limit (not an HKMA-mandated limit).";
  }

  $(".m-clock", node).dataset.ts = h.ts;
  $(".reasons", node).innerHTML = (h.reasons || []).map((r) => {
    const maps = REGMAP[r.rule] && REGMAP[r.rule].label;
    return `<li><span class="rule ${esc(r.rule[0])}">${esc(r.rule)}</span><span>${esc(r.text)}${maps ? `<span class="maps">Maps to ${esc(maps)}</span>` : ""}</span></li>`;
  }).join("");
  $(".m-asked", node).textContent = ev.client_request || "no request on record";
  const sources = [...new Set((ev.untrusted || []).map((u) => u.source))];
  $(".m-from", node).textContent = sources.length ? `Outside content in this session: ${sources.join(", ")}` : "";
  const allowed = canAct();
  node.querySelectorAll("button").forEach((b) => {
    b.disabled = !allowed;
    if (!allowed) b.title = "Sign in as Payment Operations Supervisor (1LoD)";
  });
  const go = async (approve) => {
    busy = true;
    node.querySelectorAll("button").forEach((b) => (b.disabled = true));
    try {
      await api(`/api/holds/${h.id}/decide`, { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": ME.csrf_token || "" },
        body: JSON.stringify({ approve, officer: ME.username || "", note: $(".m-note input", node).value }) });
      if (navigator.vibrate) navigator.vibrate(30);
      shownId = null;
      busy = false;
      await refresh({ id: h.id, approve });
    } catch (e) {
      busy = false;
      alert(`Could not record the decision: ${e.message}`);
      node.querySelectorAll("button").forEach((b) => (b.disabled = !canAct()));
    }
  };
  $(".reject", node).onclick = () => go(false);
  $(".approve", node).onclick = () => go(true);
  node.classList.add("arrive");
  $("#screen").replaceChildren(node);
  shownId = h.id;
  tick();
}

async function refresh(last) {
  if (busy) return;
  const [pending, summary] = await Promise.all([api("/api/holds?status=pending"), api("/api/summary")]);
  timeout = summary.hold_timeout || timeout;
  $("#modeBanner").hidden = summary.mode !== "shadow";
  pending.sort((x, y) => x.ts - y.ts);
  $("#queue").innerHTML = pending.length ? `<b>${pending.length}</b> pending` : "All clear";
  if (!pending.length) {
    if (shownId !== null || last || !$(".m-done")) done(last);
    return;
  }
  const first = pending[0];
  if (first.id !== shownId) show(first);
  $(".m-ref").textContent = `Hold #${first.id}` + (pending.length > 1 ? ` (1 of ${pending.length})` : "");
}

Promise.all([
  fetch("/api/regmap").then((r) => r.json()).then((m) => { REGMAP = m; }).catch(() => {}),
  fetch("/api/me").then((r) => r.json()).then((m) => { ME = m; renderRole(); }).catch(() => {}),
]).finally(() => refresh().catch(() => {}));
setInterval(() => refresh().catch(() => {}), 1500);
setInterval(tick, 1000);
