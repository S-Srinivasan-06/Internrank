// InternRank front end: plain JS, no build step.
const $ = (s, el = document) => el.querySelector(s);
function discoverySource(listing) {
  return ["Remotive", "Arbeitnow", "Jobicy", "Hacker News", "SearXNG"].includes(listing.source) ? listing.source : "";
}

const state = { query: "", keywords: [], source: "", results: { match: [], needs_verification: [], rejected: [] },
                tab: "match", saved: [], status: null, newIds: new Set(),
                inbox: { items: [], total: 0, source: "agent" }, apps: [], lastExport: null, cards: new Map(), tombs: [], synced: false,
                by: localStorage.getItem("ir.by") || "postings", coSort: localStorage.getItem("ir.cosort") || "count",
                openCos: new Set(), coArea: new Map(), fieldNames: new Map(), chipsOpen: localStorage.getItem("ir.chips") === "open", countryNames: new Map(), catalog: null, draft: null };
const STATUSES = ["Saved", "Applied", "OA/Assessment", "Interview", "Offer", "Rejected", "Ghosted", "Withdrawn"];

// Small line icons (one colour, currentColor), instead of text glyphs.
const svg = d => `<svg viewBox="0 0 12 12" width="11" height="11" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
const IC = {
  pass: svg('<path d="M2.5 6.3l2.3 2.3 4.7-5"/>'),
  fail: svg('<path d="M3.2 3.2l5.6 5.6M8.8 3.2l-5.6 5.6"/>'),
  unknown: svg('<path d="M4.6 4.5a1.5 1.5 0 1 1 2.2 1.3c-.5.3-.8.6-.8 1.2"/><circle cx="6" cy="9.1" r=".35" fill="currentColor"/>'),
  warn: svg('<path d="M6 2.8v3.8"/><circle cx="6" cy="9" r=".35" fill="currentColor"/>'),
  info: svg('<circle cx="6" cy="3.2" r=".35" fill="currentColor"/><path d="M6 5.4v3.8"/>'),
};
IC.x = IC.fail;
let accessToken = "";
let resumeIntent = 0;
const authorization = () => accessToken ? { Authorization: "Bearer " + accessToken } : {};

const api = async (path, opts = {}) => {
  const r = await fetch(path, { headers: { "Content-Type": "application/json", ...authorization() }, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined });
  if (!r.ok) { const d = (await r.json().catch(() => ({}))).detail;
    const error = new Error(Array.isArray(d) ? d.map(x => `${x.loc.at(-1)}: ${x.msg}`).join("; ") : d || r.statusText);
    error.status = r.status;
    throw error;
  }
  return r.json();
};
const STOP = new Set("i want a an the for in on of to and with looking find me some any role roles job jobs position positions remote paid work working please that is are internships internship intern interns".split(" "));
// Same rule as the server: every non-stopword term starts a word in the text; short ones must be whole words.
const EXACT_TERMS = new Set(["quant", "ai", "ml", "cv", "nlp", "llm", "java", "go", "r"]);
const kwHit = (kw, blob) => { const t = (kw.toLowerCase().match(/[a-z0-9]+/g) || []).filter(x => !STOP.has(x));
  return t.length > 0 && t.every(x => new RegExp("\\b" + x + (EXACT_TERMS.has(x) ? "\\b" : "")).test(blob)); };
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const inr = n => "₹" + Math.round(n).toLocaleString("en-IN");
const toast = msg => { const t = document.createElement("div"); t.className = "toast"; t.textContent = msg; document.body.appendChild(t); setTimeout(() => t.remove(), 2600); };
// Search sends no filters of its own: the server uses the ones saved from the Filters panel.
const filters = () => state.status?.hosted ? state.filters : {};

// calendar days on this device: today is 0, tomorrow 1, yesterday -1
const localDay = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const dayOf = iso => { if (!iso) return null; if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso;
  const d = new Date(iso); return isNaN(d) ? null : localDay(d); };
function daysLeft(iso) {
  const day = dayOf(iso); if (!day) return null;
  return Math.round((Date.parse(day) - Date.parse(localDay(new Date()))) / 86400000);
}
function fmtDate(iso) {
  return new Date(iso + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}
const ARROW = `<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M3 8h10M9 4l4 4-4 4" stroke="currentColor" stroke-width="1.6" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const demoBadge = j => j.is_demo ? `<span class="src-demo">Demo</span>` : "";
// every card says when it was posted and when it closes; N/A when the posting doesn't
function dayWord(iso) {
  const n = daysLeft(iso);
  return n === null ? "N/A" : n === 0 ? "Today" : n === 1 ? "Tomorrow" : n === -1 ? "Yesterday" : fmtDate(dayOf(iso));
}
function dateLine(j) {
  const item = (label, iso, urgent) => `<span${urgent ? ' class="soon"' : ""}>${label}: <b>${esc(dayWord(iso))}</b></span>`;
  const posted = daysLeft(j.published_at), left = daysLeft(j.deadline);
  return [item("Posted", j.published_at, posted === 0 || posted === -1),
    daysLeft(j.opens_at) > 0 ? item("Opens", j.opens_at, false) : "",
    item(left < 0 ? "Closed" : "Closes", j.deadline, left === 0 || left === 1)].join("");
}
const regionNames = typeof Intl.DisplayNames === "function" ? new Intl.DisplayNames(["en"], { type: "region" }) : null;
const regionName = c => state.countryNames.get(c) || (/^[A-Z]{2}$/.test(c) && regionNames?.of(c)) || c;
const few = (list, n) => list.slice(0, n).join(", ") + (list.length > n ? ` +${list.length - n}` : "");
// only what the posting actually states, in one line
function factLine(j, others) {
  const facts = [], add = (text, cls = "") => facts.push(`<span${cls ? ` class="${cls}"` : ""}>${text}</span>`);
  if (MODES[j.work_mode]) add(MODES[j.work_mode]);
  const cities = [...new Set((j.places || []).map(p => p.city).filter(Boolean))], countries = (j.countries || []).map(regionName);
  if (cities.length) add(esc(few(cities, 2)));
  if (countries.length) add(esc(few(countries, 2)));
  const pay = j.pay_text || (j.pay_monthly_inr ? `${inr(j.pay_monthly_inr)}/month` : "");
  if (pay) add(`Pay: <b>${esc(pay)}</b>`, "pay");
  else if (j.pay_status === "paid_amount_unknown") add("Paid");
  else if (j.pay_status === "unpaid") add("Unpaid");
  if (j.duration_months) add(`About ${esc(j.duration_months)} months`);
  if ((j.skills || []).length) add(`${j.skills_required ? "Required" : "Skills"}: <b>${esc(few(j.skills, 6))}</b>`);
  if ((j.degree || []).length) add(`Degree: ${esc(j.degree.join(", "))}`);
  if (others) add(`${others} other application${others > 1 ? "s" : ""} here`);
  return facts.join("");
}
function jobCard(j, kind) {
  const app = appFor(j), others = otherAppsAt(j, app);
  const isNew = state.newIds.has(j.id) ? `<span class="new-badge">NEW</span>` : "<span></span>";
  let note = "";
  if (kind === "inbox") kind = j.status;
  if (kind === "match" && (j.matched_keywords || []).length) note = `<div class="note">Matched ${j.matched_keywords.map(esc).join(", ")}</div>`;
  // what this search needs confirmed, in the posting's own terms ("Hybrid work mode unconfirmed")
  if (kind === "needs_verification") note = `<div class="note verify">To verify: ${j.reasons.filter(r => r.result !== "fail")
    .map(r => esc(r.result === "unknown" && /unconfirmed|not stated/.test(r.detail || "") ? r.detail : r.rule)).join(" · ")}</div>`;
  if (kind === "rejected") note = `<div class="note reject">${j.reasons.filter(r => r.result === "fail").map(r => esc(r.detail)).join(" ")}</div>`;
  const facts = factLine(j, others), about = j.about || j.company_about;
  return `<article class="job ${kind === "rejected" ? "rejected" : ""}" data-id="${j.id}" data-url="${esc(j.url)}">
    <div>
      <h4>${esc(j.title)}</h4>${j.gone_at ? `<span class="tag gone" title="The job board stopped listing it ${esc(fmtDate(j.gone_at.slice(0, 10)))}">Taken down</span>` : ""}
      <div class="co">${esc(j.company)} <span class="host">· ${esc(discoverySource(j) || j.source_host)}</span>${demoBadge(j)}</div>
      ${about ? `<p class="about" title="${esc(about)}">${esc(about)}</p>` : ""}
      ${facts ? `<div class="facts">${facts}</div>` : ""}
      <div class="facts dates">${dateLine(j)}</div>
      ${note}
    </div>
    <div class="job-side">${isNew}<label class="apply-mark" title="Tick when you have applied"><input type="checkbox" class="applied-box" ${app ? "checked" : ""}> ${app ? `Applied${app.applied_on ? " · " + esc(fmtShort(app.applied_on)) : ""}` : "Applied"}</label><span class="arrow">${ARROW}</span></div>
  </article>`;
}
const fmtShort = iso => new Date(iso.slice(0, 10) + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short" });

// ---------- applications: the server tracker locally; this browser's storage on the public site
const urlKey = u => String(u || "").replace(/^https?:\/\/(www\.)?/i, "").replace(/[?#].*$/, "").replace(/\/+$/, "").toLowerCase();
const coKey = c => String(c || "").toLowerCase().replace(/\(.*?\)|[^a-z0-9]+/g, "");
const browserApps = () => { try { return JSON.parse(localStorage.getItem("ir.apps") || "[]"); } catch { return []; } };
// removals are kept as "deleted" entries so another device can't bring them back
function setApps(list) { state.apps = list.filter(a => !a.deleted); state.tombs = list.filter(a => a.deleted); }
const allApps = () => [...state.apps, ...state.tombs];
let syncTimer = null;
function saveHostedApps() {
  if (!state.synced) return localStorage.setItem("ir.apps", JSON.stringify(allApps()));
  clearTimeout(syncTimer); syncTimer = setTimeout(syncApps, 600);
}
function dropApp(a) { state.apps = state.apps.filter(x => x !== a); state.tombs.push({ ...a, deleted: true, updated: Date.now() }); saveHostedApps(); render(true); }
async function syncApps() {
  if (!accessToken) return;
  const token = accessToken;
  const local = state.synced ? allApps() : [...allApps(), ...browserApps()];
  try {
    const r = await api("/api/account/applications", { method: "PUT", body: { items: local.map(a => ({ ...a, updated: a.updated || a.id || 0 })) } });
    if (token !== accessToken) return;
    setApps(r.items); state.synced = true; state.syncError = false; localStorage.removeItem("ir.apps");
  } catch (e) {                                          // not set up yet, or offline: keep it in this browser
    if (token !== accessToken) return;
    state.synced = false; state.syncError = true; localStorage.setItem("ir.apps", JSON.stringify(allApps()));
  }
  render(true);
}
function appFor(j) {
  const k = urlKey(j.url);
  return state.apps.find(a => (a.listing_id && a.listing_id === j.id && !state.status?.hosted) || (a.url && urlKey(a.url) === k));
}
function otherAppsAt(j, own) { const c = coKey(j.company); return state.apps.filter(a => a !== own && coKey(a.company) === c).length; }
// on the public site an application is saved to your account, so ticking it asks you to sign in first
const needsLogin = () => !!state.status?.accounts && !accessToken;
function askLogin(job, text) {
  state.pendingMark = job || null;
  accountMode(false);
  message("#account-message", text || (job ? `Sign in to save your application for ${job.title}.` : "Sign in to save your applications."));
  $("#login-sheet").showModal(); $("#account-email").focus();
}
async function markApplied(j) {
  if (needsLogin()) { render(true); return askLogin(j); }
  if (state.status?.hosted) {
    const today = new Date().toISOString().slice(0, 10);
    state.apps.push({ id: Date.now(), company: j.company, role: j.title, url: j.url, status: "Applied", applied_on: today,
                      next_step: "", next_date: "", history: [{ status: "Applied", at: today }], updated: Date.now() });
    saveHostedApps(); render(true); toast(`Marked applied: ${j.title}`); return;
  }
  try { const r = await api("/api/applications", { method: "POST", body: { listing_id: j.id } }); state.lastExport = r.export; await loadApps(); }
  catch (e) { toast("Not saved: " + e.message); render(true); }
}
async function unmarkApplied(a) {
  if (!confirm(`Remove “${a.role}” at ${a.company} from your applications?`)) { render(true); return; }
  if (state.status?.hosted) return dropApp(a);
  const r = await api(`/api/applications/${a.id}`, { method: "DELETE" }); state.lastExport = r.export; await loadApps();
}

const HELP = {
  match: "Every filter you set is confirmed by the posting. Ranked by your sort; on ties, direct postings come first.",
  needs_verification: "Nothing failed, but the posting doesn't say enough to confirm a filter you set. The reason is on each card.",
  saved: "Runs daily while the app is open. If it was closed at run time, it catches up on next start.",
  inbox: "Postings sent by your agents, newest first, with your filters applied.",
  applied: "Everything you have applied to. The spreadsheet is rewritten after every change.",
};

// ---------- inbox (stored listings) and applied (tracker)
async function loadInbox(more = false) {
  const off = more ? state.inbox.items.length : 0;
  const r = await api(`/api/listings?source=${state.inbox.source}&limit=50&offset=${off}`);
  state.inbox = { ...state.inbox, items: more ? state.inbox.items.concat(r.items) : r.items, total: r.total };
  render();
}
async function loadApps() {
  if (state.status?.hosted) setApps(browserApps()); else state.apps = await api("/api/applications");
  render();
}
function inboxView() {
  const { items, total, source } = state.inbox;
  const pick = `<div class="inbox-src seg"><label><input type="radio" name="inbox-src" value="agent" ${source === "agent" ? "checked" : ""}><span>From agents</span></label>
    <label><input type="radio" name="inbox-src" value="any" ${source === "any" ? "checked" : ""}><span>Everything stored</span></label></div>`;
  if (!items.length) return pick + `<div class="empty">${source === "agent" ? "Nothing from agents yet. See docs/AGENT_INGEST.md to connect one." : "Nothing stored yet."}</div>`;
  return pick + items.map(j => jobCard(j, "inbox")).join("")
    + (items.length < total ? `<button class="btn btn-sm more" id="inbox-more">Show more (${total - items.length})</button>` : "");
}
const exportNote = () => { const e = state.lastExport; if (!e) return "";
  return e.ok ? `<p class="fine">Spreadsheet updated: ${esc(e.rows)} row${e.rows === 1 ? "" : "s"}.</p>` : `<p class="fine err">${esc(e.error)}</p>`; };
function appliedView() {
  const add = `<form id="app-add" class="app-add" autocomplete="off">
    <input name="company" placeholder="Company" required maxlength="120" aria-label="Company">
    <input name="role" placeholder="Role" required maxlength="200" aria-label="Role">
    <input name="url" type="url" placeholder="https://… (optional)" maxlength="2000" aria-label="Posting URL">
    <button class="btn btn-sm btn-primary">Add</button></form>`;
  const today = new Date().toISOString().slice(0, 10);
  const stale = a => a.stale ?? (a.status === "Applied" && a.applied_on && (Date.now() - new Date(a.applied_on)) > 21 * 864e5);
  const row = a => `<div class="app-row${stale(a) ? " stale" : ""}" data-aid="${a.id}">
      <div class="app-main"><b>${a.listing_id && !state.status?.hosted ? `<a href="#/job/${a.listing_id}">${esc(a.role)}</a>` : a.url ? `<a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.role)}</a>` : esc(a.role)}</b>
        <span class="co">${esc(a.company)}${a.applied_on ? ` · applied ${fmtDate(a.applied_on)}` : ""}</span>
        ${stale(a) ? `<span class="ghost" title="Applied, and no update for over 21 days">Ghosted?</span>` : ""}${a.listing_gone ? `<span class="tag gone">Posting taken down</span>` : ""}</div>
      <select class="a-status" aria-label="Status">${STATUSES.map(s => `<option${s === a.status ? " selected" : ""}>${esc(s)}</option>`).join("")}</select>
      <input class="a-next" value="${esc(a.next_step || "")}" placeholder="Next step" maxlength="200" aria-label="Next step">
      <input class="a-date" type="date" value="${esc(a.next_date || "")}" aria-label="Next date">
      <button class="icon-btn a-del" aria-label="Remove ${esc(a.company)} ${esc(a.role)}">${IC.x}</button>
    </div>`;
  // what needs attention first: an overdue or upcoming next date, then the most recently applied
  const when = a => a.next_date ? (a.next_date < today ? "0" : "1") + a.next_date : "2" + String(9e12 - new Date(a.applied_on || 0));
  const groups = {};
  for (const a of [...state.apps].sort((x, y) => when(x) < when(y) ? -1 : 1)) (groups[coKey(a.company)] ||= []).push(a);
  const companies = Object.values(groups).sort((x, y) => when(x[0]) < when(y[0]) ? -1 : 1);
  const html = companies.map(list => { const next = list.find(a => a.next_date);
    return `<details class="app-co" open><summary><b>${esc(list[0].company)}</b><span class="muted">${list.length} application${list.length > 1 ? "s" : ""}${next ? ` · Next: ${esc(next.next_step || next.role)} · ${esc(fmtShort(next.next_date))}${next.next_date < today ? " (overdue)" : ""}` : ""}</span></summary>${list.map(row).join("")}</details>`; }).join("");
  const where = !state.status?.hosted ? "" : `<p class="fine">${state.synced ? "Saved to your account, so it follows you between devices." :
    state.syncError ? "Account sync isn't available right now: saved in this browser." :
    `Saved in this browser only.${state.status.accounts ? " Sign in to keep it across devices." : ""}`}</p>`;
  return add + where + (html || `<div class="empty">No applications yet. Tick “Applied” on a posting, or add one above.</div>`) + exportNote();
}
async function patchApp(aid, body) {
  const a = state.apps.find(x => x.id === aid), before = { ...a };
  if (state.status?.hosted) {
    if (body.status && body.status !== a.status) (a.history ||= []).push({ status: body.status, at: new Date().toISOString().slice(0, 10) });
    Object.assign(a, body, { updated: Date.now() }); saveHostedApps(); render(true); return;
  }
  Object.assign(a, body); render(true);                   // optimistic: show it now, undo if the server refuses
  try { const r = await api(`/api/applications/${aid}`, { method: "PATCH", body });
        Object.assign(a, r.application); state.lastExport = r.export; render(true); }
  catch (e) { Object.assign(a, before); render(true); toast("Not saved: " + e.message); }
}
function render(quiet = false) {
  document.querySelector(".view-by").hidden = !["match", "needs_verification"].includes(state.tab);
  $("#co-sort").hidden = state.by !== "companies";
  const r = state.results;
  $("#c-match").textContent = r.totals?.match ?? r.match.length;
  $("#c-verify").textContent = r.totals?.needs_verification ?? r.needs_verification.length;
  $("#c-saved").textContent = state.saved.length;
  $("#c-inbox").textContent = state.inbox.total;
  $("#c-applied").textContent = state.apps.length;
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t.dataset.tab === state.tab));
  const total = r.totals?.[state.tab];
  const shown = Math.min(r[state.tab]?.length || 0, 50);
  $("#tab-help").textContent = total > shown ? "Showing " + shown + " of " + total + " from configured sources."
    : state.tab === "applied" && state.status?.hosted ? "Everything you have applied to." : HELP[state.tab];
  const w = ["match", "needs_verification"].includes(state.tab) ? (state.warnings || []) : [];
  $("#warnings").hidden = !w.length;
  $("#warnings").innerHTML = w.length ? `<b>Some sources failed</b> (others still searched): ${w.map(esc).join(" · ")}` : "";
  moveInk();
  const list = $("#list");
  const results = ["match", "needs_verification"].includes(state.tab);
  list.classList.toggle("co-grid", results && state.by === "companies" && !!r[state.tab].length && list.getAttribute("aria-busy") !== "true");
  list.classList.toggle("job-grid", results && state.by !== "companies" && !!r[state.tab].length);
  if (!quiet) { list.classList.remove("enter"); void list.offsetWidth; list.classList.add("enter"); }
  $("#search-pages").hidden = true;
  const views = { saved: savedView, inbox: inboxView, applied: appliedView };
  if (views[state.tab]) {
    list.innerHTML = views[state.tab]();
    $("#rejected-wrap").hidden = true;
    return;
  }
  if (list.getAttribute("aria-busy") === "true") { list.innerHTML = skeletonRows(4); return; }   // a search is still loading
  const pages = Math.max(1, Math.ceil(r[state.tab].length / 50));
  state.page = Math.min(state.page || 1, pages);
  const start = (state.page - 1) * 50;
  const items = r[state.tab].slice(start, start + 50);
  $("#search-pages").hidden = pages < 2;
  $("#page-previous").disabled = state.page === 1;
  $("#page-next").disabled = state.page === pages;
  $("#page-position").textContent = "Page " + state.page + " of " + pages;
  if (total > 50) $("#tab-help").textContent = "Showing " + (start + 1) + "-" + (start + items.length) + " of " + total + ".";
  state.cards = new Map(r[state.tab].map(j => [String(j.id), j]));
  const nVerify = r.totals?.needs_verification ?? r.needs_verification.length;

  const empty = !state.query
    ? `Search above or <button type="button" class="btn btn-sm" data-act="reference">browse all postings</button>.`
    : state.tab === "match" && nVerify
      ? `No confirmed matches. ${nVerify} posting${nVerify > 1 ? "s don't" : " doesn't"} say enough to confirm your filters.<br><button type="button" class="btn btn-sm" data-act="verify">Review ${nVerify} lead${nVerify > 1 ? "s" : ""}</button>`
      : (state.filterSettings?.active ? `Nothing passes these filters. <button type="button" class="btn btn-sm" data-act="clear">Clear all filters</button>` : "Nothing found for this search. Try broader words.");
  list.innerHTML = items.length ? items.map(j => jobCard(j, state.tab)).join("") : `<div class="empty">${empty}</div>`;
  if (state.by === "companies" && r[state.tab].length) { for (const j of r[state.tab]) state.cards.set(String(j.id), j); companiesView(list, r); }
  const showRej = $("#show-rejected").checked && state.tab === "match" && r.rejected.length > start;
  $("#rejected-wrap").hidden = !showRej;
  if (showRej) { $("#rejected").innerHTML = r.rejected.slice(start, start + 50).map(j => jobCard(j, "rejected")).join("");
                 for (const j of r.rejected) state.cards.set(String(j.id), j); }
}

// what a role is about, read from its title; the first areas that fit, most specific first
const ROLE_AREAS = [
  ["Machine learning", /machine learning|\bml(ops)?\b|\bai\b|artificial intelligence|deep learning|\bllm|language model|\bnlp\b|computer vision|perception/i],
  ["Data", /\bdata\b|analytics|analyst|business intelligence/i],
  ["Backend", /back[- ]?end|\bapi\b|server[- ]side|distributed system|database/i],
  ["Frontend", /front[- ]?end|\bui\b|web (developer|engineer)|\breact\b/i],
  ["Full stack", /full[- ]?stack/i],
  ["Mobile", /\bios\b|android|mobile/i],
  ["Cloud and DevOps", /cloud|devops|\bsre\b|reliability|infrastructure|platform|network/i],
  ["Security", /secur|privacy|cryptograph/i],
  ["QA and testing", /\bqa\b|\btest(ing)?\b|quality/i],
  ["Hardware", /hardware|embedded|firmware|\bfpga\b|\basic\b|silicon|electrical|circuit|\brf\b|\bchip/i],
  ["Robotics and autonomy", /robot|autonom|controls?\b|mechatronic/i],
  ["Mechanical and civil", /mechanical|civil|manufactur|aerospace|propulsion|structur|thermal|chemical/i],
  ["Software", /software|developer|programm|\bswe\b|\bsde\b|\bc\+\+|python|java\b/i],
  ["Quant and trading", /quant|trad(ing|er)\b/i],
  ["Product", /product (manag|intern|owner|strategy)|program manag|project manag|strategy/i],
  ["Design", /design(er)?\b|\bux\b|user experience/i],
  ["Marketing and sales", /marketing|sales|growth|content|communications|brand|business develop|account (exec|manag)|go-to-market/i],
  ["Finance", /financ|invest|banking|capital markets|\btax\b|audit|accounting|controller|\brisk\b|econom|private equity|fund admin/i],
  ["People and legal", /legal|counsel|policy|recruit|talent|\bhr\b|human resources|people|compliance|affairs/i],
  ["Operations", /operations|supply chain|logistics|support|customer|sourcing|procurement|process improvement|workplace|safety/i],
  ["Systems and IT", /\b([Ss]ystems?|SYSTEMS?|IT)\b|[Ii]nformation [Tt]echnology|[Ii]ntegration|[Aa]utomation|[Ss]olutions [Ee]ngineer/],
  ["Research", /research|scientist/i],
];
const areasOf = j => {
  if ((j.fields || []).length) return j.fields.map(fieldName);
  const found = ROLE_AREAS.filter(([, re]) => re.test(j.title || "")).map(([name]) => name);
  if (!found.length && j.role_type === "research") found.push("Research");   // "MS/PhD" in a title is a degree, not an area
  return found.length ? found.slice(0, 3) : ["Other roles"];
};
const countBy = (jobs, keys) => {
  const n = new Map();
  for (const j of jobs) for (const k of new Set(keys(j))) n.set(k, (n.get(k) || 0) + 1);
  return [...n].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
};
const MODES = { remote: "Remote", onsite: "On-site", hybrid: "Hybrid" };
const initials = name => String(name || "?").replace(/\(.*?\)/g, "").split(/[^\p{L}\p{N}]+/u).filter(Boolean).slice(0, 2).map(w => w[0]).join("").toUpperCase() || "?";

function companyCard(k, jobs, also, mine) {
  const name = jobs[0].company;
  const counts = state.tab === "match" ? `${jobs.length} matching posting${jobs.length > 1 ? "s" : ""}${also ? ` · ${also} to verify` : ""}`
    : `${jobs.length} to verify${also ? ` · ${also} matching` : ""}`;
  const areas = countBy(jobs, areasOf);
  const picked = areas.some(([a]) => a === state.coArea.get(k)) ? state.coArea.get(k) : null;
  const areaTag = ([a, n]) => `<button type="button" class="chip co-area" data-co-area="${esc(a)}" aria-pressed="${a === picked}">${esc(a)} <b>${n}</b></button>`;
  const modes = countBy(jobs, j => MODES[j.work_mode] ? [MODES[j.work_mode]] : []).map(([m, n]) => `${m} ${n}`);
  const countries = countBy(jobs, j => j.countries || []).map(([c]) => regionName(c));
  const facts = [...modes, ...countries.slice(0, 2), ...(countries.length > 2 ? [`+${countries.length - 2} countries`] : [])];
  const today = new Date().toISOString().slice(0, 10);
  const next = jobs.map(j => j.deadline).filter(d => d && d >= today).sort()[0];
  const shown = picked ? jobs.filter(j => areasOf(j).includes(picked)) : jobs;
  const open = state.openCos.has(k);
  const what = jobs.map(j => j.company_about).find(Boolean);
  const tech = countBy(jobs, j => j.skills || []).slice(0, 5).map(([s]) => s);
  return `<details class="co-card" data-co="${esc(k)}" ${open ? "open" : ""}><summary>
    <span class="avatar av-${[...k].reduce((n, c) => n + c.charCodeAt(0), 0) % 4}" aria-hidden="true">${esc(initials(name))}</span>
    <b class="co-name">${esc(name)}</b>
    <span class="co-counts">${counts}${mine ? ` · ${mine} application${mine > 1 ? "s" : ""}` : ""}${next ? ` · next deadline ${esc(fmtShort(next))}` : ""}</span>
    ${what ? `<span class="co-about" title="${esc(what)}">${esc(what)}</span>` : ""}
    ${tech.length ? `<span class="co-tech">Skills: <b>${esc(tech.join(", "))}</b></span>` : ""}
    <span class="co-tags">${areas.slice(0, 5).map(areaTag).join("")}${areas.length > 5 ? `<span class="tag">+${areas.length - 5} more areas</span>` : ""}</span>
    ${facts.length ? `<span class="facts">${facts.map(f => `<span>${esc(f)}</span>`).join("")}</span>` : ""}
    <span class="co-open">${open ? "Hide" : "Show"} ${jobs.length > 1 ? "postings" : "posting"}</span></summary>
    ${open ? `<div class="co-jobs">${picked ? `<p class="fine">${shown.length} of ${jobs.length}: ${esc(picked)}. Select the tag again to see all.</p>` : ""}${shown.map(j => jobCard(j, state.tab)).join("")}</div>` : ""}</details>`;
}

// the same results grouped by employer
function companiesView(list, r) {
  const other = state.tab === "match" ? "needs_verification" : "match";
  const groups = new Map();
  for (const j of r[state.tab]) { const k = coKey(j.company); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(j); }
  const today = new Date().toISOString().slice(0, 10);
  const nearest = jobs => jobs.map(j => j.deadline).filter(d => d && d >= today).sort()[0] || "9999";
  const rows = [...groups.entries()].sort(([, a], [, b]) => {
    const byName = a[0].company.localeCompare(b[0].company);
    if (state.coSort === "name") return byName;
    if (state.coSort === "deadline") return nearest(a).localeCompare(nearest(b)) || byName;
    return b.length - a.length || byName;
  });
  const pages = Math.max(1, Math.ceil(rows.length / 50));
  state.page = Math.min(state.page || 1, pages);
  $("#search-pages").hidden = pages < 2; $("#page-previous").disabled = state.page === 1; $("#page-next").disabled = state.page === pages;
  $("#page-position").textContent = "Page " + state.page + " of " + pages;
  $("#tab-help").textContent = `${rows.length} employer${rows.length > 1 ? "s" : ""}, ${r[state.tab].length} postings.`;
  list.innerHTML = rows.slice((state.page - 1) * 50, state.page * 50).map(([k, jobs]) => {
    const also = r[other].filter(j => coKey(j.company) === k).length;
    const mine = state.apps.filter(a => coKey(a.company) === k).length;
    const ordered = state.coSort === "deadline" ? [...jobs].sort((a, b) => nearest([a]).localeCompare(nearest([b]))) : jobs;
    return companyCard(k, ordered, also, mine);
  }).join("");
}

// active filters as removable chips (the same count as the Filters button), with Clear all filters
function filterChips() {
  const s = state.filterSettings; if (!s) return;
  const f = state.filters, d = s.defaults, form = $("#filters"), chips = [];
  const text = el => (el.dataset.label || el.closest("label")?.querySelector("span:last-child")?.textContent || el.closest("label")?.textContent || "").trim();
  const list = v => Array.isArray(v) ? v : v && v !== "any" ? [v] : [];
  for (const k of Object.keys(d)) {
    if (["sort", "strict", "hide_removed"].includes(k) || JSON.stringify(f[k]) === JSON.stringify(d[k])) continue;
    if (k === "countries" || k === "places" || k === "fields") {
      for (const v of f[k]) chips.push({ label: k === "countries" ? countryName(v) : k === "fields" ? fieldName(v) : v.split("|")[0], k, v: f[k].filter(x => x !== v) });
      continue;
    }
    const els = [...form.querySelectorAll(`[data-f="${k}"]`)];
    if (!els.length) continue;
    const el = els[0];
    if (["work_mode", "role_type", "source_types"].includes(k)) {
      for (const v of list(f[k])) { const box = els.find(e => e.value === v);
        chips.push({ label: box ? text(box) : v, k, v: (() => { const rest = list(f[k]).filter(x => x !== v); return k === "source_types" ? rest : rest.length ? rest : "any"; })() }); }
    } else if (el.type === "radio") chips.push({ label: text(els.find(e => e.value === f[k]) || el), k, v: d[k] });
    else if (el.type === "checkbox") chips.push({ label: text(el), k, v: d[k] });
    else if (el.type === "number") chips.push({ label: `${el.closest("label").firstChild.textContent.replace(", min ₹/mo", "").trim()} ≥ ${inr(f[k])}/mo`, k, v: 0 });
    else if (el.tagName === "SELECT") chips.push({ label: `${el.closest("label").querySelector(".field-label")?.textContent || ""}: ${el.selectedOptions[0]?.textContent || f[k]}`, k, v: d[k] });
    else chips.push({ label: `${el.closest("label").firstChild.textContent.trim()}: ${f[k]}`, k, v: d[k] });
  }
  state.chipList = chips;
  for (const id of ["#f-count", "#f-count-m"]) { $(id).textContent = chips.length; $(id).classList.toggle("on", chips.length > 0); }
  const box = $("#active-chips");
  box.hidden = !chips.length;
  const extra = chips.length - CHIPS_SHOWN;            // the rest fold away behind "+N more"
  box.classList.toggle("folded", extra > 1 && !state.chipsOpen);
  box.innerHTML = chips.map((c, i) => `<span class="chip${extra > 1 && i >= CHIPS_SHOWN ? " over" : ""}">${esc(c.label)}<button type="button" data-chip="${i}" aria-label="Remove ${esc(c.label)}">${IC.x}</button></span>`).join("")
    + (extra > 1 ? `<button type="button" class="chip chip-more" data-act="chips" aria-expanded="${!!state.chipsOpen}">${state.chipsOpen ? "Show fewer" : `+${extra} more`}</button>` : "")
    + (chips.length ? `<button type="button" class="link-btn" data-act="clear">Clear all filters</button>` : "");
}
const CHIPS_SHOWN = 4;

// placeholder cards with the same shape as real ones, so the page doesn't jump when results arrive
const skeletonRows = n => Array.from({ length: n }, () => `<div class="job skel-card" aria-hidden="true"><div class="avatar skel-box"></div>
  <div><div class="skel" style="width:55%"></div><div class="skel short" style="width:35%"></div><div class="skel" style="width:70%"></div></div><span></span></div>`).join("");

function moveInk() {
  const t = $(".tab.active"), ink = $(".tab-ink"); if (!t || !ink) return;
  ink.style.width = t.offsetWidth + "px"; ink.style.transform = `translateX(${t.offsetLeft}px)`;
}
window.addEventListener("resize", moveInk);
document.fonts && document.fonts.ready.then(moveInk);
function renderKeywords() {
  $("#kw-box").hidden = !state.keywords.length && !Object.keys(state.results.from_query || {}).length;
  $("#kw-source").textContent = (state.results.semantic ? "Searched by words and meaning. " : "") + ({ llm: "AI-expanded keywords and filters",
                                  synonym_map: "Expanded with local synonyms", edited: "Edited by you" }[state.source] || "");
  const fq = state.results.from_query || {};
  const LABEL = { work_mode: { remote: "Remote only", onsite: "On-site only", hybrid: "Hybrid only" },
                  country: { india: "In India", outside_india: "Abroad" } };
  const bits = Object.entries(fq).map(([k, v]) => (LABEL[k] || {})[v] || { paid_only: "Paid only", remote_india: "Remote, open to India" }[k]).filter(Boolean);
  $("#kw-intent").hidden = !bits.length;
  $("#kw-intent").innerHTML = bits.length ? `From your search: <b>${bits.map(esc).join(" · ")}</b> <button type="button" class="link-btn" id="kw-intent-drop">Ignore</button>` : "";
  $("#kw-chips").innerHTML = state.keywords.map((k, i) =>
    `<span class="chip">${esc(k)}<button type="button" data-i="${i}" aria-label="Remove ${esc(k)}">${IC.x}</button></span>`).join("");
}

let searchRequest = 0;
async function runSearch(keywords, ignoreIntent = false, referenceOnly = false) {
  const q = referenceOnly ? "Reference list" : $("#q").value.trim();
  if (!q && !referenceOnly) return runSearch(null, true, true);
  const token = accessToken;
  const requestId = ++searchRequest;
  state.query = q;
  state.view = referenceOnly ? "reference" : "search";
  writeUrl();
  $("#browse-note").hidden = true;
  $("#list").innerHTML = skeletonRows(4);
  $("#list").setAttribute("aria-busy", "true");
  try {
    const res = await api("/api/search", { method: "POST", body: { query: referenceOnly ? "" : q, keywords, use_llm: false, filters: { ...filters(), availability: state.stage }, ignore_intent: ignoreIntent, reference_only: false, snapshot: true, title_only: state.titleOnly } });
    if (token !== accessToken || requestId !== searchRequest) return;
    state.page = 1;
    state.keywords = res.keywords; state.source = res.expansion_source;
    $("#browse-note").textContent = "Showing available listings with your filters.";
    $("#browse-note").hidden = !res.browse || referenceOnly;
    state.results = res; state.newIds = new Set(); state.warnings = res.warnings || [];
    if (!state.draft) renderLocations();
    if (state.tab === "saved") state.tab = "match";
    $("#list").removeAttribute("aria-busy");
    renderKeywords(); render();
  } catch (e) {
    if (token !== accessToken || requestId !== searchRequest) return;
    $("#list").removeAttribute("aria-busy");
    state.results = { match: [], needs_verification: [], rejected: [] }; state.warnings = [];
    render();
    $("#list").innerHTML = `<div class="empty">${esc(e.message.replace(/^Search provider error: /, ""))}
      <div style="margin-top:12px"><button class="btn btn-sm" id="retry-search">Try search again</button></div></div>`;
    $("#retry-search").onclick = () => runSearch(keywords, ignoreIntent, referenceOnly);
  }
}

// ---------- your answers (settle unknowns, correct misreads)
const CHOICES = {
  "Work mode": [["Remote", { mode: "remote" }], ["On-site", { mode: "onsite" }], ["Hybrid", { mode: "hybrid" }]],
  "Location": [["In India", { country: "IN" }], ["Outside India", { country: "OTHER" }]],
  "Paid": [["Paid", { result: "pass" }], ["Unpaid", { result: "fail" }]],
  "Off-campus": [["Open to me", { result: "pass" }], ["Campus only", { result: "fail" }]],
  "Work from India": [["India allowed", { result: "pass" }], ["Not allowed", { result: "fail" }]],
  "Summer start": [["Starts that summer", { result: "pass" }], ["Different dates", { result: "fail" }]],
  "Visa / work permit": [["Supported", { result: "pass" }], ["Not supported", { result: "fail" }]],
  "Open": [["Still open", { result: "pass" }], ["Closed", { result: "fail" }]],
  "Eligible batch": [["I'm eligible", { result: "pass" }], ["Not eligible", { result: "fail" }]],
};
function answerControls(rule) {
  if (rule === "Stipend") return `<form class="ans-amount"><span>₹</span><input type="number" min="0" step="1000" placeholder="guaranteed / month" required>
    <button class="btn btn-sm">Set</button></form>`;
  return (CHOICES[rule] || []).map(([label, v]) => `<button type="button" class="opt" data-v='${esc(JSON.stringify(v))}'>${esc(label)}</button>`).join("");
}
function answerUI(c) {
  if (c.by_user) return `<div class="answer"><span class="you">Set by you</span><button type="button" class="link-btn ans-undo">Undo</button></div>`;
  if (c.result === "unknown") return `<div class="answer"><span class="ask">You checked?</span>${answerControls(c.rule)}</div>`;
  return `<div class="answer quiet"><button type="button" class="link-btn ans-wrong">Wrong?</button><span class="fix" hidden>${answerControls(c.rule)}</span></div>`;
}
async function answer(rule, value) {
  const id = +location.hash.match(/job\/(\d+)/)[1];
  const li = $(`#view-detail li[data-rule="${CSS.escape(rule)}"]`);
  const before = li && li.innerHTML;
  if (li && value) {                       // optimistic: show the answer now, the server confirms in the background
    const res = value.result || "pass";
    li.querySelector(".ic").className = `ic ${res}`; li.querySelector(".ic").innerHTML = IC[res];
    li.querySelector(".answer").innerHTML = `<span class="you">Set by you</span><span class="fine">saving…</span>`;
  }
  try {
    await api(`/api/listing/${id}/override`, { method: "PUT", body: { rule, value } });
  } catch (e) {
    if (li) li.innerHTML = before;
    toast("Not saved: " + e.message); return;
  }
  state.dirty = true;
  const y = window.scrollY; await showDetail(id); window.scrollTo(0, y);
  toast(value === null ? "Answer removed" : "Saved. This listing keeps your answer on future runs.");
}

// ---------- keyboard: / search, j/k move, o or Enter open, Esc back, ? help. Never while typing in a field.
state.sel = -1;
function openCard(card) {
  if (state.status?.hosted) {
    if (/^https?:\/\//i.test(card.dataset.url)) {
      window.open(card.dataset.url, "_blank", "noopener");
      const j = state.cards?.get(card.dataset.id);
      if (j && !appFor(j)) state.pendingApply = j;
    }
    return;
  }
  location.hash = `#/job/${card.dataset.id}`;
}

function visibleCards() { return [...document.querySelectorAll("#list .job:not(.skel-card), #rejected .job")].filter(c => c.offsetParent); }
function selectCard(i) {
  const cards = visibleCards(); if (!cards.length) return;
  state.sel = Math.max(0, Math.min(cards.length - 1, i));
  cards.forEach((c, k) => c.classList.toggle("sel", k === state.sel));
  cards[state.sel].scrollIntoView({ block: "nearest" });
}
document.addEventListener("keydown", e => {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.target.closest("input, select, textarea, [contenteditable]")) {
    if (e.key === "Escape") e.target.blur();
    return;
  }
  if (document.querySelector("dialog[open]")) return;
  const onDetail = location.hash.startsWith("#/job/");
  if (e.key === "/") { e.preventDefault(); if (onDetail) location.hash = "#/"; $("#q").focus(); $("#q").select(); }
  else if (!onDetail && (e.key === "j" || e.key === "k")) { e.preventDefault(); selectCard(state.sel + (e.key === "j" ? 1 : -1)); }
  else if (!onDetail && (e.key === "o" || e.key === "Enter") && state.sel >= 0) {
    const c = visibleCards()[state.sel]; if (c) openCard(c);
  }
  else if (onDetail && e.key === "o") { const a = $("#view-detail .btn-primary[href]"); if (a) window.open(a.href, "_blank", "noopener"); }
  else if (onDetail && e.key === "Escape") location.hash = "#/";
  else if (e.key === "?") toast("Keys: / search · j / k move · o open · Esc back");
});
$("#view-detail").addEventListener("click", async e => {
  const mark = e.target.closest(".mark-applied");
  if (mark && mark.dataset.goto) { state.tab = "applied"; return; }   // the link itself goes back to the list
  if (mark) {
    const lid = +mark.dataset.lid;
    mark.disabled = true; mark.textContent = "Tracked · Applied";       // optimistic; undone if the server refuses
    try { const r = await api("/api/applications", { method: "POST", body: { listing_id: lid } });
          state.lastExport = r.export; await loadApps(); loadInbox();
          if (r.export && !r.export.ok) toast(r.export.error); else toast("Added to Applied");
          mark.outerHTML = `<a class="btn mark-applied done" href="#/" data-goto="applied">Tracked · ${esc(r.application.status)}</a>`; }
    catch (err) { mark.disabled = false; mark.textContent = "Mark applied"; toast("Not saved: " + err.message); }
    return;
  }
  const li = e.target.closest("li[data-rule]"); if (!li) return;
  const rule = li.dataset.rule;
  if (e.target.classList.contains("ans-wrong")) { e.target.hidden = true; li.querySelector(".fix").hidden = false; }
  else if (e.target.classList.contains("ans-undo")) answer(rule, null);
  else if (e.target.classList.contains("opt")) answer(rule, JSON.parse(e.target.dataset.v));
});
$("#view-detail").addEventListener("submit", e => {
  const li = e.target.closest("li[data-rule]"); if (!li) return;
  e.preventDefault(); answer(li.dataset.rule, { monthly_inr: Math.round(+e.target.querySelector("input").value) });
});

// ---------- detail view
async function showDetail(id) {
  const j = await api(`/api/listing/${id}`);
  const f = j.facts, ev = j.eval;
  const icon = IC;
  const glancePay = j.pay_text ? esc(j.pay_text) : f.pay.monthly_inr ? `${inr(f.pay.monthly_inr)}/mo`
    : f.pay.status === "upto_only" ? `Up to ${f.pay.currency} ${Number(f.pay.ceiling).toLocaleString()}`
    : "Not stated";
  const floor = (state.filters || {})[f.role_type === "research" ? "min_stipend_research" : "min_stipend_engineering"] || 0;
  const years = f.start.summer_years;
  const start = years && years.length ? "Summer " + years.join(", ") : years ? (f.start.evidence || "Not a summer start") : "Not stated";
  const statusLabel = { match: "Match", needs_verification: "Needs verification", rejected: "Rejected" }[j.status];
  const srcType = { direct: "Direct employer", ats: "Employer job board", university: "University or lab", aggregator: "Repost / aggregator" }[j.source_type];
  $("#view-search").hidden = true;
  const v = $("#view-detail"); v.hidden = false;
  const hay = (j.title + " " + j.text).toLowerCase();
  v.innerHTML = `
    <a class="back" href="#/"><svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M13 8H3M7 4L3 8l4 4" stroke="currentColor" stroke-width="1.6" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>Back to results</a>
    <div class="detail">
      <div>
        <div class="d-head">
          <div><span class="status-badge st-${j.status}">${statusLabel}</span>
            <h1>${esc(j.title)}</h1>${j.gone_at ? `<p class="gone-note">Its job board stopped listing this posting on ${esc(fmtDate(j.gone_at.slice(0, 10)))}: it was probably filled or taken down.</p>` : ""}
            <div class="co">${esc(j.company)} <span class="host">· ${esc(j.location_summary)}</span>${demoBadge(j)}</div></div>
        </div>
        <div class="panel"><h2>${j.status === "rejected" ? "Why your filters hide it" : "Checks"}</h2>
          <ul class="checks">${ev.checks.map(c => `<li data-rule="${esc(c.rule)}" class="${c.active === false ? "inactive" : ""}"><span class="ic ${c.result}">${icon[c.result]}</span>
            <div><b>${esc(c.rule)}</b>${c.active === false ? ` <span class="off-tag" title="Turn on the matching filter to use this check">not a filter</span>` : ""}: ${esc(c.detail)}${c.evidence ? `<span class="ev">“${esc(c.evidence)}”</span>` : ""}
            ${answerUI(c)}</div></li>`).join("")}</ul>
        </div>
        ${state.keywords.length ? `<div class="panel"><h2>Keywords in posting</h2><div class="chips-row">${state.keywords.map(k =>
          `<span class="chip ${kwHit(k, hay) ? "static" : "plain"}" title="${kwHit(k, hay) ? "Found in posting" : "Not found"}">${esc(k)}</span>`).join("")}</div></div>` : ""}
        <div id="fit-box"><div class="panel"><h2>Fit with your résumé</h2><p class="fine">Checking…</p></div></div>
        <div id="company-box"><div class="panel"><h2>About ${esc(j.company)}</h2><div class="skel"></div><div class="skel short"></div></div></div>
        <div class="panel"><h2>Posting</h2><p class="posting">${esc(j.text)}</p></div>
      </div>
      <aside><div class="panel glance"><h2>At a glance</h2><dl>
        <dt>Stipend</dt><dd>${glancePay}</dd>
        <dt>Your minimum</dt><dd>${floor ? inr(floor) + "/mo" : "None set"}</dd>
        <dt>Deadline</dt><dd>${j.deadline ? fmtDate(j.deadline) : "Not stated"}</dd>
        <dt>Start</dt><dd>${esc(start)}</dd>
        <dt>Visa</dt><dd>${f.visa.support === true ? "Supported" : f.visa.support === false ? "Not supported" : "Not stated"}</dd>
        <dt>Posting source</dt><dd>${esc(srcType || j.source_host || "Unknown")}</dd>
        ${discoverySource(j) ? `<dt>Found through</dt><dd>${esc(discoverySource(j))}</dd>` : ""}
        <dt>First seen</dt><dd>${new Date(j.first_seen).toLocaleDateString("en-GB", { day: "numeric", month: "short" })}</dd>
      </dl><a class="btn btn-primary" href="${esc(j.url)}" target="_blank" rel="noopener">Open original posting ${ARROW}</a>
      ${j.application ? `<a class="btn mark-applied done" href="#/" data-goto="applied">Tracked · ${esc(j.application.status)}</a>`
                      : `<button type="button" class="btn mark-applied" data-lid="${j.id}">Mark applied</button>`}
      <p class="lead">A result is a lead. Confirm details on the posting.</p></div></aside>
    </div>`;
  window.scrollTo(0, 0);
  loadFit(id);
  loadCompany(id, j.company);
}

// ---------- saved searches
function rel(iso) {
  if (!iso) return "Never";
  const m = Math.round((Date.now() - new Date(iso)) / 60000);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : new Date(iso).toLocaleString("en-IN");
}
function savedView() {
  if (!state.saved.length) return `<div class="empty">No saved searches yet. Run a search, then “Save search”.</div>`;
  return state.saved.map(s => `
    <div class="saved" data-sid="${s.id}">
      <div class="saved-top"><h4>${esc(s.name)}<span class="q">“${esc(s.query)}”</span></h4>
        <label class="switch"><input type="checkbox" class="s-enabled" ${s.enabled ? "checked" : ""}><span class="track"></span><span>Daily</span></label></div>
      <div class="chips-row">${(s.keywords || []).map(k => `<span class="chip plain">${esc(k)}</span>`).join("")}</div>
      <div class="saved-stats">
        <span>Last run <b>${rel(s.last_run_at)}</b></span>
        <span>New <b>${s.last_new ?? "–"}</b></span>
        <span>Matches <b>${s.last_matches ?? "–"}</b></span>
        <span>To verify <b>${s.last_verify ?? "–"}</b></span>
        <span class="${s.last_status === "error" ? "err" : ""}">Errors <b>${s.last_status === "error" ? esc(s.last_error) : "none"}</b></span>
      </div>
      <div class="saved-actions">
        <button class="btn btn-primary btn-sm s-run">Run now</button>
        <button class="btn btn-sm s-load">Show results</button>
        <label class="time">Daily at <input type="time" class="s-time" value="${esc(s.schedule_time)}"> IST</label>
        <button class="btn btn-quiet btn-sm s-del" style="margin-left:auto">Delete</button>
      </div>
      ${s.runs && s.runs.length ? `<details><summary>Run history (${s.runs.length})</summary><table class="runs"><tr><th>Run</th><th>Trigger</th><th>Status</th><th>Matches</th><th>Verify</th><th>New</th></tr>
        ${s.runs.map(r => `<tr><td>${rel(r.started_at)}</td><td>${r.trigger === "schedule" ? "Schedule" : "Run now"}</td><td>${r.status === "ok" ? "OK" : "Error: " + esc(r.error)}</td><td>${r.matches}</td><td>${r.verify}</td><td>${(r.new_ids || []).length}</td></tr>`).join("")}</table></details>` : ""}
    </div>`).join("");
}
async function loadSaved() { state.saved = await api("/api/saved"); render(); }

// ---------- events
function setStage(value) {
  state.stage = ["live","future","closed"].includes(value) ? value : null;
  const radio = document.querySelector(`[name=stage][value="${state.stage || ""}"]`);
  if (radio) radio.checked = true;
}
$("#availability").addEventListener("change", event => {
  setStage(event.target.value);
  runSearch(undefined, false, state.view === "reference" || !state.query);
});
$("#reference-search").onclick = () => runSearch(null, true, true);
function changeSearchPage(step) {
  state.page += step;
  state.sel = -1;
  render();
  if (!$("#search-pages").hidden) $(".results").scrollIntoView({ block: "start" });
}
$("#page-previous").onclick = () => changeSearchPage(-1);
$("#page-next").onclick = () => changeSearchPage(1);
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
  await loadSaved(); toast("Saved · runs daily at " + state.status.schedule_time + " IST");
});
document.querySelectorAll(".tab").forEach(t => t.addEventListener("click", () => { state.tab = t.dataset.tab; state.page = 1; state.sel = -1; render(); }));
$("#show-rejected").addEventListener("change", render);
$("#list").addEventListener("click", async e => {
  if (e.target.closest(".apply-mark")) return;          // the tick has its own change handler
  const card = e.target.closest(".job");
  if (card) { openCard(card); return; }
  if (e.target.id === "inbox-more") { e.target.textContent = "Loading…"; return loadInbox(true); }
  const row = e.target.closest(".app-row");
  if (row && e.target.classList.contains("a-del")) {
    const aid = +row.dataset.aid, a = state.apps.find(x => x.id === aid);
    if (!confirm(`Remove “${a.role}” at ${a.company} from the tracker?`)) return;
    if (state.status?.hosted) return dropApp(a);
    const r = await api(`/api/applications/${aid}`, { method: "DELETE" });
    state.lastExport = r.export; await loadApps(); return;
  }
  const box = e.target.closest(".saved"); if (!box) return;
  const sid = +box.dataset.sid, s = state.saved.find(x => x.id === sid);
  if (e.target.classList.contains("s-run")) {
    e.target.textContent = "Running…";
    const r = await api(`/api/saved/${sid}/run`, { method: "POST" });
    toast(r.ok ? `Run complete: ${r.new_ids.length} new, ${r.matches} matches, ${r.needs_verification} to verify${r.warnings && r.warnings.length ? ` (${r.warnings.length} source warning${r.warnings.length > 1 ? "s" : ""})` : ""}` : "Run failed: " + r.error);
    await loadSaved();
  } else if (e.target.classList.contains("s-load")) {
    $("#q").value = s.query; await runSearch(s.keywords);
    const last = (s.runs || [])[0]; state.newIds = new Set(last ? last.new_ids : []); render();
  } else if (e.target.classList.contains("s-del")) {
    if (confirm(`Delete “${s.name}”?`)) { await api(`/api/saved/${sid}`, { method: "DELETE" }); await loadSaved(); }
  }
});
$("#list").addEventListener("submit", async e => {
  if (e.target.id !== "app-add") return;
  e.preventDefault();
  const f = new FormData(e.target), body = { company: f.get("company").trim(), role: f.get("role").trim() };
  if (f.get("url").trim()) body.url = f.get("url").trim();
  if (needsLogin()) return askLogin(null);          // what was typed stays in the form
  if (state.status?.hosted) {
    const today = new Date().toISOString().slice(0, 10);
    state.apps.push({ id: Date.now(), ...body, status: "Applied", applied_on: today, next_step: "", next_date: "", history: [{ status: "Applied", at: today }], updated: Date.now() });
    saveHostedApps(); render(true); return;
  }
  try { const r = await api("/api/applications", { method: "POST", body }); state.lastExport = r.export; await loadApps(); }
  catch (err) { toast("Not added: " + err.message); }
});
for (const box of ["#list", "#rejected"]) $(box).addEventListener("change", e => {
  if (!e.target.classList.contains("applied-box")) return;
  const j = state.cards.get(e.target.closest(".job").dataset.id); if (!j) return;
  const a = appFor(j);
  if (e.target.checked && !a) markApplied(j); else if (!e.target.checked && a) unmarkApplied(a);
});
$("#list").addEventListener("change", async e => {
  if (e.target.classList.contains("applied-box")) return;
  if (e.target.name === "inbox-src") { state.inbox.source = e.target.value; return loadInbox(); }
  const row = e.target.closest(".app-row");
  if (row) {
    const aid = +row.dataset.aid;
    if (e.target.classList.contains("a-status")) return patchApp(aid, { status: e.target.value });
    if (e.target.classList.contains("a-next")) return patchApp(aid, { next_step: e.target.value.trim() || null });
    if (e.target.classList.contains("a-date")) return patchApp(aid, { next_date: e.target.value || null });
    return;
  }
  const box = e.target.closest(".saved"); if (!box) return;
  const sid = +box.dataset.sid;
  if (e.target.classList.contains("s-enabled")) await api(`/api/saved/${sid}`, { method: "PATCH", body: { enabled: e.target.checked } });
  if (e.target.classList.contains("s-time")) await api(`/api/saved/${sid}`, { method: "PATCH", body: { schedule_time: e.target.value } });
  await loadSaved();
});
$("#rejected").addEventListener("click", e => { if (e.target.closest(".apply-mark")) return; const c = e.target.closest(".job"); if (c) openCard(c); });

function route() {
  const m = location.hash.match(/^#\/job\/(\d+)/);
  if (m && !state.status?.hosted) showDetail(+m[1]);
  else {
    $("#view-detail").hidden = true; $("#view-search").hidden = false; render();
    if (state.dirty && state.query) { state.dirty = false; runSearch(state.keywords); }
  }
}
window.addEventListener("hashchange", route);
function askOnReturn() {
  const j = state.pendingApply;
  if (document.hidden || !j) return;
  state.pendingApply = null;
  document.querySelector(".return-ask")?.remove();
  const bar = document.createElement("div");
  bar.className = "return-ask"; bar.setAttribute("role", "dialog"); bar.setAttribute("aria-label", "Did you apply?");
  bar.innerHTML = `<span>Did you submit your application for <b>${esc(j.title)}</b> at ${esc(j.company)}?</span>
    <button type="button" class="btn btn-sm btn-primary" data-yes>Yes, mark as applied</button><button type="button" class="btn btn-sm" data-no>Not yet</button>`;
  bar.addEventListener("click", e => { if (e.target.closest("[data-yes]")) { markApplied(j); bar.remove(); } else if (e.target.closest("[data-no]")) bar.remove(); });
  document.body.appendChild(bar);
  bar.querySelector("[data-yes]").focus();
}
document.addEventListener("visibilitychange", askOnReturn);
window.addEventListener("focus", () => setTimeout(askOnReturn, 300));

// ---------- filters panel (saved on the server, so search, Inbox, saved searches and agents all use them)
// summer start years: this year and the next three, worked out from today's date
{ const y = new Date().getFullYear(); $("#f-summer").append(...[0, 1, 2, 3].map(n => new Option("Summer " + (y + n), y + n))); }
const countryName = code => state.countryNames.get(code) || code;
const fieldName = id => state.fieldNames.get(id) || id;
// countries and, within them, cities; each count is how many postings picking that option would show
function renderLocations() {
  const values = state.draft || state.filters; if (!values) return;
  const facets = (state.draft && state.draftFacets) || state.results.facets;
  const source = facets || state.catalog || { countries: [], places: [] };
  for (const c of [...(state.catalog?.countries || []), ...(source.countries || [])]) state.countryNames.set(c.code, c.name);
  const chosenC = values.countries || [], chosenP = values.places || [];
  const rows = (kind, options, chosen, label) => {
    const have = new Set(options.map(o => o.value));
    const all = [...chosen.filter(v => !have.has(v)).map(v => ({ value: v, label: label(v), n: 0 })), ...options];
    const q = ($(`[data-find=${kind}]`).value || "").trim().toLowerCase();
    const shown = all.filter(o => chosen.includes(o.value) || !q || o.label.toLowerCase().includes(q))
      .sort((a, b) => chosen.includes(b.value) - chosen.includes(a.value)).slice(0, 60);
    return shown.map(o => `<label><input type="checkbox" data-f="${kind}" value="${esc(o.value)}" data-label="${esc(o.label)}" ${chosen.includes(o.value) ? "checked" : ""}> ${esc(o.label)}<i class="n">${o.n}</i></label>`).join("")
      || `<p class="fine">Nothing to list yet.</p>`;
  };
  for (const f of [...(state.catalog?.fields || []), ...(source.fields || [])]) state.fieldNames.set(f.id, f.name);
  $("#f-fields").innerHTML = rows("fields", (source.fields || []).map(f => ({ value: f.id, label: f.name, n: f.n })), values.fields || [], fieldName);
  $("#f-countries").innerHTML = rows("countries", (source.countries || []).map(c => ({ value: c.code, label: c.name, n: c.n })), chosenC, countryName);
  const cities = (source.places || []).filter(p => !chosenC.length || chosenC.includes(p.country));
  $("#f-places").innerHTML = rows("places", cities.map(p => ({ value: p.key, label: `${p.city}, ${countryName(p.country)}`, n: p.n })), chosenP,
    v => `${v.split("|")[0]}, ${countryName(v.split("|")[1])}`);
  for (const kind of ["work_mode", "role_type"]) for (const box of $("#filters").querySelectorAll(`[data-f=${kind}]`)) {
    const span = box.nextElementSibling;
    box.dataset.label ||= span.textContent.trim();
    span.innerHTML = esc(box.dataset.label) + (facets ? `<i class="n">${facets[kind]?.[box.value] || 0}</i>` : "");
  }
  for (const b of document.querySelectorAll("[data-quick]")) b.setAttribute("aria-pressed", String(String(values[b.dataset.quick]) === b.dataset.value));
}
$("#filters").addEventListener("input", e => { if (e.target.dataset.find) renderLocations(); });

function fillForm(values) {
  renderLocations();
  $("#filters").querySelectorAll("[data-f]").forEach(el => {
    if (["countries", "places", "fields"].includes(el.dataset.f)) { el.checked = (values[el.dataset.f] || []).includes(el.value); return; }
    const v = values[el.dataset.f];
    if (el.type === "radio") el.checked = el.value === v;
    else if (el.type === "checkbox" && ["source_types", "work_mode", "role_type"].includes(el.dataset.f))
      el.checked = (Array.isArray(v) ? v : [v]).includes(el.value);
    else if (el.type === "checkbox") el.checked = !!v;
    else if (el.type === "number") el.value = v ? v : "";
    else el.value = v;
  });
}
function showFilters(r) {
  state.filterSettings = r;
  state.filters = r.filters;
  const form = $("#filters");
  fillForm(r.filters);
  for (const id of ["#f-count", "#f-count-m"]) { $(id).textContent = r.active; $(id).classList.toggle("on", r.active > 0); }
  $("#f-batch").title = r.resume ? "" : "Add your résumé (top bar) so the app knows your graduation year";
  form.querySelectorAll("[data-f=my_batch],[data-f=min_fit]").forEach(el => el.disabled = !r.resume);
  if (state.status?.hosted) {
    form.querySelectorAll("[data-f=hide_applied],[data-f=hide_removed],[data-f=posted_within_days]").forEach(el => {
      el.closest("label").hidden = true;
    });
    $('#sort option[value="newest"]').hidden = true;
  }
  $("#sort").value = r.filters.sort;
  $("#sort option[value=fit]").disabled = !r.resume;
  drawSort();
  filterChips();
}
function readFilter(el) {
  const k = el.dataset.f;
  if (k === "source_types") return [...$("#filters").querySelectorAll("[data-f=source_types]:checked")].map(x => x.value);
  if (k === "countries" || k === "places" || k === "fields") {          // keep choices a typed search has left out of the list
    const current = (state.draft || state.filters)[k] || [];
    const boxes = [...$("#filters").querySelectorAll(`[data-f=${k}]`)];
    const listed = new Set(boxes.map(b => b.value));
    return [...current.filter(v => !listed.has(v)), ...boxes.filter(b => b.checked).map(b => b.value)];
  }
  if (k === "work_mode" || k === "role_type") {       // several = either; none = any
    const v = [...$("#filters").querySelectorAll(`[data-f=${k}]:checked`)].map(x => x.value);
    return v.length === 0 ? "any" : v.length === 1 ? v[0] : v.sort();
  }
  if (el.type === "checkbox") return el.checked;
  if (el.type === "number" || "num" in el.dataset) return Math.max(0, Math.round(+el.value || 0));
  return el.value.trim ? el.value.trim() : el.value;
}
let pendingFilters = {}, filterTimer = null;
// unticking a country also drops the cities picked inside it
function pruned(body, current) {
  if (!body.countries) return body;
  const gone = (current.countries || []).filter(c => !body.countries.includes(c));
  return gone.length ? { ...body, places: (body.places || current.places || []).filter(p => !gone.includes(p.split("|")[1])) } : body;
}
async function saveFilters(body, quiet = false) {
  body = pruned(body, state.filters);
  if (state.status.hosted) {
    const { preset, ...edits } = body;
    const { defaults } = state.filterSettings;
    const base = preset === "none" ? defaults : state.filters;
    const next = { ...base, ...edits };
    if (!state.filterSettings.resume) next.my_batch = false;
    const active = Object.keys(defaults).filter(k => !["sort", "strict", "hide_removed"].includes(k)
      && JSON.stringify(next[k]) !== JSON.stringify(defaults[k])).length;
    showFilters({ ...state.filterSettings, filters: next, active });
    if (quiet) return writeUrl();
    // hosted: the filters live in this page, so run the search again with them (a repeat search is served from
    // the shared cache: no model call), whichever collection is showing
    if (state.view === "reference") runSearch(undefined, false, true);
    else if (state.query && $("#q").value.trim()) runSearch();
    else writeUrl();
    return;
  }
  try {
    const r = await api("/api/filters", { method: "PUT", body });
    showFilters(r);
    if (quiet) return;
    if (state.view === "reference") return runSearch(undefined, false, true);
    if (state.query && (body.countries || body.places || "opens_within_days" in body)) return runSearch(state.source === "edited" ? state.keywords : undefined);
    if (state.query && state.results.candidate_ids) {     // re-rank what we have: no new search, no rate limit
      const rr = await api("/api/rerank", { method: "POST", body: { ids: state.results.candidate_ids, keywords: state.keywords, browse: !!state.results.browse, from_query: state.results.from_query || {} } });
      state.results = { ...state.results, ...rr }; render(true);
    }
    loadInbox();
  } catch (e) { toast("Filters not saved: " + e.message); }
}
$("#filters").addEventListener("change", e => {
  const el = e.target.closest("[data-f]"); if (!el) return;
  if (state.draft) return editDraft({ [el.dataset.f]: readFilter(el) });
  pendingFilters[el.dataset.f] = readFilter(el);
  clearTimeout(filterTimer);                    // typing in a box or ticking several boxes: one save
  filterTimer = setTimeout(() => { const b = pendingFilters; pendingFilters = {}; saveFilters(b); }, 350);
});
$("#filters").addEventListener("submit", e => e.preventDefault());
$("#f-clear").addEventListener("click", () => state.draft ? replaceDraft(state.filterSettings.defaults) : saveFilters({ preset: "none" }));
$("#sort").addEventListener("change", e => saveFilters({ sort: e.target.value }));
$("#filters").addEventListener("click", e => {       // timing shortcuts: press again to switch off
  const b = e.target.closest("[data-quick]"); if (!b) return;
  const k = b.dataset.quick, d = state.filterSettings.defaults[k];
  const value = typeof d === "number" ? +b.dataset.value : b.dataset.value;
  const change = { [k]: (state.draft || state.filters)[k] === value ? d : value };
  if (state.draft) editDraft(change); else saveFilters(change);
});

// narrow screens: the panel is a sheet that edits a draft; nothing applies until "Show"
const narrow = () => matchMedia("(max-width:860px)").matches;
let previewTimer = null, previewRequest = 0;
function openSheet() {
  state.draft = structuredClone(state.filters); state.draftFacets = null; state.draftTotals = null;
  $(".sidebar").classList.add("f-open"); document.body.classList.add("sheet-open");
  $("#f-toggle").setAttribute("aria-expanded", "true");
  fillForm(state.draft); preview();
}
function closeSheet() {
  state.draft = null; state.draftFacets = null; clearTimeout(previewTimer); ++previewRequest;
  $(".sidebar").classList.remove("f-open"); document.body.classList.remove("sheet-open");
  $("#f-toggle").setAttribute("aria-expanded", "false");
  fillForm(state.filters); $("#f-toggle").focus({ preventScroll: true });
}
function editDraft(change) { state.draft = { ...state.draft, ...pruned(change, state.draft) }; fillForm(state.draft); schedulePreview(); }
function replaceDraft(values) { state.draft = { ...structuredClone(values), sort: state.draft.sort }; fillForm(state.draft); schedulePreview(); }
function schedulePreview() { ++previewRequest; state.draftTotals = null; $("#f-done").textContent = "Counting…"; clearTimeout(previewTimer); previewTimer = setTimeout(preview, 500); }
async function preview() {
  const id = ++previewRequest, button = $("#f-done");
  if (!state.draft) return;
  const reference = state.view === "reference";
  if (!reference && !state.query) { button.textContent = "Apply filters"; return; }
  try {
    const r = await api("/api/search", { method: "POST", body: { query: reference ? "" : state.query, use_llm: false,
      keywords: reference || state.source !== "edited" ? undefined : state.keywords, filters: { ...state.draft, availability: state.stage }, snapshot: true, preview: true } });
    if (id !== previewRequest || !state.draft) return;
    state.draftFacets = r.facets; state.draftTotals = r.totals; renderLocations();
    const m = r.totals.match, v = r.totals.needs_verification;
    button.textContent = m ? `Show ${m} match${m > 1 ? "es" : ""}${v ? ` · ${v} to verify` : ""}` : v ? `Review ${v} lead${v > 1 ? "s" : ""}` : "Nothing matches these";
  } catch { if (id === previewRequest) button.textContent = "Apply filters"; }
}
// on wide screens the filter panel collapses like a sidebar and stays that way; narrow screens use the sheet instead
let panelHidden = localStorage.getItem("ir.fhidden") === "1";
function syncPanel() {
  $(".layout").classList.toggle("filters-hidden", panelHidden);
  document.body.classList.toggle("filters-off", panelHidden);
  $(".sidebar").inert = panelHidden && !narrow();
  $("#f-toggle").setAttribute("aria-expanded", String(narrow() ? !!state.draft : !panelHidden));
}
function setPanel(hidden) {
  panelHidden = hidden; localStorage.setItem("ir.fhidden", hidden ? "1" : ""); syncPanel();
  if (!$("#ai-panel").hidden) setAiWidth($("#ai-panel").offsetWidth);      // more or less room beside the assistant
  $(hidden ? "#f-toggle" : "#f-hide").focus({ preventScroll: true });
}
matchMedia("(max-width:860px)").addEventListener("change", syncPanel);
syncPanel();
$("#f-hide").addEventListener("click", () => setPanel(true));
$("#f-toggle").addEventListener("click", () => narrow() ? openSheet() : setPanel(false));
$("#f-cancel").addEventListener("click", closeSheet);
document.addEventListener("keydown", e => { if (e.key === "Escape" && state.draft) closeSheet(); });
window.addEventListener("resize", () => { if (state.draft && !narrow()) closeSheet(); });
$("#f-done").addEventListener("click", async () => {
  if (!state.draft) return;
  const draft = state.draft, totals = state.draftTotals;
  closeSheet();
  if (totals && !totals.match && totals.needs_verification) state.tab = "needs_verification";
  if (JSON.stringify(draft) !== JSON.stringify(state.filters)) await saveFilters(draft); else render();
  $(".results").scrollIntoView({ block: "start" });
});
$("#active-chips").addEventListener("click", e => {
  const b = e.target.closest("[data-chip]"); if (!b) return;
  const c = state.chipList[+b.dataset.chip]; saveFilters({ [c.k]: c.v });
});
document.addEventListener("click", e => {             // buttons inside empty states and the chip row
  const a = e.target.closest("[data-act]"); if (!a) return;
  if (a.dataset.act === "clear") saveFilters({ preset: "none" });
  if (a.dataset.act === "chips") { state.chipsOpen = !state.chipsOpen; localStorage.setItem("ir.chips", state.chipsOpen ? "open" : ""); filterChips(); $(".chip-more")?.focus(); }
  if (a.dataset.act === "reference") runSearch(undefined, false, true);
  if (a.dataset.act === "verify") { state.tab = "needs_verification"; state.page = 1; render(); }
});

// ---------- the address holds the collection, search words, filters and sort, so a copied link opens the same view
function writeUrl() {
  if (!state.status?.hosted || !state.filterSettings || state.applyingUrl) return;
  const u = new URLSearchParams(), d = state.filterSettings.defaults;
  if (state.stage) u.set("stage", state.stage);
  if (state.view !== "reference" && state.query) u.set("q", state.query);
  for (const [k, v] of Object.entries(state.filters)) {
    if (JSON.stringify(v) === JSON.stringify(d[k])) continue;
    for (const x of Array.isArray(v) ? v : [v]) u.append(k, x);
  }
  const next = u.toString() ? "?" + u : location.pathname;
  if (next !== location.search && !(next === location.pathname && !location.search)) history.pushState(null, "", next + location.hash);
}
function readUrl() {
  const u = new URLSearchParams(location.search), d = state.filterSettings.defaults, f = { ...d };
  for (const k of new Set(u.keys())) {
    if (!(k in d)) continue;
    const all = u.getAll(k), def = d[k];
    f[k] = Array.isArray(def) || (["work_mode", "role_type"].includes(k) && all.length > 1) ? all
      : typeof def === "boolean" ? all[0] === "true" : typeof def === "number" ? Math.max(0, +all[0] || 0) : all[0];
  }
  if (f.country === "india" && !f.countries?.length) { f.countries = ["IN"]; f.country = "any"; }     // older links
  return { f, q: u.get("q"), reference: u.get("view") === "reference" };
}
function applyUrl() {
  if (!state.status?.hosted) return;
  const { f, q, reference } = readUrl();
  setStage(new URLSearchParams(location.search).get("stage"));
  state.applyingUrl = true;
  const active = Object.keys(f).filter(k => !["sort", "strict", "hide_removed"].includes(k) && JSON.stringify(f[k]) !== JSON.stringify(state.filterSettings.defaults[k])).length;
  showFilters({ ...state.filterSettings, filters: f, active });
  if (reference) runSearch(undefined, false, true).finally(() => { state.applyingUrl = false; });
  else if (q) { $("#q").value = q; runSearch().finally(() => { state.applyingUrl = false; }); }
  else runSearch(null, true, true).finally(() => { state.applyingUrl = false; });
}
window.addEventListener("popstate", applyUrl);
for (const radio of document.querySelectorAll("[name=viewby]")) radio.addEventListener("change", e => {
  state.by = e.target.value; localStorage.setItem("ir.by", state.by); state.page = 1; render();
});
$("#co-sort").addEventListener("change", e => { state.coSort = e.target.value; localStorage.setItem("ir.cosort", state.coSort); state.page = 1; render(); });
$("#list").addEventListener("toggle", e => {         // remember which employers are expanded
  const k = e.target.dataset?.co; if (k === undefined || e.target.open === state.openCos.has(k)) return;
  if (e.target.open) state.openCos.add(k); else { state.openCos.delete(k); state.coArea.delete(k); }
  redrawCompany(k);
}, true);
function redrawCompany(k, focus = "summary") {
  render(true);
  $(`.co-card[data-co="${CSS.escape(k)}"] ${focus}`)?.focus();
}
$("#list").addEventListener("click", e => {
  const b = e.target.closest("[data-co-area]"); if (!b) return;
  e.preventDefault();
  const k = b.closest("[data-co]").dataset.co, area = b.dataset.coArea;
  if (state.coArea.get(k) === area) state.coArea.delete(k); else { state.coArea.set(k, area); state.openCos.add(k); }
  redrawCompany(k, `[data-co-area="${CSS.escape(area)}"]`);
});

$("#kw-box").addEventListener("click", async e => {       // drop the filters read from the search words
  if (e.target.id !== "kw-intent-drop" || !state.results.candidate_ids) return;
  if (state.status.hosted) return runSearch(state.keywords, true);
  const rr = await api("/api/rerank", { method: "POST", body: { ids: state.results.candidate_ids, keywords: state.keywords, browse: !!state.results.browse, from_query: {} } });
  state.results = { ...state.results, ...rr }; renderKeywords(); render(true);
});

// ---------- résumé
function resumeView(r) {
  if (!r.uploaded) return `<p class="fine">No résumé yet.</p>`;
  const e = r.education || {};
  return `<dl class="resume-dl">
      <dt>File</dt><dd>${esc(r.filename)} <span class="muted">read with ${esc(r.read_by || r.extractor)}</span></dd>
      ${r.reader_note ? `<dt>Note</dt><dd>${esc(r.reader_note)}</dd>` : ""}
      <dt>Education</dt><dd>${esc(e.degree || "degree not found")}${e.institution ? ", " + esc(e.institution) : ""}${e.grad_year ? ` · graduates <b>${e.grad_year}</b>` : " · graduation year not found"}</dd>
      <dt>Sections</dt><dd>${r.sections.map(esc).join(", ")}</dd>
      ${r.split_words_fixed.length ? `<dt>Fixed</dt><dd>Joined split words: ${r.split_words_fixed.map(esc).join(", ")}</dd>` : ""}
    </dl>
    <h3>Skills <span class="muted">${r.skills.length} listed, ${r.all_skills.length} found in total</span></h3>
    <div class="chips-row">${r.all_skills.map(s => `<span class="chip plain">${esc(s)}${(r.added_skills || []).includes(s) ? ' <i class="muted">added</i>' : ""}<button type="button" class="skill-del" data-skill="${esc(s)}" aria-label="Remove ${esc(s)}">${IC.x}</button></span>`).join("")}</div>
    <form id="skill-add" class="skill-add" autocomplete="off">
      <input name="skill" list="skill-names" placeholder="Add a skill" maxlength="40" aria-label="Add a skill" required>
      <datalist id="skill-names"></datalist>
      <button class="btn btn-sm" type="submit">Add</button>
    </form>
    <div id="skill-suggest"></div>
    <p class="fine">These change your InternRank profile, not your résumé file. Add only skills you really have.</p>
    <h3>Search with</h3>
    <div class="chips-row">${r.suggested_keywords.map(k => `<button type="button" class="chip kw-suggest">${esc(k)}</button>`).join("")}</div>
    <p><button type="button" id="resume-del" class="btn btn-sm btn-quiet">Remove résumé</button></p>`;
}
// skills the postings ask for alongside yours, plus name completion for the box
async function loadSkillSuggestions() {
  if (!$("#skill-suggest")) return;
  const token = accessToken;
  try {
    const s = await api("/api/resume/suggestions");
    if (token !== accessToken || !$("#skill-suggest")) return;
    $("#skill-names").innerHTML = s.vocabulary.map(v => `<option value="${esc(v)}"></option>`).join("");
    $("#skill-suggest").innerHTML = s.suggested.length ? `<p class="fine">Often asked alongside your skills (tap one you have):</p>
      <div class="chips-row">${s.suggested.map(x => `<button type="button" class="chip skill-pick" data-skill="${esc(x.skill)}" title="${x.postings} postings">+ ${esc(x.skill)}</button>`).join("")}</div>` : "";
  } catch { /* the box still works without suggestions */ }
}
async function editSkills(change) {
  const token = accessToken;
  try {
    const r = await api("/api/resume/skills", { method: "POST", body: change });
    if (token !== accessToken) return;
    $("#resume-out").innerHTML = resumeView(r); loadSkillSuggestions();
    if (!state.status.hosted) state.dirty = true;
  } catch (e) { toast("Not saved: " + e.message); }
}
$("#resume-out").addEventListener("submit", e => {
  if (e.target.id !== "skill-add") return;
  e.preventDefault();
  const skill = new FormData(e.target).get("skill").trim();
  if (skill) editSkills({ add: [skill] });
});
$("#resume-out").addEventListener("click", e => {
  const del = e.target.closest(".skill-del"), pick = e.target.closest(".skill-pick");
  if (del) editSkills({ remove: [del.dataset.skill] });
  if (pick) editSkills({ add: [pick.dataset.skill] });
});
// the public site asks for sign-in before using the model; the app on your own computer has no accounts
function syncAccountButtons() {
  drawAi();
  const allowed = state.status.accounts ? !!accessToken : !state.status.hosted;
  $("#open-login").hidden = !state.status.accounts || allowed;
  $("#open-resume").hidden = $("#open-profile").hidden = !allowed;
  $("#account-logout").hidden = !state.status.accounts;
}
function message(id, text, failed = false) {
  const el = $(id);
  el.textContent = text;
  el.hidden = !text;
  el.classList.toggle("err", failed);
}
function signOut() {
  accessToken = "";
  ai.log = [];
  clearTimeout(syncTimer);
  if (state.synced) { state.synced = false; setApps(browserApps()); }   // the account's list leaves with the account
  state.syncError = false;
  ++resumeIntent;
  state.query = "";
  state.warnings = [];
  $("#browse-note").hidden = true;
  $("#list").removeAttribute("aria-busy");
  $("#resume-out").textContent = "";
  $("#resume-form").reset();
  $("#resume-sheet").close();
  $("#upload-sheet").close();
  state.results = { match: [], needs_verification: [], rejected: [] };
  state.keywords = [];
  showFilters({ ...state.filterSettings, resume: false });
  renderKeywords();
  render();
  syncAccountButtons();
}
async function refreshResume() {
  const intent = ++resumeIntent;
  $("#resume-out").textContent = "Loading profile...";
  try {
    const r = await api("/api/resume");
    if (intent !== resumeIntent) return;
    $("#resume-out").innerHTML = resumeView(r);
    if (r.uploaded) loadSkillSuggestions();
    if (state.status.accounts) showFilters({ ...state.filterSettings, resume: r.uploaded });
  } catch (err) {
    if (intent !== resumeIntent) return;
    if (state.status.accounts && err.status === 401) signOut();
    else message("#resume-out", err.message, true);
  }
}
function openProfile() {
  $("#resume-out").hidden = false;
  $("#resume-out").classList.remove("err");
  $("#resume-sheet").showModal();
  refreshResume();
}
let signup = false;
function accountMode(create) {
  signup = create;
  const title = create ? "Create account" : "Sign in";
  const password = $("#account-password");
  password.value = "";
  password.type = "password";
  password.autocomplete = create ? "new-password" : "current-password";
  password.minLength = create ? 8 : 0;
  $("#password-toggle").textContent = "Show";
  $("#password-help").hidden = !create;
  $("#login-title").textContent = $("#account-submit").textContent = title;
  $("#account-mode").textContent = create ? "Back to sign in" : "Create an account";
  message("#account-message", "");
}
$("#open-login").onclick = () => { state.pendingMark = null; state.aiLogin = false; accountMode(false); $("#login-sheet").showModal(); $("#account-email").focus(); };
$("#account-mode").onclick = () => accountMode(!signup);
$("#password-toggle").onclick = e => {
  const password = $("#account-password");
  password.type = password.type === "password" ? "text" : "password";
  e.currentTarget.textContent = password.type === "text" ? "Hide" : "Show";
};
$("#account-form").addEventListener("submit", async e => {
  e.preventDefault();
  const body = Object.fromEntries(new FormData(e.target));
  const button = $("#account-submit");
  const mode = $("#account-mode");
  button.disabled = mode.disabled = true;
  message("#account-message", signup ? "Creating account..." : "Signing in...");
  try {
    if (signup) {
      const result = await api("/api/account/signup", { method: "POST", body });
      accountMode(false);
      message("#account-message", result.message);
    } else {
      accessToken = (await api("/api/account/login", { method: "POST", body })).access_token;
      const pending = state.pendingMark; state.pendingMark = null;
      $("#login-sheet").close();
      syncAccountButtons();
      const forAi = state.aiLogin; state.aiLogin = false;
      if (!pending && !forAi) openProfile();
      if (forAi) openAi();
      await syncApps();                              // first, so the account's list can't overwrite the new tick
      if (pending && accessToken && !appFor(pending)) markApplied(pending);
    }
  } catch (err) {
    message("#account-message", err.message, true);
  } finally {
    $("#account-password").value = "";
    button.disabled = mode.disabled = false;
  }
});
$("#account-logout").onclick = signOut;
$("#login-sheet").addEventListener("close", () => { state.pendingMark = null; });     // closed without signing in
$("#open-profile").onclick = openProfile;
function openUpload() {
  if (state.status.accounts && !accessToken) return;
  $("#resume-sheet").close();
  message("#upload-message", "");
  $("#upload-sheet").showModal();
}
$("#open-resume").onclick = $("#profile-upload").onclick = openUpload;
$("#resume-form").addEventListener("submit", async e => {
  e.preventDefault();
  if (state.status.accounts && !accessToken) return;
  const file = $("#resume-file").files[0];
  if (!file) return;
  const image = /\.(png|jpe?g)$/i.test(file.name);
  const useAi = $("#resume-ai").checked && !$("#resume-ai-row").hidden;
  if (image && !useAi) return message("#upload-message", "A photo or screenshot needs the Gemini reader switched on.", true);
  const token = accessToken;
  const button = e.target.querySelector("button");
  button.disabled = true;
  message("#upload-message", "Reading file...");
  try {
    const response = await fetch("/api/resume", { method: "POST", body: file, headers: { "X-Filename": encodeURIComponent(file.name), ...authorization(), ...(useAi ? { "X-Allow-Vision": "1" } : {}) } });
    const body = await response.json();
    if (token !== accessToken) return;
    if (state.status.accounts && response.status === 401) return signOut();
    if (!response.ok) throw new Error(body.detail || response.statusText);
    e.target.reset();
    if (!state.status.hosted) { state.dirty = true; loadInbox(); }
    if ($("#upload-sheet").open) {
      $("#upload-sheet").close();
      if ($("#ai-panel").hidden) openProfile(); else { drawAiResume(); $("#ai-input").focus(); }
    }
  } catch (err) {
    if (token === accessToken) message("#upload-message", err.message, true);
  } finally {
    button.disabled = false;
  }
});
$("#resume-out").addEventListener("click", async e => {
  if (e.target.classList.contains("kw-suggest")) {
    $("#resume-sheet").close(); $("#q").value = e.target.textContent; location.hash = "#/"; runSearch(null);
  } else if (e.target.id === "resume-del" && confirm("Remove your résumé from this app?")) {
    await api("/api/resume", { method: "DELETE" }); $("#resume-out").innerHTML = resumeView({ uploaded: false });
    if (!state.status.hosted) { state.dirty = true; loadInbox(); } else refreshResume();
  }
});
async function loadFit(id) {
  const box = $("#fit-box"); if (!box) return;
  const r = await api(`/api/listing/${id}/fit`);
  if (+location.hash.match(/job\/(\d+)/)?.[1] !== id) return;          // the user moved on
  if (!r.resume) { box.innerHTML = `<div class="panel"><h2>Fit with your résumé</h2><p class="fine">Add your résumé (top bar) to see which skills this posting asks for and which you cover.</p></div>`; return; }
  const f = r.fit, list = (xs, cls) => xs.map(s => `<span class="chip ${cls}">${esc(s)}</span>`).join("");
  const icon = IC;
  box.innerHTML = `<div class="panel"><h2>Fit with your résumé${f.score === null ? "" : ` <span class="fit-score">${f.score}/100</span>`}</h2>
      ${f.score === null ? `<p class="fine">${esc(f.note)}</p>` : `
      ${f.required.covered.length + f.required.missing.length ? `<p class="fit-row"><b>Required</b> ${list(f.required.covered, "static")}${list(f.required.missing, "missing")}</p>` : ""}
      ${f.preferred.covered.length + f.preferred.missing.length ? `<p class="fit-row"><b>Preferred</b> ${list(f.preferred.covered, "static")}${list(f.preferred.missing, "missing")}</p>` : ""}
      <p class="fine">${esc(f.note)}</p>`}</div>
    <div class="panel"><h2>ATS check</h2><ul class="checks">${r.ats.checks.map(c => `<li><span class="ic ${c.result === "warn" ? "unknown" : c.result === "info" ? "unknown" : c.result}">${icon[c.result]}</span>
      <div><b>${esc(c.check)}</b>: ${esc(c.detail)}${c.check === "Keyword gap" && c.items.missing.length ? `<span class="ev">Missing: ${c.items.missing.map(esc).join(", ")}</span>` : ""}</div></li>`).join("")}</ul>
      <p class="fine">${esc(r.ats.disclaimer)}</p></div>`;
}

// ---------- mode + sources
const ATS_NAME = { greenhouse: "Greenhouse", lever: "Lever", ashby: "Ashby" };
function applyStatus(s) {
  state.status = s;
  $("#demo-toggle").checked = s.demo_mode;
  $("#demo-banner").hidden = !s.demo_mode;
  $("#board-list").innerHTML = s.boards.map((b, i) => `<li><span class="ats">${ATS_NAME[b.ats]}</span><b>${esc(b.company || b.slug)}</b>
    <span class="slug">${esc(b.slug)}</span>${s.hosted ? "" : `<button class="icon-btn" data-i="${i}" aria-label="Remove ${esc(b.company || b.slug)}">${IC.x}</button>`}</li>`).join("")
    || `<li class="muted">No boards yet.</li>`;
  $("#searx-state").textContent = s.searxng ? "SearXNG URL configured." : "SearXNG is off.";
  $("#brave-state").textContent = s.brave ? "A key is saved." : "No key saved.";
  $("#brave-clear").hidden = !s.brave;
}
const saveSettings = async body => applyStatus(await api("/api/settings", { method: "PUT", body }));
function openSources() { $("#sources").showModal(); loadStatus(); }
async function loadStatus() {
  const h = await api("/api/sources/health");
  const src = Object.entries(h.sources);
  const ms = v => v == null ? "–" : v + " ms";
  $("#status-out").innerHTML = (src.length ? `<table class="runs"><tr><th>Source</th><th>OK</th><th>Failed</th><th>Unchanged</th><th>p50</th><th>p95</th><th>State</th></tr>
      ${src.map(([k, s]) => `<tr><td>${esc(k)}</td><td>${s.ok}</td><td>${s.failed}</td><td>${s.not_modified}</td><td>${ms(s.latency_ms_p50)}</td><td>${ms(s.latency_ms_p95)}</td>
        <td>${s.breaker === "open" ? `<b class="err">paused ${s.retry_after_s}s</b>` : "ok"}${s.last_error ? `<div class="ev">${esc(s.last_error)}</div>` : ""}</td></tr>`).join("")}</table>`
      : `<p>No source has been called yet. Run a search.</p>`)
    + `<details><summary>Request latency by route</summary><table class="runs"><tr><th>Route</th><th>Requests</th><th>p50</th><th>p95</th></tr>
      ${Object.entries(h.routes).map(([k, r]) => `<tr><td>${esc(k)}</td><td>${r.requests}</td><td>${r.p50_ms} ms</td><td>${r.p95_ms} ms</td></tr>`).join("")}</table></details>`
    + `<p>Background jobs: ${Object.entries(h.jobs).map(([k, n]) => `${n} ${esc(k)}`).join(", ") || "none"}.</p>`
    + (h.llm.enabled ? `<p>Model <b>${esc(h.llm.model)}</b>: ${h.llm.calls} calls (${h.llm.calls_today} today, cap ${h.llm.limits.per_day}/day, ${h.llm.limits.per_minute}/min),
        ${h.llm.answered_from_memory} repeats answered from memory, ${h.llm.failed} failed, ${h.llm.bad_json} unusable replies${h.llm.last_ms != null ? `, last call ${h.llm.last_ms} ms` : ""}.
        ${h.llm.last_error ? `<span class="err">${esc(h.llm.last_error)}</span>` : ""}</p>`
      : `<p>No model key: keywords and filters come from local rules. Add GEMINI_API_KEY to .env to use ${esc(h.llm.model)}.</p>`);
}

// ---------- company panel (checked in the background, cached for a week)
async function loadCompany(id, name, refresh = false) {
  const here = () => +location.hash.match(/job\/(\d+)/)?.[1] === id;
  let r = await api(`/api/listing/${id}/company${refresh ? "?refresh=true" : ""}`);
  for (let i = 0; r.status !== "done" && i < 45 && here(); i++) {   // poll the job, at most ~45 s
    await new Promise(ok => setTimeout(ok, 1000));
    const jb = await api(`/api/jobs/${r.job_id}`);
    if (jb.status === "failed") { r = { status: "failed", error: jb.error }; break; }
    if (jb.status === "done") r = { status: "done", data: jb.result };
  }
  if (!here() || !$("#company-box")) return;
  const q = encodeURIComponent(name);
  const people = `<p class="people">People: <a href="https://www.linkedin.com/search/results/people/?keywords=${q}" target="_blank" rel="noopener">Search LinkedIn</a>
    · <a href="https://www.google.com/search?q=${encodeURIComponent('"' + name + '" employees')}" target="_blank" rel="noopener">Search Google</a>
    <span class="fine">opens in your browser; InternRank doesn't collect profiles.</span></p>`;
  if (r.status !== "done") { $("#company-box").innerHTML = `<div class="panel"><h2>About ${esc(name)}</h2><p class="fine">Couldn't check the company${r.error ? ": " + esc(r.error) : " in time"}.</p>${people}</div>`; return; }
  const d = r.data, v = d.verification || {}, roles = d.open_roles || {}, res = d.research || {};
  const icon = IC;
  const verdictCls = { Verified: "st-match", Mismatch: "st-rejected", Unverified: "st-needs_verification" }[v.verdict] || "";
  $("#company-box").innerHTML = `<div class="panel"><h2>About ${esc(name)} ${v.verdict ? `<span class="status-badge ${verdictCls}">${esc(v.verdict)}</span>` : ""}</h2>
      ${v.checks ? `<ul class="checks">${v.checks.map(c => `<li><span class="ic ${c.result}">${icon[c.result] || "?"}</span><div><b>${esc(c.check)}</b>: ${esc(c.detail)}${c.source && /^https?:/.test(c.source) ? ` <a class="src" href="${esc(c.source)}" target="_blank" rel="noopener">source</a>` : ""}</div></li>`).join("")}</ul>` : `<p class="fine">${esc(v.error || "Not checked.")}</p>`}
      ${roles.total ? `<details class="roles"><summary>${roles.total} open roles on their ${esc(roles.board.ats)} board, ${roles.internships} internships</summary>
        <ul>${roles.roles.slice(0, 40).map(x => `<li><a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a>${x.internship ? ` <span class="tag">internship</span>` : ""}</li>`).join("")}</ul>
        ${roles.total > 40 ? `<p class="fine">Showing 40 of ${roles.total}, internships first.</p>` : ""}</details>` : ""}
      ${res.sentences && res.sentences.length ? `<div class="research"><h3>What sources say</h3>${res.sentences.map(s => `<p>${esc(s.text)} <a class="src" href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title || "source")}</a></p>`).join("")}<p class="fine">${esc(res.method)}</p></div>`
        : `<p class="fine">${esc(res.note || res.error || "")}</p>`}
      ${people}
      <p class="fine">Checked ${new Date(d.checked_at).toLocaleString("en-IN")} · <button type="button" class="link-btn" id="company-refresh">Check again</button></p></div>`;
  $("#company-refresh").onclick = () => { $("#company-box").innerHTML = `<div class="panel"><h2>About ${esc(name)}</h2><div class="skel"></div></div>`; loadCompany(id, name, true); };
}

// ---------- live updates: a cheap poll (usually a 304) instead of reloading
let changesCursor = null;
async function pollChanges() {
  if (document.hidden || state.status?.hosted) return;                       // no polling in a background tab
  try {
    const r = await fetch("/api/changes" + (changesCursor ? "?since=" + encodeURIComponent(changesCursor) : ""));
    if (!r.ok) return;
    const b = await r.json();
    if (changesCursor && b.new_listings) { toast(`${b.new_listings} new posting${b.new_listings === 1 ? "" : "s"} in Inbox`); loadInbox(); }
    if (changesCursor && b.applications_changed) loadApps();
    changesCursor = b.cursor;
  } catch { /* offline or restarting: try again next tick */ }
}
setInterval(pollChanges, 30000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) pollChanges(); });
$("#open-sources").addEventListener("click", openSources);
$("#demo-toggle").addEventListener("change", async e => {
  await saveSettings({ demo_mode: e.target.checked });
  toast(e.target.checked ? "Demo on: labelled sample listings" : "Live: searching real job boards");
  if (state.query) runSearch(null);
});
$("#board-list").addEventListener("click", async e => {
  const i = e.target.closest("button")?.dataset.i; if (i === undefined) return;
  await saveSettings({ boards: state.status.boards.filter((_, k) => k !== +i) });
});
$("#board-add").addEventListener("submit", async e => {
  e.preventDefault();
  const b = { ats: $("#b-ats").value, slug: $("#b-slug").value.trim(), company: $("#b-company").value.trim() };
  try { await saveSettings({ boards: [...state.status.boards, b] }); $("#b-slug").value = $("#b-company").value = ""; }
  catch (err) { toast(err.message); }
});
$("#brave-form").addEventListener("submit", async e => {
  e.preventDefault(); const k = $("#brave-key").value.trim(); if (!k) return;
  await saveSettings({ brave_key: k }); $("#brave-key").value = ""; toast("Brave key saved to .env");
});
$("#brave-clear").addEventListener("click", () => saveSettings({ brave_key: "" }));

// The page needs the app's server. Opened as a plain file, or with the server stopped, say so instead of doing nothing.
function showOffline(e) {
  const fileMode = location.protocol === "file:";
  $("#list").innerHTML = `<div class="empty"><b>${fileMode ? "This page was opened as a file." : "Can't reach the InternRank server."}</b>
    <p>Start it from the project folder, then open <a href="http://127.0.0.1:8000/">http://127.0.0.1:8000</a>:</p>
    <pre class="cmd">.venv\\Scripts\\activate\nuvicorn app.main:app --port 8000</pre>
    ${fileMode ? "" : `<p class="fine">${esc(e && e.message || "")}</p>`}</div>`;
  $("#search-form").querySelector("button").disabled = true;
}

// ---------- the search box: on focus, suggestions, browse and where to look
state.titleOnly = localStorage.getItem("ir.titleonly") === "1";
state.catalogQueries = [];
function drawSuggestions() {
  const typed = $("#q").value.trim().toLowerCase();
  const words = typed.split(/\s+/).filter(Boolean);
  const list = (words.length ? state.catalogQueries.filter(q => words.every(w => q.toLowerCase().includes(w))) : state.catalogQueries);      // every suggestion; the list scrolls
  $("#sp-suggest").innerHTML = list.length ? list.map(q => `<button type="button" class="chip sp-pick">${esc(q)}</button>`).join("")
    : `<span class="fine">No suggestion matches. Press Enter to search your words.</span>`;
}
function openPop() {
  if (!$("#search-pop").hidden) return;
  document.querySelector(`[name=match-in][value="${state.titleOnly ? "title" : "all"}"]`).checked = true;
  drawSuggestions(); $("#search-pop").hidden = false;
}
const closePop = () => { $("#search-pop").hidden = true; };
$("#q").addEventListener("focus", openPop);
$("#q").addEventListener("click", openPop);
$("#q").addEventListener("input", () => { openPop(); drawSuggestions(); });
$("#q").addEventListener("keydown", e => { if (e.key === "Escape") closePop(); });
$("#search-form").addEventListener("submit", closePop);
$("#search-pop").addEventListener("click", e => {
  const pick = e.target.closest(".sp-pick");
  if (pick) { $("#q").value = pick.textContent; closePop(); runSearch(null); }
  if (e.target.id === "reference-search") closePop();
});
$("#search-pop").addEventListener("change", e => {
  if (e.target.name !== "match-in") return;
  state.titleOnly = e.target.value === "title"; localStorage.setItem("ir.titleonly", state.titleOnly ? "1" : "");
  if (state.query && state.view !== "reference") runSearch(state.source === "edited" ? state.keywords : undefined);
});
document.addEventListener("pointerdown", e => { if (!e.target.closest("#search-form")) closePop(); });
document.addEventListener("focusin", e => { if (!e.target.closest("#search-form")) closePop(); });

// ---------- sort: a menu in the page's own style over the plain select, which stays the source of truth
function drawSort() {
  const sel = $("#sort"), opts = [...sel.options].filter(o => !o.hidden && !o.disabled);
  $("#sort-label").textContent = sel.selectedOptions[0]?.textContent || "Best match";
  $("#sort-list").innerHTML = opts.map(o => `<li role="option" data-v="${o.value}" aria-selected="${o.value === sel.value}" tabindex="-1">
    <span>${esc(o.textContent)}</span>${o.value === sel.value ? `<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8.5l3.2 3L13 4.5"/></svg>` : ""}</li>`).join("");
}
function sortMenu(open) {
  $("#sort-list").hidden = !open; $("#sort-btn").setAttribute("aria-expanded", String(open));
  if (open) { drawSort(); ($("#sort-list [aria-selected=true]") || $("#sort-list li"))?.focus(); }
}
function pickSort(v) {
  sortMenu(false); $("#sort-btn").focus();
  if (v === $("#sort").value) return;
  $("#sort").value = v; drawSort(); $("#sort").dispatchEvent(new Event("change"));
}
$("#sort-btn").addEventListener("click", () => sortMenu($("#sort-list").hidden));
$("#sort-list").addEventListener("click", e => { const li = e.target.closest("li"); if (li) pickSort(li.dataset.v); });
$("#sort-list").addEventListener("keydown", e => {
  const items = [...$("#sort-list").children], i = items.indexOf(document.activeElement);
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); items[(i + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length]?.focus(); }
  else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); if (items[i]) pickSort(items[i].dataset.v); }
  else if (e.key === "Escape" || e.key === "Tab") { sortMenu(false); if (e.key === "Escape") $("#sort-btn").focus(); }
});
document.addEventListener("pointerdown", e => { if (!e.target.closest(".sort-menu")) sortMenu(false); });

// ---------- AI assistant: chat on the right; it searches, sets filters and sorts the page for you
const ai = { log: [], busy: false };
const aiNeedsLogin = () => !!state.status?.accounts && !accessToken;
const aiOff = () => !state.status?.llm || (state.status?.hosted && !state.status?.accounts);
function drawAi() {
  if (!state.status) return;
  const gate = aiOff() ? `<p>The AI assistant isn't available on this server.</p>`
    : aiNeedsLogin() ? `<p><b>Sign in to use the AI assistant.</b></p><p class="fine">It reads your résumé, chats with you and runs searches with the right filters and sort. Signing in keeps your résumé and applications in your account.</p>
      <button type="button" class="btn btn-sm btn-primary" id="ai-login">Sign in</button>` : "";
  $("#ai-gate").innerHTML = gate; $("#ai-gate").hidden = !gate; $("#ai-main").hidden = !!gate; $("#ai-new").hidden = !!gate;
  $("#ai-log").innerHTML = ai.log.length ? ai.log.map(m => `<div class="ai-msg ${m.role}">${m.html || esc(m.content)}</div>`).join("")
    + (ai.busy ? `<div class="ai-msg assistant ai-typing" aria-label="Thinking"><i></i><i></i><i></i></div>` : "")
    : `<div class="ai-hello"><p>Tell me what you're looking for and I'll search, set the filters and sort the results for you.</p>
      ${["Paid remote internships in machine learning", "Backend internships in India, closing soon", "What suits my résumé?"]
        .map(t => `<button type="button" class="chip ai-try">${esc(t)}</button>`).join("")}</div>`;
  $("#ai-log").scrollTop = $("#ai-log").scrollHeight;
  $("#ai-form button").disabled = ai.busy;
}
async function drawAiResume() {
  const box = $("#ai-resume");
  if (aiOff() || aiNeedsLogin()) { box.innerHTML = ""; return; }
  try {
    const r = await api("/api/resume");
    const e = r.education || {};
    box.innerHTML = r.uploaded
      ? `<span><b>Résumé:</b> ${esc([e.degree, e.grad_year && "graduating " + e.grad_year, `${(r.all_skills || []).length} skills`].filter(Boolean).join(" · "))}</span>
         <button type="button" class="link-btn" id="ai-resume-up">Replace</button>`
      : `<span>Add your résumé and I'll match roles to your skills.</span><button type="button" class="btn btn-sm" id="ai-resume-up">Upload résumé</button>`;
  } catch { box.innerHTML = ""; }
}
// the filter rail starts under the top bar, whatever height the bar has at this width
new ResizeObserver(() => document.documentElement.style.setProperty("--top-h", $(".topbar").offsetHeight + "px")).observe($(".topbar"));
const AI_MIN = 320, aiMax = () => Math.max(AI_MIN, Math.round(innerWidth * 0.7));
function setAiWidth(px, save = false) {
  const w = Math.min(aiMax(), Math.max(AI_MIN, Math.round(px)));
  document.documentElement.style.setProperty("--ai-w", w + "px");
  const rail = narrow() || panelHidden ? 0 : 276;
  document.body.classList.toggle("ai-tight", innerWidth - w - rail < 820);      // little room left beside it: compact the page
  $("#ai-grip").setAttribute("aria-valuenow", String(w));
  if (save) localStorage.setItem("ir.aiw", String(w / innerWidth));
}
const savedAiWidth = () => (+localStorage.getItem("ir.aiw") || 0.4) * innerWidth;
setAiWidth(savedAiWidth());
window.addEventListener("resize", () => setAiWidth(savedAiWidth()));
$("#ai-grip").addEventListener("pointerdown", e => {
  if (narrow()) return;
  e.preventDefault(); $("#ai-grip").setPointerCapture(e.pointerId); document.body.classList.add("ai-dragging");
  const move = ev => setAiWidth(innerWidth - ev.clientX);
  const up = ev => { setAiWidth(innerWidth - ev.clientX, true); document.body.classList.remove("ai-dragging");
    $("#ai-grip").removeEventListener("pointermove", move); $("#ai-grip").removeEventListener("pointerup", up); moveInk(); };
  $("#ai-grip").addEventListener("pointermove", move); $("#ai-grip").addEventListener("pointerup", up);
});
$("#ai-grip").addEventListener("keydown", e => {
  const now = $("#ai-panel").offsetWidth;
  if (e.key === "ArrowLeft") setAiWidth(now + 40, true); else if (e.key === "ArrowRight") setAiWidth(now - 40, true); else return;
  e.preventDefault(); moveInk();
});
$("#ai-grip").addEventListener("dblclick", () => { setAiWidth(innerWidth * 0.4, true); moveInk(); });
function openAi() {
  $("#ai-panel").hidden = false; document.body.classList.add("ai-open");
  $("#open-ai").setAttribute("aria-expanded", "true");
  drawAi(); drawAiResume(); setTimeout(moveInk, 220);
  (aiNeedsLogin() ? $("#ai-login") : $("#ai-input"))?.focus();
}
function closeAi() {
  $("#ai-panel").hidden = true; document.body.classList.remove("ai-open");
  $("#open-ai").setAttribute("aria-expanded", "false"); $("#open-ai").focus(); setTimeout(moveInk, 220);
}
$("#open-ai").addEventListener("click", () => $("#ai-panel").hidden ? openAi() : closeAi());
$("#ai-close").addEventListener("click", closeAi);
$("#ai-new").addEventListener("click", () => { ai.log = []; drawAi(); $("#ai-input").focus(); });
$("#ai-panel").addEventListener("keydown", e => { if (e.key === "Escape" && narrow()) closeAi(); });
$("#ai-panel").addEventListener("click", e => {
  if (e.target.id === "ai-login") { state.aiLogin = true; askLogin(null, "Sign in to use the AI assistant."); }
  else if (e.target.id === "ai-resume-up") openUpload();
  else if (e.target.closest(".ai-try")) { $("#ai-input").value = e.target.textContent; $("#ai-form").requestSubmit(); }
  else if (e.target.closest(".ai-open-job")) { e.preventDefault(); window.open(e.target.closest(".ai-open-job").href, "_blank", "noopener"); }
});
$("#ai-input").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#ai-form").requestSubmit(); } });
// what the plan changed, in words a student reads
const SORT_WORDS = { relevance: "best match", stipend: "highest pay", deadline: "deadline soonest", opening: "opening soonest", duration: "shortest duration", fit: "best résumé fit", newest: "newest" };
function planSummary(p) {
  const bits = [];
  if (p.clear_filters) bits.push("cleared your old filters");
  for (const [k, v] of Object.entries(p.filters || {})) {
    const val = Array.isArray(v) ? (k === "countries" ? v.map(regionName) : v).join(", ") || "any" : typeof v === "boolean" ? (v ? "on" : "off") : v;
    bits.push(`${k.replace(/_/g, " ")}: ${val}`);
  }
  if (p.sort) bits.push(`sorted by ${SORT_WORDS[p.sort] || p.sort}`);
  return bits;
}
const found = () => (state.results.totals?.match ?? state.results.match.length) + (state.results.totals?.needs_verification ?? state.results.needs_verification.length);
async function runPlan(p, fresh) {
  const changes = { ...(fresh ? { preset: "none" } : {}), ...(p.filters || {}) };
  if (p.sort) changes.sort = p.sort;
  if (fresh) setStage(null);
  $("#q").value = p.query || "";
  if (Object.keys(changes).length) await saveFilters(changes, true);
  if (p.query) await runSearch(); else await runSearch(null, true, true);
}
// returns the filters the student had set that were dropped to find anything, if any were
async function applyPlan(p) {
  const before = (state.chipList || []).map(c => c.label).concat(state.stage ? [{ live: "Live", future: "About to open", closed: "Closed" }[state.stage]] : []);
  await runPlan(p, p.clear_filters);
  let dropped = [];
  if (!found() && !p.clear_filters && before.length) {
    await runPlan(p, true);
    const now = new Set((state.chipList || []).map(c => c.label));
    if (found()) dropped = before.filter(b => !now.has(b));
  }
  state.tab = state.results.match.length || !state.results.needs_verification.length ? "match" : "needs_verification";
  render();
  return dropped;
}
$("#ai-form").addEventListener("submit", async e => {
  e.preventDefault();
  const text = $("#ai-input").value.trim();
  if (!text || ai.busy) return;
  if (aiNeedsLogin()) return drawAi();
  ai.log.push({ role: "user", content: text }); ai.busy = true; $("#ai-input").value = ""; drawAi();
  try {
    const p = await api("/api/assistant", { method: "POST", body: { messages: ai.log.slice(-10).map(m => ({ role: m.role, content: m.content })), filters: state.filters || {} } });
    let html = `<p>${esc(p.reply)}</p>`;
    if (p.search) {
      const dropped = await applyPlan(p);
      if (dropped.length) html += `<p class="ai-did">Nothing matched with your earlier filters (${esc(dropped.join(", "))}), so I cleared them.</p>`;
      const t = state.results.totals || {}, top = state.results[state.tab].slice(0, 3);
      const did = planSummary(p);
      html += `<p class="ai-did">${p.query ? `Searched <b>${esc(p.query)}</b>` : "Showing all postings"}${did.length ? " · " + esc(did.join(" · ")) : ""}</p>
        <p class="ai-count"><b>${t.match ?? 0}</b> matches · <b>${t.needs_verification ?? 0}</b> to verify</p>`
        + (top.length ? `<ol class="ai-jobs">${top.map(j => `<li><a class="ai-open-job" href="${esc(j.url)}">${esc(j.title)}</a><span> · ${esc(j.company)}</span></li>`).join("")}</ol>` : "");
    }
    ai.log.push({ role: "assistant", content: p.reply + (p.search ? ` (searched: ${p.query || "all postings"})` : ""), html });
  } catch (err) {
    ai.log.pop(); $("#ai-input").value = text;
    if (/401|sign in|signed in/i.test(err.message) && state.status?.accounts) signOut();
    ai.log.push({ role: "assistant", content: "", html: `<p class="fine err">${esc(err.message)}</p>`, error: true });
  }
  ai.log = ai.log.filter((m, i) => !m.error || i === ai.log.length - 1);
  ai.busy = false; drawAi(); $("#ai-input").focus();
});

(async function init() {
  if (location.protocol === "file:") return showOffline();
  try { await api("/healthz"); } catch (e) { return showOffline(e); }
  applyStatus(await api("/api/status"));
  api("/api/query-catalog").then(({ queries }) => { state.catalogQueries = queries; drawSuggestions(); }).catch(() => {});
  const s = state.status;
  $("#open-sources").hidden = s.hosted;
  $("#admin-link").hidden = !s.admin_enabled;
  if (s.hosted) {
    document.querySelectorAll("[data-local-only]").forEach(el => { el.hidden = true; });
  }
  syncAccountButtons();
  syncPanel();
  $("#fx-note").textContent = "Foreign pay converted at " + s.fx_note.replace("; edit app/config.py.", ".").replace(/^Approximate fixed rates/i, "fixed rates");
  $("#resume-ai-row").hidden = !s.llm;
  if (s.resume_vision) {
    $("#resume-file").accept += ",.png,.jpg,.jpeg";
    $("#resume-formats").textContent = "PDF, DOCX, PNG or JPG";
  }

  showFilters(await api("/api/filters"));
  if (!s.hosted) await Promise.all([loadSaved(), loadInbox(), loadApps()]); else await loadApps();
  document.querySelector(`[name=viewby][value="${state.by === "companies" ? "companies" : "postings"}"]`).checked = true;
  $("#co-sort").value = state.coSort;
  route(); render();
  if (s.hosted && location.search) applyUrl(); else if (!location.hash.startsWith("#/job/")) runSearch(null, true, true);
  api("/api/locations").then(c => { state.catalog = c; renderLocations(); filterChips(); }).catch(() => {});
  pollChanges();
})();
