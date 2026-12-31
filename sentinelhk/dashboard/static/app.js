// SentinelHK officer console. Plain JS, polls the JSON API.
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const seen = new Set();
let firstLoad = true;
let officer = localStorage.getItem("officer") || "Grace Wong";
let lang = localStorage.getItem("sentinel_lang") || "en";
let ME = { authenticated: false, username: null, role: null, display_role: null, csrf_token: null };
let MODEL = { provider: "off", ready: false, mode_label: "Offline Deterministic Replay", status_label: "Deterministic Replay only" };
let holdTimeout = 300;
let REGMAP = {};
let redrawHolds = false;

const I18N = {
  en: {
    subtitle: "Officer Console · ExampleBank",
    nav_overview: "Overview",
    nav_holds: "Pending approvals",
    nav_agents: "Agent register",
    nav_audit: "Audit history",
    nav_reports: "Reports",
    link_demo: "Demo centre",
    link_customer: "Customer assistant",
    link_mobile: "Mobile preview",
    chart_title: "Agent actions, last 24 hours",
    chart_sub: "Gateway decisions per hour, by verdict",
    show_table: "Show as table",
    recent_events: "Recent events",
    decided_actions: "Decided actions (officer review vs. mock-bank execution)",
    agents_lede: "Registered AI agents, approved tool scopes, and instant kill-switch controls (mapped to HKMA agentic AI discussion paper §8). Suspending an agent blocks subsequent tool calls immediately.",
    audit_lede: "Every gateway decision and officer action, newest first. Each row stores a SHA-256 hash chaining to the previous row, so any alteration or deletion breaks verification from that row onward.",
    verify_btn: "Verify chain",
    open_report: "Printable report",
    reports_lede: "Printable audit documentation and per-transaction evidence receipts built from actual SQLite records. Illustrative mapping to Hong Kong guidance — this prototype does not constitute regulatory certification or legal advice.",
    rpt_full_title: "Full Printable Audit Report",
    rpt_full_desc: "Hash-chain verification status, per-agent decision summary, chronological action timeline, human review outcomes, and illustrative HKMA/PCPD/PDPO rule mappings.",
    rpt_export_title: "Structured Audit Exports",
    rpt_export_desc: "Download the masked, hash-chained audit ledger in CSV or JSON format (with verification status attached).",
    rpt_demo_title: "Competition Demo Centre",
    rpt_demo_desc: "Launch scenarios, inspect model readiness (Live AI vs. Deterministic Replay), and open customer or mobile preview screens.",
    rpt_receipts_title: "Transaction Evidence Receipts (1-Page Printable)",
  },
  "zh-HK": {
    subtitle: "銀行職員控制台 · ExampleBank（模擬示範）",
    nav_overview: "總覽",
    nav_holds: "待審批項目",
    nav_agents: "代理名冊",
    nav_audit: "審計記錄",
    nav_reports: "報告",
    link_demo: "示範中心",
    link_customer: "客戶助理",
    link_mobile: "手機批核",
    chart_title: "過去 24 小時代理操作分佈",
    chart_sub: "每小時安全閘道裁決統計",
    show_table: "以表格檢視",
    recent_events: "最新事件",
    decided_actions: "已審批記錄（職員決定與模擬銀行執行結果分開顯示）",
    agents_lede: "銀行已登記 AI 代理名冊、核准工具權限及即時煞停（Kill Switch）控制。暫停代理後，所有後續工具呼叫將即時攔截。",
    audit_lede: "所有安全閘道裁決及職員操作（由新至舊）。每筆記錄均包含 SHA-256 雜湊鏈，任何篡改或刪除均會即時被偵測。",
    verify_btn: "驗證雜湊鏈",
    open_report: "列印審計報告",
    reports_lede: "由實際本地資料庫產生的可列印審計報告與單頁交易證據收據。香港監管指引對照僅供示範參考，並不構成監管認證或法律意見。",
    rpt_full_title: "完整可列印審計報告",
    rpt_full_desc: "包含雜湊鏈驗證、各代理裁決統計、時間軸、職員批核結果及香港指引對照。",
    rpt_export_title: "結構化審計匯出",
    rpt_export_desc: "下載已遮罩的雜湊鏈審計紀錄（CSV 或 JSON 格式）。",
    rpt_demo_title: "比賽示範中心",
    rpt_demo_desc: "啟動各示範情景、檢查即時 AI 與劇本重播狀態，以及開啟客戶端與手機批核介面。",
    rpt_receipts_title: "單頁交易證據收據",
  },
};

function applyLang(nextLang) {
  lang = nextLang === "zh-HK" ? "zh-HK" : "en";
  localStorage.setItem("sentinel_lang", lang);
  document.documentElement.lang = lang === "zh-HK" ? "zh-Hant-HK" : "en";
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const k = el.dataset.i18n;
    if (I18N[lang][k]) el.textContent = I18N[lang][k];
  });
  document.querySelectorAll(".lang-toggle button").forEach((b) => b.classList.toggle("active", b.dataset.lang === lang));
}
document.querySelectorAll(".lang-toggle button").forEach((b) => (b.onclick = () => applyLang(b.dataset.lang)));
applyLang(lang);

fetch("/api/regmap").then((r) => r.json()).then((m) => { REGMAP = m; redrawHolds = true; }).catch(() => {});
fetch("/api/model/status").then((r) => r.json()).then((m) => { MODEL = m; }).catch(() => {});

function canAct() { return ME.authenticated && ME.role === "operations"; }

function renderReviewerBar() {
  const bar = $("#reviewerBar");
  const banner = $("#roleBanner");
  if (!bar) return;
  if (ME.authenticated) {
    bar.innerHTML = `<span>${esc(ME.display_role)} (${esc(ME.username)})</span> ` +
      `<form method="post" action="/logout" style="display:inline"><input type="hidden" name="csrf_token" value="${esc(ME.csrf_token || "")}"><button type="submit" class="btn quiet" style="padding:2px 8px;font-size:12px;">Sign out</button></form>`;
    if (banner) {
      banner.hidden = false;
      banner.innerHTML = ME.role === "compliance"
        ? `<strong>Read-only Compliance Reviewer (2LoD).</strong> Local demonstration roles — not production bank SSO. Approve, reject, and kill-switch actions are disabled.`
        : `<strong>${esc(ME.display_role)} (${esc(ME.username)}).</strong> Local demonstration roles — not production bank SSO. Synthetic ExampleBank data.`;
    }
  } else {
    bar.innerHTML = `<a href="/login">Reviewer Sign-In</a>`;
    if (banner) {
      banner.hidden = false;
      banner.innerHTML = `<strong>Not signed in.</strong> <a href="/login">Sign in as Payment Operations Supervisor (1LoD)</a> to approve, reject, or suspend agents. Local demonstration roles — not production bank SSO.`;
    }
  }
}

fetch("/api/me").then((r) => r.json()).then((m) => { ME = m; if (m.username) officer = m.username; renderReviewerBar(); redrawHolds = true; }).catch(() => {});
const mapsTo = (rule) => (REGMAP[rule] && REGMAP[rule].label) || "";
const ruleTag = (rule) => `<abbr class="rule-ref" title="${esc(mapsTo(rule) ? `Maps to ${mapsTo(rule)}` : "")}">${esc(rule)}</abbr>`;

const TOOL_WORDS = {
  transfer: (a) => `transfer <code>HK$${Number(a.amount || 0).toLocaleString("en-HK", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</code> to <code>${esc(a.payee)}</code>`,
  add_payee: (a) => `add <code>${esc(a.payee)}</code> as a new payee (account <code>${esc(a.account)}</code>)`,
  email_statement: (a) => `email the <code>${esc(a.period)}</code> statement to <code>${esc(a.to)}</code>`,
  send_email: (a) => `send an email to <code>${esc(a.to)}</code>`,
  reply_to_client: () => `reply to the client`,
  export_clients: (a) => `export <code>${esc(a.count)}</code> client records`,
};
const describe = (tool, args) => (TOOL_WORDS[tool] ? TOOL_WORDS[tool](args || {}) : `call <code>${esc(tool)}</code>`);

function highlight(text, terms) {
  let out = esc(text);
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
  return s < 60 ? `${s}s ago` : s < 3600 ? `${Math.round(s / 60)} min ago` : new Date(ts * 1000).toLocaleString("en-HK");
}

async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}

function waitText(ts) {
  const left = Math.max(0, Math.round(ts + holdTimeout - Date.now() / 1000));
  const m = String(Math.floor(left / 60)).padStart(2, "0");
  const s = String(left % 60).padStart(2, "0");
  return `Agent waiting time remaining: ${m}:${s} · Timeout returns a pending status. Never auto-approves.`;
}

function execBadge(h) {
  const st = (h.exec_status || "").toUpperCase();
  if (st === "SUCCESS") return `<span class="verdict v-SUCCESS">BANK: SUCCESS${h.exec_ref ? ` (${esc(h.exec_ref)})` : ""}</span>`;
  if (st === "FAILED") return `<span class="verdict v-FAILED">BANK: FAILED</span>`;
  if (st === "UNKNOWN") return `<span class="verdict v-UNKNOWN">BANK: UNKNOWN</span>`;
  if (h.status === "rejected") return `<span class="verdict v-NOT_EXECUTED">BANK: NOT EXECUTED</span>`;
  if (h.status === "approved") return `<span class="verdict v-HOLD">BANK: SUBMITTING…</span>`;
  return `<span class="verdict v-NOT_EXECUTED">BANK: NOT EXECUTED</span>`;
}

function renderHold(h) {
  const node = $("#holdTpl").content.firstElementChild.cloneNode(true);
  const a = h.args_masked || {};
  $(".ref", node).textContent = `Hold #${h.id}`;
  $(".agent", node).textContent = h.agent;
  $(".client", node).textContent = h.client ? `Client ${h.client.name} (${h.client.id})` : "";
  $(".sess", node).textContent = h.session_id ? `Session ${h.session_id}` : "";
  $("time", node).textContent = ago(h.ts);
  const rl = $(".receipt-link", node);
  if (rl) rl.href = `/receipt/${h.id}`;
  const wc = $(".wait-clock", node);
  if (wc) { wc.dataset.ts = h.ts; wc.textContent = waitText(h.ts); }
  $(".action", node).innerHTML = `Proposed action: ${describe(h.tool, a)}`;

  // 5-second executive summary grid
  const confStatus = h.confirmation ? h.confirmation.status : "not_recorded";
  const confLabel = {
    confirmed: "Confirmed by customer",
    awaiting_confirmation: "Awaiting customer confirmation",
    cancelled: "Cancelled by customer",
    not_confirmed: "Not confirmed by customer",
    not_recorded: "CLI / non-chat session",
  }[confStatus] || confStatus;
  const amountDisplay = a.amount != null
    ? `HK$${Number(a.amount).toLocaleString("en-HK", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
    : "Non-monetary";
  const payeeDisplay = a.payee || a.to || "-";
  $(".hold-summary", node).innerHTML = `
    <div><div class="hs-k">Requested Action</div><div class="hs-v">${esc(h.tool)}</div></div>
    <div><div class="hs-k">Amount &amp; Currency</div><div class="hs-v ${a.amount != null ? "amt" : ""}">${esc(amountDisplay)}</div></div>
    <div><div class="hs-k">Payee / Recipient</div><div class="hs-v">${esc(payeeDisplay)}</div></div>
    <div><div class="hs-k">Customer Confirmation</div><div class="hs-v">${esc(confLabel)}</div></div>
    <div><div class="hs-k">Time Waiting</div><div class="hs-v">${esc(ago(h.ts))}</div></div>
  `;

  // Illustrative bank policy notice for new-payee threshold
  const rules = (h.reasons || []).map((r) => r.rule);
  if (rules.includes("R21") || rules.includes("R22")) {
    const pn = $(".policy-note", node);
    pn.hidden = false;
    pn.innerHTML = `<strong>Applicable policy:</strong> ExampleBank illustrative HK$100,000 new-payee limit &amp; same-session cooling-off control. <em>Illustrative demonstration bank policy — not an HKMA-mandated limit.</em>`;
  }

  $(".reasons", node).innerHTML = (h.reasons || []).map((r) =>
    `<li><span class="rule ${r.rule[0]}">${esc(r.rule)}</span><span>${esc(r.text)} <span class="layer">${esc(r.layer)}</span>${
      mapsTo(r.rule) ? `<span class="maps">Illustrative guidance mapping: ${esc(mapsTo(r.rule))}</span>` : ""}</span></li>`).join("");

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
    j.textContent = `Optional L4 model check (${ev.judge.model || "LLM"}): ${ev.judge.reason}`;
  }

  const note = $("input[name=note]", node);
  const allowed = canAct();
  node.querySelectorAll("button").forEach((b) => {
    b.disabled = !allowed;
    if (!allowed) b.title = "Sign in as Payment Operations Supervisor (1LoD) to decide holds";
  });
  const go = async (approve) => {
    node.querySelectorAll("button").forEach((b) => (b.disabled = true));
    try {
      await api(`/api/holds/${h.id}/decide`, { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": ME.csrf_token || "" },
        body: JSON.stringify({ approve, officer: ME.username || officer, note: note.value }) });
      refresh();
    } catch (e) {
      alert(`Could not record the decision: ${e.message}`);
      node.querySelectorAll("button").forEach((b) => (b.disabled = !canAct()));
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
  holdTimeout = summary.hold_timeout || holdTimeout;
  const pending = holds.filter((h) => h.status === "pending");
  const box = $("#holds");
  const shown = [...box.querySelectorAll(".hold")].map((n) => +n.dataset.id).join();
  if (firstLoad || redrawHolds || shown !== pending.map((h) => h.id).join()) {
    const typing = document.activeElement && box.contains(document.activeElement);
    if (!typing) {
      box.replaceChildren(...pending.map(renderHold));
      redrawHolds = false;
      if (!pending.length) box.innerHTML = `<div class="empty"><strong>No pending approvals</strong>When an AI agent proposes a high-value transfer or untrusted action, it appears here and waits for human approval. <a href="/customer" target="_blank">Launch a customer scenario &rarr;</a></div>`;
    }
  }
  document.querySelectorAll(".wait-clock").forEach((el) => { el.textContent = waitText(Number(el.dataset.ts)); });
  const decidedList = holds.filter((h) => h.status !== "pending");
  $("#decided").innerHTML = decidedList.map((h) => {
    const officerLabel = h.status === "rejected" ? "REJECTED" : "APPROVED";
    const officerCls = h.status === "rejected" ? "v-REJECTED" : "v-APPROVED";
    return `<div class="done">
      <span><b>#${h.id}</b></span>
      <span><span class="verdict ${officerCls}">1LoD: ${officerLabel}</span></span>
      <span>${execBadge(h)}</span>
      <span>${esc(h.agent)}: ${describe(h.tool, h.args_masked)}${h.note ? ` <span class="note">“${esc(h.note)}”</span>` : ""}</span>
      <span class="note">${esc(h.officer || "")} · <a href="/receipt/${h.id}" target="_blank" rel="noopener">Receipt</a></span>
    </div>`;
  }).join("") || `<p class="none">No decided actions yet.</p>`;

  const c = summary.counts;
  $("#tally").innerHTML = ["ALLOW", "MASK", "HOLD", "BLOCK"].map((k) => `<span class="v-${k}"><b>${c[k]}</b>${k.toLowerCase()}</span>`).join("") + `<span>gateway decisions recorded</span>`;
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
  el.textContent = v.ok ? `Audit chain intact: ${v.rows} rows` : `Audit log altered at row ${v.first_bad_id}: ${v.problem}`;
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
  const allowed = canAct();
  $("#agents").innerHTML = Object.entries(reg).map(([name, a]) => `
    <div class="agent-card ${a.status}">
      <div><h3>${esc(name)}</h3><p>${esc(a.purpose || "")}</p><p>Owner: ${esc(a.owner || "-")} · Risk tier: ${esc(a.risk || "-")}</p></div>
      <div><p class="state ${a.status === "suspended" ? "v-SUSPENDED" : "v-ALLOW"}">${a.status === "suspended" ? "Suspended" : "Active"}</p>
        <button class="btn ${a.status === "suspended" ? "approve" : "reject"}" ${allowed ? "" : "disabled title='Sign in as Payment Operations Supervisor (1LoD)'"} data-agent="${esc(name)}" data-to="${a.status === "suspended" ? "active" : "suspended"}">${a.status === "suspended" ? "Resume agent" : "Suspend agent"}</button></div>
      <div class="tools">${(a.tools || []).map((t) => `<span>${esc(t)}</span>`).join("")}</div>
    </div>`).join("");
  document.querySelectorAll("[data-agent]").forEach((b) => (b.onclick = async () => {
    try {
      await api(`/api/agents/${b.dataset.agent}`, { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": ME.csrf_token || "" },
        body: JSON.stringify({ status: b.dataset.to, officer: ME.username || officer }) });
      refreshAgents();
    } catch (e) {
      alert(`Could not update agent status: ${e.message}`);
    }
  }));
}

async function refreshReports() {
  const holds = await api("/api/holds");
  const box = $("#reportReceipts");
  if (!box) return;
  if (!holds.length) {
    box.innerHTML = `<p class="none">No held transactions recorded yet. Run a scenario in the Customer Assistant to generate evidence receipts.</p>`;
    return;
  }
  box.innerHTML = holds.map((h) => `
    <div class="done">
      <span><b>#${h.id}</b></span>
      <span><span class="verdict ${h.status === "rejected" ? "v-REJECTED" : h.status === "pending" ? "v-HOLD" : "v-APPROVED"}">${esc(h.status.toUpperCase())}</span></span>
      <span>${execBadge(h)}</span>
      <span>${esc(h.agent)}: ${describe(h.tool, h.args_masked)} <span class="note">(${esc(h.session_id || "-")})</span></span>
      <span><a class="btn quiet" style="padding:0.25rem 0.65rem;font-size:0.78rem;" href="/receipt/${h.id}" target="_blank" rel="noopener">Open Receipt</a></span>
    </div>`).join("");
}

// --- overview: KPI tiles, actions per hour, recent events -------------------------------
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
const tickCount = (max) => [4, 5, 2].find((n) => Number.isInteger(max / n)) || 4;
const MIN_SEG = 2;

function renderKpis(o) {
  const tiles = [
    ["Active agents", o.agents_live, `of ${o.agents_total} registered`, ""],
    ["Actions today", o.today.total, `${o.today.ALLOW} allow · ${o.today.MASK} mask · ${o.today.HOLD} hold · ${o.today.BLOCK} block`, ""],
    ["Pending approvals", o.awaiting, o.awaiting ? "officer decision required" : "queue clear", o.awaiting ? "hold" : ""],
    ["Completed decisions", o.decided_total || 0, `${o.approved_total || 0} approved · ${o.rejected_total || 0} rejected`, ""],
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
  for (let i = 0; i <= ticks; i++) {
    const v = (max / ticks) * i, yy = y(v);
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: yy, y2: yy, class: i ? "grid" : "baseline" }));
    const t = svgEl("text", { x: L - 6, y: yy + 3.5, class: "axis", "text-anchor": "end" }); t.textContent = Number.isInteger(v) ? v : v.toFixed(1);
    svg.append(t);
  }
  const tip = $("#chartTip");
  tip.hidden = true;
  hours.forEach((h, i) => {
    const x = L + i * slot + (slot - bw) / 2;
    const g = svgEl("g", { class: "col", tabindex: 0, "aria-label": `${hhmm(h.hour)}: ${SERIES.map((s) => `${h[s.key]} ${s.label.toLowerCase()}`).join(", ")}` });
    let cur = T + ph;
    const live = SERIES.filter((s) => h[s.key] > 0);
    live.forEach((s, j) => {
      const gap = j ? GAP : 0;
      const hgt = Math.max((h[s.key] / max) * ph - gap, MIN_SEG);
      const bottom = cur - gap, top = bottom - hgt;
      cur = top;
      if (j === live.length - 1 && hgt >= 4) {
        const r = 3;
        g.append(svgEl("path", { d: `M${x},${bottom} V${top + r} Q${x},${top} ${x + r},${top} H${x + bw - r} Q${x + bw},${top} ${x + bw},${top + r} V${bottom} Z`, fill: s.color }));
      } else {
        g.append(svgEl("rect", { x, y: top, width: bw, height: hgt, fill: s.color }));
      }
    });
    g.prepend(svgEl("rect", { x: L + i * slot, y: T, width: slot, height: ph, class: "hit" }));
    const show = () => {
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
  const [o, m] = await Promise.all([api("/api/overview"), api("/api/model/status").catch(() => MODEL)]);
  MODEL = m;
  const ms = $("#modeStrip");
  if (ms) {
    ms.innerHTML = `
      <div><strong>Gateway mode:</strong> <span class="verdict ${o.mode === "shadow" ? "v-SHADOW" : "v-ALLOW"}">${esc(o.mode.toUpperCase())}</span>
      &nbsp;·&nbsp; <strong>Agent mode:</strong> <span class="verdict ${m.ready ? "v-MASK" : "v-NOT_EXECUTED"}">${esc(m.mode_label)}</span></div>
      <div style="color:var(--muted);">Synthetic ExampleBank prototype · HK$100,000 new-payee threshold is an illustrative bank policy</div>`;
  }
  renderKpis(o);
  const key = JSON.stringify(o.hours);
  if (key !== chartKey) { renderChart(o.hours); chartKey = key; }
  renderFeed(o.recent);
  showMode(o.mode);
}

function showMode(mode) { $("#modeBanner").hidden = mode !== "shadow"; }

let tab = "holds";
const refreshers = { holds: refreshHolds, overview: refreshOverview, audit: refreshAudit, agents: refreshAgents, reports: refreshReports };
function selectTab(nextTab) {
  if (!refreshers[nextTab]) return;
  tab = nextTab;
  document.querySelectorAll("nav [data-tab]").forEach((x) => x.setAttribute("aria-selected", x.dataset.tab === tab));
  document.querySelectorAll(".tab").forEach((s) => (s.hidden = s.id !== `tab-${tab}`));
  refresh();
}
function refresh() { refreshers[tab]().catch((e) => console.error(e)); }
document.querySelectorAll("nav [data-tab]").forEach((b) => (b.onclick = () => selectTab(b.dataset.tab)));
$("#verifyBtn").onclick = () => refreshAudit();
const initHash = (location.hash || "").replace(/^#/, "");
if (refreshers[initHash]) selectTab(initHash);
else refresh();
setInterval(() => {
  refresh();
  if (tab !== "holds") api("/api/summary").then((s) => {
    $("#pendingCount").textContent = s.pending;
    $("#pendingCount").classList.toggle("live", s.pending > 0);
    showChain(s.chain);
    showMode(s.mode);
  }).catch(() => {});
}, 1500);
