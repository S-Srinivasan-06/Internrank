// InternRank front end: plain JS, no build step.
const $ = (s, el = document) => el.querySelector(s);
const state = { query: "", keywords: [], source: "", results: { match: [], needs_verification: [], rejected: [] },
                tab: "match", saved: [], status: null, newIds: new Set() };

const api = async (path, opts = {}) => {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
};
const STOP = new Set("i want a an the for in on of to and with looking find me some any role roles job jobs position positions remote paid work working please that is are internships internship intern interns".split(" "));
// Same rule as the server: every non-stopword term starts a word in the text.
const kwHit = (kw, blob) => { const t = (kw.toLowerCase().match(/[a-z0-9]+/g) || []).filter(x => !STOP.has(x));
  return t.length > 0 && t.every(x => new RegExp("\\b" + x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).test(blob)); };
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const inr = n => "₹" + Math.round(n).toLocaleString("en-IN");
const toast = msg => { const t = document.createElement("div"); t.className = "toast"; t.textContent = msg; document.body.appendChild(t); setTimeout(() => t.remove(), 2600); };
const filters = () => ({ work_mode: $("input[name=work_mode]:checked").value, role_type: $("input[name=role_type]:checked").value });

const COLORS = ["#1f6f5c", "#3b5bdb", "#a3476b", "#b26a00", "#5b4bb7", "#0b7285", "#6b7a2c", "#c2410c"];
const avatar = name => {
  const clean = name.replace(/\(.*?\)/g, "").trim();
  const init = clean.split(/\s+/).slice(0, 2).map(w => w[0]).join("").toUpperCase();
  const col = COLORS[[...clean].reduce((a, c) => a + c.charCodeAt(0), 0) % COLORS.length];
  return `<div class="avatar" style="background:${col}">${esc(init)}</div>`;
};
function daysLeft(iso) {
  if (!iso) return null;
  const d = new Date(iso + "T23:59:59+05:30");
  return Math.ceil((d - new Date()) / 86400000);
}
function fmtDate(iso) {
  return new Date(iso + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}
function payTag(j) {
  if (j.pay_monthly_inr) return `<span class="tag pay"><b>${inr(j.pay_monthly_inr)}</b>/month guaranteed</span>`;
  const label = { upto_only: "Only an 'up to' figure", paid_amount_unknown: "Paid, amount not stated",
                  unclear_period: "Pay period unclear", unknown: "Pay not stated", unpaid: "Unpaid" }[j.pay_status] || "Pay unclear";
  return `<span class="tag pay-unknown">${label}</span>`;
}
function deadlineTag(j) {
  if (!j.deadline) return `<span class="tag">Deadline not stated</span>`;
  const n = daysLeft(j.deadline);
  const cls = n !== null && n <= 3 ? "tag deadline-soon" : "tag";
  const rel = n < 0 ? "closed" : n === 0 ? "today" : n === 1 ? "tomorrow" : `in ${n} days`;
  return `<span class="${cls}">Apply by <b>${fmtDate(j.deadline)}</b> (${rel})</span>`;
}
function srcBadge(j) {
  if (j.is_demo) return `<span class="src src-demo">Demo fixture</span>`;
  const t = { direct: "Direct", ats: "Employer ATS", university: "University", aggregator: "Repost" }[j.source_type];
  return `<span class="src ${j.source_type === "aggregator" ? "src-aggregator" : "src-direct"}">${t}</span>`;
}
function jobCard(j, kind) {
  const isNew = state.newIds.has(j.id) ? `<span class="new-badge">NEW</span>` : "";
  let extra = "";
  if (kind === "match") extra = `<div class="why">Matched: ${j.matched_keywords.map(esc).join(", ")}</div>`;
  if (kind === "needs_verification") extra = `<div class="verify-line">Check before applying: ${j.reasons.map(r => esc(r.rule)).join(", ")}</div>`;
  if (kind === "rejected") extra = `<div class="reject-line">Rejected: ${j.reasons.filter(r => r.result === "fail").map(r => esc(r.detail)).join(" ")}</div>`;
  return `<article class="job ${kind === "rejected" ? "rejected" : ""}" data-id="${j.id}">
    ${avatar(j.company)}
    <div>
      <h4>${esc(j.title)}</h4>
      <div class="co">${esc(j.company)} ${srcBadge(j)}</div>
      <div class="meta">${payTag(j)}<span class="tag">${esc(j.location_summary)}</span>${deadlineTag(j)}
        <span class="tag">${j.role_type === "research" ? "Research" : "Engineering"}</span></div>
      ${extra}
    </div>
    <div class="job-right">${isNew}<span class="score">${esc(j.source_host)}</span></div>
  </article>`;
}

const HELP = {
  match: "Every hard rule passed, with evidence from the posting text. Ranked by keyword relevance (SQLite FTS5, BM25); direct employer postings rank above reposts.",
  needs_verification: "Nothing failed, but at least one rule could not be confirmed from the text: pay, India eligibility, visa or opening status. Check the original posting.",
  saved: "",
};
function render() {
  const r = state.results;
  $("#c-match").textContent = r.match.length;
  $("#c-verify").textContent = r.needs_verification.length;
  $("#c-saved").textContent = state.saved.length;
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t.dataset.tab === state.tab));
  $("#tab-help").textContent = HELP[state.tab];
  const list = $("#list");
  if (state.tab === "saved") {
    list.innerHTML = savedView();
    $("#rejected-wrap").hidden = true;
    return;
  }
  const items = r[state.tab];
  list.innerHTML = items.length ? items.map(j => jobCard(j, state.tab)).join("")
    : `<div class="empty">${state.query ? "Nothing here for this search." : "Search above to see ranked internships."}</div>`;
  const showRej = $("#show-rejected").checked && state.tab === "match" && r.rejected.length;
  $("#rejected-wrap").hidden = !showRej;
  if (showRej) $("#rejected").innerHTML = r.rejected.map(j => jobCard(j, "rejected")).join("");
}

function renderKeywords() {
  $("#kw-box").hidden = !state.keywords.length;
  $("#kw-source").textContent = { llm: "Expanded with Gemini (1 call)", synonym_map: "Expanded with the local synonym map",
                                  edited: "Your edited keywords" }[state.source] || "";
  $("#kw-chips").innerHTML = state.keywords.map((k, i) =>
    `<span class="chip">${esc(k)}<button type="button" data-i="${i}" aria-label="Remove ${esc(k)}">×</button></span>`).join("");
}

async function runSearch(keywords) {
  const q = $("#q").value.trim();
  if (!q) return;
  state.query = q;
  $("#list").innerHTML = `<div class="empty">Searching…</div>`;
  try {
    const res = await api("/api/search", { method: "POST", body: { query: q, keywords, filters: filters() } });
    state.keywords = res.keywords; state.source = res.expansion_source;
    state.results = res; state.newIds = new Set();
    if (state.tab === "saved") state.tab = "match";
    renderKeywords(); render();
  } catch (e) { $("#list").innerHTML = `<div class="empty">Search failed: ${esc(e.message)}</div>`; }
}

// ---------- detail view
async function showDetail(id) {
  const j = await api(`/api/listing/${id}`);
  const f = j.facts, ev = j.eval;
  const icon = { pass: "✓", unknown: "?", fail: "✕" };
  const glancePay = f.pay.monthly_inr ? `${inr(f.pay.monthly_inr)}/month guaranteed`
    : f.pay.status === "upto_only" ? `Up to ${f.pay.currency} ${Number(f.pay.ceiling).toLocaleString()} (minimum not stated)`
    : "Not stated";
  const floor = f.role_type === "research" ? state.status.floors.research : state.status.floors.engineering;
  const start = f.start.summer_2027 === true ? "Summer 2027" : f.start.summer_2027 === false ? (f.start.evidence || "Not summer 2027") : "Not stated";
  const statusLabel = { match: "Match", needs_verification: "Needs verification", rejected: "Rejected" }[j.status];
  const srcType = { direct: "Direct employer", ats: "Employer job board", university: "University or lab", aggregator: "Repost / aggregator" }[j.source_type];
  $("#view-search").hidden = true;
  const v = $("#view-detail"); v.hidden = false;
  v.innerHTML = `
    <a class="back" href="#/">← Back to results</a>
    <div class="detail">
      <div>
        <div class="d-head">${avatar(j.company)}
          <div><span class="status-badge st-${j.status}">${statusLabel}</span>
            <h1>${esc(j.title)}</h1><div class="co">${esc(j.company)} ${j.is_demo ? '<span class="src src-demo">Demo fixture</span>' : ""}</div>
            <div class="d-loc">${esc(j.location_summary)}</div></div>
        </div>
        <div class="notice">A search result is a lead, not proof that the job is live or that you are eligible. Confirm on the original posting before applying.</div>
        <div class="panel"><h2>Why it ${j.status === "rejected" ? "was rejected" : "matched"}</h2>
          ${state.keywords.length ? `<div class="chips" style="margin-bottom:10px">${state.keywords.map(k =>
            `<span class="chip ${kwHit(k, (j.title + " " + j.text).toLowerCase()) ? "" : "plain"}" title="${kwHit(k, (j.title + " " + j.text).toLowerCase()) ? "Found in posting" : "Not found in posting"}">${esc(k)}</span>`).join("")}</div>` : ""}
          <ul class="checks">${ev.checks.map(c => `<li><span class="ic ${c.result}">${icon[c.result]}</span>
            <div><b>${esc(c.rule)}</b>: ${esc(c.detail)}${c.evidence ? `<span class="ev">“${esc(c.evidence)}”</span>` : ""}</div></li>`).join("")}</ul>
        </div>
        <div class="panel"><h2>Posting text</h2><div class="posting">${esc(j.text)}</div>
          <p class="fine">Source: ${esc(j.source || "")} · ${esc(j.source_host)}</p></div>
      </div>
      <aside><div class="panel glance"><h2>At a glance</h2><dl>
        <dt>Stipend</dt><dd>${glancePay}</dd>
        <dt>Floor for this role</dt><dd>${inr(floor)}/month (${f.role_type})</dd>
        <dt>Location requirements</dt><dd>${esc(j.location_summary)}</dd>
        <dt>Apply before</dt><dd>${j.deadline ? fmtDate(j.deadline) : "Not stated"}</dd>
        <dt>Start</dt><dd>${esc(start)}</dd>
        <dt>Visa / work permit</dt><dd>${f.visa.support === true ? "Supported" : f.visa.support === false ? "Not supported" : "Not stated"}</dd>
        <dt>Source</dt><dd>${esc(srcType)}<br><span class="muted">${esc(j.source_host)}</span></dd>
        <dt>First seen</dt><dd>${new Date(j.first_seen).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}</dd>
      </dl><a class="btn btn-primary" href="${esc(j.url)}" target="_blank" rel="noopener">Open original posting ↗</a></div></aside>
    </div>`;
  window.scrollTo(0, 0);
}

// ---------- saved searches
function rel(iso) {
  if (!iso) return "Never";
  const m = Math.round((Date.now() - new Date(iso)) / 60000);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : new Date(iso).toLocaleString("en-IN");
}
function savedView() {
  const note = `<div class="sched-note"><b>Schedules run only while InternRank is running on this computer.</b> If the app is closed at the scheduled time, the search runs the next time you start it that day. A job is only marked new the first time a saved search finds it.</div>`;
  if (!state.saved.length) return note + `<div class="empty">No saved searches yet. Run a search and press “Save this search”.</div>`;
  return note + state.saved.map(s => `
    <div class="saved" data-sid="${s.id}">
      <div class="saved-top"><div><h4>${esc(s.name)}</h4><div class="q">“${esc(s.query)}”</div></div>
        <label class="toggle-inline"><input type="checkbox" class="s-enabled" ${s.enabled ? "checked" : ""}> Daily schedule on</label></div>
      <div class="chips" style="margin-top:8px">${(s.keywords || []).map(k => `<span class="chip plain">${esc(k)}</span>`).join("")}</div>
      <div class="saved-stats">
        <div class="stat"><div class="k">Last run</div><div class="v">${rel(s.last_run_at)}</div></div>
        <div class="stat"><div class="k">New matches</div><div class="v">${s.last_new ?? "–"}</div></div>
        <div class="stat"><div class="k">Matches / verify</div><div class="v">${s.last_matches ?? "–"} / ${s.last_verify ?? "–"}</div></div>
        <div class="stat ${s.last_status === "error" ? "err" : ""}"><div class="k">Errors</div><div class="v">${s.last_status === "error" ? esc(s.last_error) : "None"}</div></div>
      </div>
      <div class="saved-actions">
        <button class="btn btn-primary btn-sm s-run">Run now</button>
        <button class="btn btn-ghost btn-sm s-load">Show results</button>
        <span class="muted" style="font-size:13px">Daily at</span><input type="time" class="s-time" value="${esc(s.schedule_time)}"><span class="muted" style="font-size:13px">IST</span>
        <button class="btn btn-ghost btn-sm s-del" style="margin-left:auto">Delete</button>
      </div>
      ${s.runs && s.runs.length ? `<table class="runs"><tr><th>Run</th><th>Trigger</th><th>Status</th><th>Matches</th><th>Verify</th><th>New</th></tr>
        ${s.runs.map(r => `<tr><td>${rel(r.started_at)}</td><td>${r.trigger === "schedule" ? "Schedule" : "Run now"}</td><td>${r.status === "ok" ? "OK" : "Error: " + esc(r.error)}</td><td>${r.matches}</td><td>${r.verify}</td><td>${(r.new_ids || []).length}</td></tr>`).join("")}</table>` : ""}
    </div>`).join("");
}
async function loadSaved() { state.saved = await api("/api/saved"); render(); }

// ---------- events
$("#search-form").addEventListener("submit", e => { e.preventDefault(); runSearch(null); });
$("#kw-rerun").addEventListener("click", () => runSearch(state.keywords));
$("#kw-chips").addEventListener("click", e => {
  if (e.target.dataset.i !== undefined) { state.keywords.splice(+e.target.dataset.i, 1); state.source = "edited"; renderKeywords(); }
});
$("#kw-add").addEventListener("keydown", e => {
  if (e.key === "Enter" && e.target.value.trim()) { e.preventDefault(); state.keywords.push(e.target.value.trim()); state.source = "edited"; e.target.value = ""; renderKeywords(); }
});
$("#save-search").addEventListener("click", async () => {
  const name = prompt("Name this saved search:", state.query);
  if (!name) return;
  await api("/api/saved", { method: "POST", body: { name, query: state.query, keywords: state.keywords, filters: filters(), schedule_time: state.status.schedule_time } });
  await loadSaved(); toast("Saved. It will run daily at " + state.status.schedule_time + " IST while the app is running.");
});
document.querySelectorAll(".tab").forEach(t => t.addEventListener("click", () => { state.tab = t.dataset.tab; render(); }));
$("#show-rejected").addEventListener("change", render);
document.querySelectorAll("input[name=work_mode],input[name=role_type]").forEach(i => i.addEventListener("change", () => state.query && runSearch(state.keywords)));
$("#list").addEventListener("click", async e => {
  const card = e.target.closest(".job");
  if (card) { location.hash = `#/job/${card.dataset.id}`; return; }
  const box = e.target.closest(".saved"); if (!box) return;
  const sid = +box.dataset.sid, s = state.saved.find(x => x.id === sid);
  if (e.target.classList.contains("s-run")) {
    e.target.textContent = "Running…";
    const r = await api(`/api/saved/${sid}/run`, { method: "POST" });
    toast(r.ok ? `Run complete: ${r.new_ids.length} new, ${r.matches} matches, ${r.needs_verification} to verify` : "Run failed: " + r.error);
    await loadSaved();
  } else if (e.target.classList.contains("s-load")) {
    $("#q").value = s.query; await runSearch(s.keywords);
    const last = (s.runs || [])[0]; state.newIds = new Set(last ? last.new_ids : []); render();
  } else if (e.target.classList.contains("s-del")) {
    if (confirm(`Delete “${s.name}”?`)) { await api(`/api/saved/${sid}`, { method: "DELETE" }); await loadSaved(); }
  }
});
$("#list").addEventListener("change", async e => {
  const box = e.target.closest(".saved"); if (!box) return;
  const sid = +box.dataset.sid;
  if (e.target.classList.contains("s-enabled")) await api(`/api/saved/${sid}`, { method: "PATCH", body: { enabled: e.target.checked } });
  if (e.target.classList.contains("s-time")) await api(`/api/saved/${sid}`, { method: "PATCH", body: { schedule_time: e.target.value } });
  await loadSaved();
});
$("#rejected").addEventListener("click", e => { const c = e.target.closest(".job"); if (c) location.hash = `#/job/${c.dataset.id}`; });

function route() {
  const m = location.hash.match(/^#\/job\/(\d+)/);
  if (m) showDetail(+m[1]);
  else { $("#view-detail").hidden = true; $("#view-search").hidden = false; }
}
window.addEventListener("hashchange", route);

(async function init() {
  state.status = await api("/api/status");
  const s = state.status;
  $("#mode-pill").textContent = s.demo_mode ? "Demo mode" : "Live: Brave Search";
  $("#mode-pill").className = "pill " + (s.demo_mode ? "pill-demo" : "");
  $("#demo-banner").hidden = !s.demo_mode;
  $("#floor-eng").textContent = inr(s.floors.engineering);
  $("#floor-res").textContent = inr(s.floors.research);
  $("#fx-note").textContent = "Foreign pay converted at " + s.fx_note.replace("; edit app/config.py.", ".");
  await loadSaved(); route(); render();
})();
