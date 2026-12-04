const $ = selector => document.querySelector(selector);
const format = new Intl.NumberFormat();
let token = "";
let revision = 0;

async function api(path, options = {}) {
  const headers = token ? { Authorization: "Bearer " + token } : {};
  if (options.body) headers["Content-Type"] = "application/json";
  const response = await fetch(path, { ...options, headers });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(typeof data.detail === "string" ? data.detail : "Request failed.");
    error.status = response.status;
    throw error;
  }
  return data;
}

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function table(selector, rows, columns, empty) {
  const body = $(selector);
  body.replaceChildren();
  for (const cells of rows) {
    const row = element("tr", "");
    row.append(...cells.map(value => element("td", value)));
    body.append(row);
  }
  if (!rows.length) {
    const row = element("tr", "");
    const cell = element("td", empty);
    cell.colSpan = columns;
    row.append(cell);
    body.append(row);
  }
}

function render(data) {
  const sum = key => data.daily.reduce((total, day) => total + Number(day[key]), 0);
  const searches = sum("searches");
  const totals = [
    ["Searches", searches], ["Failed", sum("failures")], ["Empty results", sum("empty_results")],
    ["Browse searches", sum("browse_searches")], ["Searches with source warnings", sum("source_warning_searches")],
    ["Mean latency", searches ? Math.round(sum("total_duration_ms") / searches) + " ms" : "-"],
  ];
  $("#totals").replaceChildren(...totals.map(([label, value]) => {
    const group = document.createElement("div");
    group.append(element("dt", label), element("dd", typeof value === "number" ? format.format(value) : value));
    return group;
  }));
  const labels = { llm: "Gemma", synonym_map: "Local expansion", edited: "Edited keywords", other: "Other" };
  table("#history tbody", data.daily.map(d => [d.day, labels[d.expansion], d.searches, d.failures,
    d.empty_results, Math.round(d.total_duration_ms / d.searches) + " ms"]), 6, "No searches recorded in this period.");
  table("#sources tbody", Object.entries(data.live_sources).map(([name, s]) => [
    name, s.ok, s.failed, s.latency_ms_p95 == null ? "-" : s.latency_ms_p95 + " ms", s.breaker,
  ]), 5, "No source requests in this server instance yet.");
}

function signOut() {
  revision++;
  token = "";
  $("#login").hidden = false;
  $("#dashboard").hidden = true;
  for (const selector of ["#totals", "#history tbody", "#sources tbody"]) $(selector).replaceChildren();
}

async function refresh() {
  const current = ++revision;
  $("#message").textContent = "Loading analytics...";
  try {
    const data = await api("/api/admin/analytics?days=" + $("#period").value);
    if (current !== revision) return;
    render(data);
    $("#login").hidden = true;
    $("#dashboard").hidden = false;
    $("#message").textContent = "";
  } catch (error) {
    if (current !== revision) return;
    if (error.status === 401 || error.status === 403 || $("#dashboard").hidden) signOut();
    $("#message").textContent = error.message;
  }
}

$("#login").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    token = (await api("/api/account/login", {
      method: "POST", body: JSON.stringify(Object.fromEntries(new FormData(form))),
    })).access_token;
    await refresh();
  } catch (error) {
    $("#message").textContent = error.message;
  } finally {
    form.reset();
    button.disabled = false;
  }
});

$("#period").addEventListener("change", refresh);
$("#refresh").addEventListener("click", refresh);
$("#logout").addEventListener("click", () => {
  signOut();
  $("#message").textContent = "";
});
