// SentinelHK officer console. Plain JS, polls the JSON API.
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const seen = new Set();
let firstLoad = true;
let officer = localStorage.getItem("officer") || "Officer Leung";
let REGMAP = {};                          // rule ID -> {label, basis}: the guidance each rule maps to
let redrawHolds = false;                  // hold cards drawn before the mapping arrived need drawing again
fetch("/api/regmap").then((r) => r.json()).then((m) => { REGMAP = m; redrawHolds = true; }).catch(() => {});
const mapsTo = (rule) => (REGMAP[rule] && REGMAP[rule].label) || "";
const ruleTag = (rule) => `<abbr class="rule-ref" title="${esc(mapsTo(rule) ? `Maps to ${mapsTo(rule)}` : "")}">${esc(rule)}</abbr>`;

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
    `<li><span class="rule ${r.rule[0]}">${esc(r.rule)}</span><span>${esc(r.text)} <span class="layer">${esc(r.layer)}</span>${
      mapsTo(r.rule) ? `<span class="maps">Maps to ${esc(mapsTo(r.rule))}</span>` : ""}</span></li>`).join("");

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
  if (firstLoad || redrawHolds || shown !== pending.map((h) => h.id).join()) {   // first load: also draw the empty state
    const typing = document.activeElement && box.contains(document.activeElement);
    if (!typing) {
      box.replaceChildren(...pending.map(renderHold));
      redrawHolds = false;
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
  showMode(summary.mode);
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
      <td>${(r.rules || "").split(",").filter(Boolean).map(ruleTag).join(" ")}</td><td>${ms != null ? ms.toFixed(1) : ""}</td><td class="hash" title="${esc(r.hash)}">${esc(r.hash.slice(0, 10))}</td></tr>`;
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

// --- overview: KPI tiles, actions per hour (stacked by verdict), latest events -------------------
const SERIES = [
  { key: "ALLOW", label: "Allowed", color: "var(--allow)" },
  { key: "MASK", label: "Masked", color: "var(--mask)" },
  { key: "HOLD", label: "Held", color: "var(--hold-fill)" },
  { key: "BLOCK", label: "Blocked", color: "var(--block)" },
];
const SVGNS = "http://www.w3.org/2000/svg";
const svgEl = (tag, attrs) => { const e = document.createElementNS(SVGNS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); return e; };
const hhmm = (iso) => iso.slice(11, 16);
const niceMax = (m) => { if (m <= 4) return 4; const p = 10 ** Math.floor(Math.log10(m)); for (const f of [1, 2, 2.5, 5, 10]) if (f * p >= m) return f * p; return 10 * p; };
const tickCount = (max) => [4, 5, 2].find((n) => Number.isInteger(max / n)) || 4;   // whole-number gridlines only
const MIN_SEG = 2;                                       // px: a non-zero count is never drawn invisibly thin

function renderKpis(o) {
  const shadow = o.mode === "shadow";
  const tiles = [
    ["Agents live", o.agents_live, `of ${o.agents_total} registered`, ""],
    ["Actions today", o.today.total, `${o.today.MASK} masked · ${o.today.HOLD} held`, ""],
    ["Blocked today", o.today.BLOCK - (o.shadow_blocked_today || 0),
      o.shadow_blocked_today ? `${o.shadow_blocked_today} more would have been, in shadow mode` : (shadow ? "shadow mode: only identity and scope rules block" : "never reached the bank"), "block"],
    ["Awaiting approval", o.awaiting, o.awaiting ? "an agent is waiting" : "nothing waiting", o.awaiting ? "hold" : ""],
  ];
  $("#kpis").replaceChildren(...tiles.map(([label, value, sub, tone]) => {
    const d = document.createElement("div");
    d.className = `kpi ${tone}`;
    const l = document.createElement("p"); l.className = "kpi-label"; l.textContent = label;
    const v = document.createElement("p"); v.className = "kpi-value"; v.textContent = Number(value).toLocaleString("en-HK");
    const s2 = document.createElement("p"); s2.className = "kpi-sub"; s2.textContent = sub;
    d.append(l, v, s2);
    return d;
  }));
}

function renderChart(hours) {
  const W = 720, H = 230, L = 34, R = 8, T = 10, B = 26;
  const pw = W - L - R, ph = H - T - B, slot = pw / hours.length, bw = Math.min(18, slot - 6), GAP = 2;
  const totals = hours.map((h) => SERIES.reduce((n, s) => n + h[s.key], 0));
  const max = niceMax(Math.max(0, ...totals)), ticks = tickCount(max);
  const y = (v) => T + ph - (v / max) * ph;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Gateway decisions per hour over the last 24 hours, stacked by verdict" });
  for (let i = 0; i <= ticks; i++) {                   // recessive grid and y labels
    const v = (max / ticks) * i, yy = y(v);
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: yy, y2: yy, class: i ? "grid" : "baseline" }));
    const t = svgEl("text", { x: L - 6, y: yy + 3.5, class: "axis", "text-anchor": "end" }); t.textContent = Number.isInteger(v) ? v : v.toFixed(1);
    svg.append(t);
  }
  const tip = $("#chartTip");
  tip.hidden = true;                                   // the hovered column is about to be replaced
  hours.forEach((h, i) => {
    const x = L + i * slot + (slot - bw) / 2;
    const g = svgEl("g", { class: "col", tabindex: 0, "aria-label": `${hhmm(h.hour)}: ${SERIES.map((s) => `${h[s.key]} ${s.label.toLowerCase()}`).join(", ")}` });
    let cur = T + ph;                                    // stack upwards from the baseline
    const live = SERIES.filter((s) => h[s.key] > 0);
    live.forEach((s, j) => {
      const gap = j ? GAP : 0;                           // 2px surface gap between stacked segments
      const hgt = Math.max((h[s.key] / max) * ph - gap, MIN_SEG);
      const bottom = cur - gap, top = bottom - hgt;
      cur = top;
      if (j === live.length - 1 && hgt >= 4) {           // rounded data-end, square at the baseline
        const r = 3;
        g.append(svgEl("path", { d: `M${x},${bottom} V${top + r} Q${x},${top} ${x + r},${top} H${x + bw - r} Q${x + bw},${top} ${x + bw},${top + r} V${bottom} Z`, fill: s.color }));
      } else {
        g.append(svgEl("rect", { x, y: top, width: bw, height: hgt, fill: s.color }));
      }
    });
    g.prepend(svgEl("rect", { x: L + i * slot, y: T, width: slot, height: ph, class: "hit" }));   // hit target: the whole column
    const show = (ev) => {
      tip.replaceChildren();
      const head = document.createElement("p"); head.className = "tip-head";
      head.textContent = `${hhmm(h.hour)}–${String((+hhmm(h.hour).slice(0, 2) + 1) % 24).padStart(2, "0")}:00`;
      tip.append(head);
      for (const s of [...SERIES].reverse()) {
        const row = document.createElement("p");
        const key = document.createElement("span"); key.className = "tip-key"; key.style.background = s.color;
        const v = document.createElement("strong"); v.textContent = h[s.key];
        row.append(key, v, document.createTextNode(` ${s.label.toLowerCase()}`));
        tip.append(row);
      }
      tip.hidden = false;
      const box = $("#chart").getBoundingClientRect(), colX = ((L + (i + 0.5) * slot) / W) * box.width;
      tip.style.left = `${Math.min(Math.max(colX - 70, 0), box.width - 150)}px`;
      g.classList.add("on");
    };
    const hide = () => { tip.hidden = true; g.classList.remove("on"); };
    g.addEventListener("pointerenter", show); g.addEventListener("focus", show);
    g.addEventListener("pointerleave", hide); g.addEventListener("blur", hide);
    svg.append(g);
    if (i % 3 === 0) {
      const t = svgEl("text", { x: L + (i + 0.5) * slot, y: H - 8, class: "axis", "text-anchor": "middle" }); t.textContent = hhmm(h.hour);
      svg.append(t);
    }
  });
  $("#chart").replaceChildren(svg);
  if (!totals.some(Boolean)) {
    const e = document.createElement("p"); e.className = "chart-empty"; e.textContent = "No agent activity in the last 24 hours.";
    $("#chart").append(e);
  }
  $("#chartLegend").replaceChildren(...SERIES.map((s) => {
    const li = document.createElement("li");
    const sw = document.createElement("span"); sw.className = "swatch"; sw.style.background = s.color;
    li.append(sw, document.createTextNode(s.label));
    return li;
  }));
  const rows = hours.filter((h, i) => totals[i]).map((h) => `<tr><td>${esc(hhmm(h.hour))}</td>${SERIES.map((s) => `<td>${h[s.key]}</td>`).join("")}</tr>`).join("");
  $("#chartTable").innerHTML = rows
    ? `<table class="mini"><thead><tr><th>Hour</th>${SERIES.map((s) => `<th>${s.label}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>`
    : `<p class="none">No decisions in this period.</p>`;
}

function renderFeed(events) {
  $("#feed").innerHTML = events.map((e) => `<li>
      <span class="verdict v-${esc(e.verdict)}">${esc(e.verdict)}</span>
      <span class="feed-what"><b>${esc(e.agent)}</b> · ${esc(e.tool)}${e.actor === "gateway-shadow" && e.verdict !== "ALLOW"
        ? ' <i class="shadow-tag">shadow, not enforced</i>' : ""}${e.why ? `<span>${esc(e.why)}</span>` : ""}</span>
      <time>${esc(e.ts.slice(11, 16))}</time></li>`).join("") || `<li class="none">No events yet.</li>`;
}

let chartKey = "";
async function refreshOverview() {
  const o = await api("/api/overview");
  renderKpis(o);
  const key = JSON.stringify(o.hours);
  if (key !== chartKey) { renderChart(o.hours); chartKey = key; }   // redraw only on change, so a hover survives polling
  renderFeed(o.recent);
  showMode(o.mode);
}

function showMode(mode) { $("#modeBanner").hidden = mode !== "shadow"; }

let tab = "holds";
const refreshers = { holds: refreshHolds, overview: refreshOverview, audit: refreshAudit, agents: refreshAgents };
function refresh() { refreshers[tab]().catch((e) => console.error(e)); }
document.querySelectorAll("nav [data-tab]").forEach((b) => (b.onclick = () => {
  tab = b.dataset.tab;
  document.querySelectorAll("nav [data-tab]").forEach((x) => x.setAttribute("aria-selected", x === b));
  document.querySelectorAll(".tab").forEach((s) => (s.hidden = s.id !== `tab-${tab}`));
  refresh();
}));
$("#verifyBtn").onclick = () => refreshAudit();
refresh();
setInterval(() => {
  refresh();
  if (tab !== "holds") api("/api/summary").then((s) => {
    $("#pendingCount").textContent = s.pending; $("#pendingCount").classList.toggle("live", s.pending > 0); showMode(s.mode);
  });
}, 1500);
