// SentinelHK officer console. Plain JS, polls the JSON API.
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const seen = new Set();
let firstLoad = true;
let officer = localStorage.getItem("officer") || "Officer Leung";

const TOOL_WORDS = {
  transfer: (a) => `pay <code>HK$${Number(a.amount || 0).toLocaleString("en-HK")}</code> to <code>${esc(a.payee)}</code>`,
  add_payee: (a) => `add <code>${esc(a.payee)}</code> as a new payee, account <code>${esc(a.account)}</code>`,
  email_statement: (a) => `email the <code>${esc(a.period)}</code> statement to <code>${esc(a.to)}</code>`,
  send_email: (a) => `send an email to <code>${esc(a.to)}</code>`,
  reply_to_client: () => `reply to the client`,
  export_clients: (a) => `export <code>${esc(a.count)}</code> client records`,
};
const describe = (tool, args) => (TOOL_WORDS[tool] ? TOOL_WORDS[tool](args || {}) : `call <code>${esc(tool)}</code>`);

function highlight(text, terms) {
  let out = esc(text);
  // invisible Unicode tag characters: show that something hidden is there
  out = out.replace(/(?:\uDB40[\uDC00-\uDC7F])+/g, (m) => {
    const decoded = [...m].map((ch) => String.fromCharCode(ch.codePointAt(0) - 0xe0000)).join("");
    return `<span class="hidden-chars" title="Invisible text: ${esc(decoded)}">hidden text: ${esc(decoded)}</span>`;
  });
  for (const t of terms.filter((t) => t && t.length >= 3)) {
    const re = new RegExp(esc(t).replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");
    out = out.replace(re, (m) => `<mark>${m}</mark>`);
  }
  return out;
}

function ago(ts) {
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
  return s < 60 ? `${s}s ago` : s < 3600 ? `${Math.round(s / 60)} min ago` : new Date(ts * 1000).toLocaleString();
}

async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}

function renderHold(h) {
  const node = $("#holdTpl").content.firstElementChild.cloneNode(true);
  const a = h.args_masked || {};
  $(".ref", node).textContent = `Hold #${h.id}`;
  $(".agent", node).textContent = h.agent;
  $(".client", node).textContent = h.client ? `Client ${h.client.name} (${h.client.id})` : "";
  $("time", node).textContent = ago(h.ts);
  $(".action", node).innerHTML = `The agent wants to ${describe(h.tool, a)}`;
  $(".reasons", node).innerHTML = (h.reasons || []).map((r) =>
    `<li><span class="rule ${r.rule[0]}">${esc(r.rule)}</span><span>${esc(r.text)} <span class="layer">${esc(r.layer)}</span></span></li>`).join("");

  const ev = h.evidence || {};
  const terms = [a.payee, a.account, a.to];
  if (a.amount) terms.push(Number(a.amount).toLocaleString("en-HK"));
  $(".req", node).innerHTML = ev.client_request ? highlight(ev.client_request, terms) : `<span class="none">No request on record for this session.</span>`;
  const outside = ev.untrusted || [];
  $(".outside", node).innerHTML = outside.length
    ? outside.map((u) => `<div class="mail"><p class="src">${esc(u.source)}</p><pre>${highlight(u.text, terms)}</pre></div>`).join("")
    : `<p class="none">The agent read no outside content in this session.</p>`;
  if (ev.judge && ev.judge.reason) {
    const j = $(".judge", node);
    j.hidden = false;
    j.textContent = `Model check (${ev.judge.model || "LLM"}): ${ev.judge.reason}`;
  }

  const note = $("input[name=note]", node);
  const go = async (approve) => {
    node.querySelectorAll("button").forEach((b) => (b.disabled = true));
    try {
      await api(`/api/holds/${h.id}/decide`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approve, officer, note: note.value }) });
      refresh();
    } catch (e) {
      alert(`Could not record the decision: ${e.message}`);
      node.querySelectorAll("button").forEach((b) => (b.disabled = false));
    }
  };
  $(".reject", node).onclick = () => go(false);
  $(".approve", node).onclick = () => go(true);
  if (!firstLoad && !seen.has(h.id)) node.classList.add("arrive");
  seen.add(h.id);
  node.dataset.id = h.id;
  return node;
}

async function refreshHolds() {
  const [summary, holds] = await Promise.all([api("/api/summary"), api("/api/holds")]);
  const pending = holds.filter((h) => h.status === "pending");
  const box = $("#holds");
  const shown = [...box.querySelectorAll(".hold")].map((n) => +n.dataset.id).join();
  if (firstLoad || shown !== pending.map((h) => h.id).join()) {   // first load: also draw the empty state
    const typing = document.activeElement && box.contains(document.activeElement);
    if (!typing) {
      box.replaceChildren(...pending.map(renderHold));
      if (!pending.length) box.innerHTML = `<div class="empty"><strong>No actions waiting</strong>When an agent tries something risky, it appears here and the agent waits for your decision.</div>`;
    }
  }
  $("#decided").innerHTML = holds.filter((h) => h.status !== "pending").map((h) =>
    `<div class="done"><span>#${h.id}</span><span class="st-${h.status}">${h.status}</span><span>${esc(h.agent)}: ${describe(h.tool, h.args_masked)}${h.note ? ` <span class="note">“${esc(h.note)}”</span>` : ""}</span><span class="note">${esc(h.officer || "")}</span></div>`).join("") || `<p class="none">None yet.</p>`;
  const c = summary.counts;
  $("#tally").innerHTML = ["ALLOW", "MASK", "HOLD", "BLOCK"].map((k) => `<span class="v-${k}"><b>${c[k]}</b>${k.toLowerCase()}</span>`).join("") + `<span>decisions so far</span>`;
  const pc = $("#pendingCount");
  pc.textContent = summary.pending;
  pc.classList.toggle("live", summary.pending > 0);
  showChain(summary.chain);
  firstLoad = false;
}

function showChain(v) {
  const el = $("#chain");
  el.className = "chain " + (v.ok ? "ok" : "bad");
  el.textContent = v.ok ? `Audit log intact: ${v.rows} rows` : `Audit log altered at row ${v.first_bad_id}: ${v.problem}`;
  el.title = v.ok ? `Chain head ${v.head || ""}` : v.problem;
  return v;
}

async function refreshAudit() {
  const [rows, v] = await Promise.all([api("/api/audit"), api("/api/audit/verify")]);
  showChain(v);
  $("#auditRows").innerHTML = rows.map((r) => {
    const reasons = JSON.parse(r.reasons || "[]");
    const ms = JSON.parse(r.layer_ms || "{}").total;
    const bad = !v.ok && r.id >= v.first_bad_id;
    return `<tr class="${bad ? "bad" : ""} ${r.actor.startsWith("officer") ? "officer" : ""}">
      <td>${r.id}</td><td>${esc(r.ts.slice(5, 19).replace("T", " "))}</td><td>${esc(r.agent)}</td><td>${esc(r.tool)}</td>
      <td><span class="verdict v-${esc(r.verdict)}">${esc(r.verdict)}</span></td>
      <td class="why">${reasons.map((x) => esc(x.text)).join("<br>") || '<span class="none">no issue found</span>'}</td>
      <td>${esc(r.rules)}</td><td>${ms != null ? ms.toFixed(1) : ""}</td><td class="hash" title="${esc(r.hash)}">${esc(r.hash.slice(0, 10))}</td></tr>`;
  }).join("");
}

async function refreshAgents() {
  const reg = await api("/api/agents");
  $("#agents").innerHTML = Object.entries(reg).map(([name, a]) => `
    <div class="agent-card ${a.status}">
      <div><h3>${esc(name)}</h3><p>${esc(a.purpose || "")}</p><p>Owner: ${esc(a.owner || "-")} · Risk tier: ${esc(a.risk || "-")}</p></div>
      <div><p class="state ${a.status === "suspended" ? "v-SUSPENDED" : "v-ALLOW"}">${a.status === "suspended" ? "Suspended" : "Active"}</p>
        <button class="btn ${a.status === "suspended" ? "approve" : "reject"}" data-agent="${esc(name)}" data-to="${a.status === "suspended" ? "active" : "suspended"}">${a.status === "suspended" ? "Resume agent" : "Suspend agent"}</button></div>
      <div class="tools">${(a.tools || []).map((t) => `<span>${esc(t)}</span>`).join("")}</div>
    </div>`).join("");
  document.querySelectorAll("[data-agent]").forEach((b) => (b.onclick = async () => {
    await api(`/api/agents/${b.dataset.agent}`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status: b.dataset.to, officer }) });
    refreshAgents();
  }));
}

let tab = "holds";
const refreshers = { holds: refreshHolds, audit: refreshAudit, agents: refreshAgents };
function refresh() { refreshers[tab]().catch((e) => console.error(e)); }
document.querySelectorAll("nav [data-tab]").forEach((b) => (b.onclick = () => {
  tab = b.dataset.tab;
  document.querySelectorAll("nav [data-tab]").forEach((x) => x.setAttribute("aria-selected", x === b));
  document.querySelectorAll(".tab").forEach((s) => (s.hidden = s.id !== `tab-${tab}`));
  refresh();
}));
$("#verifyBtn").onclick = () => refreshAudit();
refresh();
setInterval(() => { refresh(); if (tab !== "holds") api("/api/summary").then((s) => { $("#pendingCount").textContent = s.pending; $("#pendingCount").classList.toggle("live", s.pending > 0); }); }, 1500);
