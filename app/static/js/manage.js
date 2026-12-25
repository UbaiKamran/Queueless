import { $, act, api, app, badge, clockTime, confirmBox, html, isHospital, line, live, loadConfig, minutes, openDialog,
  plural, post, raw, render, sentence, signIn, signOut, site, syncClock, toast, topBar } from "./core.js";
import { flowChart } from "./chart.js";

const config = await loadConfig();
const me = await signIn(config, "/manage", true);
const TABS = { today: "Today", services: isHospital ? "Departments" : "Services", counters: isHospital ? "Rooms and counters" : "Counters", staff: "Staff", activity: "Activity" };
const tab = () => (location.hash.slice(1) in TABS ? location.hash.slice(1) : "today");
let queues = [], counters = [];

render(app, html`${topBar(config, "/manage")}<main class="wrap"><h1 class="vh">Manager</h1>
  <nav class="tabs" id="tabs" aria-label="Manager sections"></nav><div id="demo"></div><div id="view"></div></main>`);

const percent = (v) => v == null ? "–" : `${Math.round(v * 100)}%`;
const orDash = (s) => s == null ? "–" : minutes(s);
const queue = (id) => queues.find((q) => q.id === id) ?? { name: "", prefix: "?", id: 1 };

const refresh = live(async () => {
  const current = tab();
  render($("#tabs"), html`${Object.entries(TABS).map(([k, v]) => html`<a href="#${k}" id="tab-${k}" ${k === current && raw("aria-current=\"page\"")}>${v}</a>`)}
    <span style="margin-left:auto;align-self:center">${me.display_name} <button class="quiet slim" data-out>Sign out</button></span>`);
  try {
    [queues, counters] = await Promise.all([api("/queues"), api("/counters")]);
    const [content, demo] = await Promise.all([VIEWS[current](), config.demo ? api("/demo") : null]);
    if (current !== tab()) return;
    // Do not redraw a form while someone is filling it in.
    if (!$("#view form")?.contains(document.activeElement) || $("#view").dataset.tab !== current) {
      $("#view").dataset.tab = current;
      render($("#view"), content);
      if (current === "today") flowChart($("#flow"), latest.flow);
    }
    if (demo) render($("#demo"), html`<div class="demo-bar"><span class="muted">Demo tools</span>
      <button class="slim" id="autopilot" data-on="${!demo.autopilot}">${demo.autopilot ? "Stop the simulation" : "Simulate a busy day"}</button>
      <button class="slim" id="reset">Load fresh sample data</button><a class="btn slim" href="/${site}?kiosk" target="_blank">Open kiosk</a></div>`);
  } catch (e) {
    if (e.status === 401 || e.status === 403) location.reload();
    throw e;
  }
});
addEventListener("hashchange", refresh);
addEventListener("redrawn", () => latest && flowChart($("#flow"), latest.flow));

let latest;
const VIEWS = {
  async today() {
    const d = latest = await api("/insights");
    syncClock(d.server_time);
    return html`${advice(d.recommendation, d)}
      <dl class="stats">
        <div><dt>Waiting now</dt><dd>${d.waiting}</dd></div><div><dt>At a counter</dt><dd>${d.serving}</dd></div>
        <div><dt>Served, last ${d.hours} h</dt><dd>${d.served}</dd></div><div><dt>Average wait</dt><dd>${orDash(d.average_wait_seconds)}</dd></div>
        <div><dt>Called within target</dt><dd>${percent(d.on_target)}</dd></div></dl>
      <div class="manage-grid">
        <section class="panel"><div class="panel-head"><h2>Arrivals and visits finished</h2><span class="legend"><span><i class="key s1"></i>Arrived</span><span><i class="key s2"></i>Finished</span></span></div>
          <div class="chart" id="flow"></div></section>
        <section class="panel"><div class="panel-head"><h2>Likely to miss their target</h2><span class="muted">${d.at_risk.length} of ${d.waiting}</span></div>
          ${d.at_risk.length ? html`<ul class="rows">${d.at_risk.slice(0, 6).map((t) => html`<li data-line="${line(t.queue_id)}"><span class="token">${t.token}</span><span class="grow">${queue(t.queue_id).name}</span><span class="late">${t.late_by_seconds == null ? "no counter open" : `${minutes(t.late_by_seconds)} late`}</span></li>`)}</ul>
            ${d.at_risk.length > 6 && html`<p class="muted small" style="margin-top:8px">and ${d.at_risk.length - 6} more</p>`}` : html`<p class="empty">Everyone waiting should be called in time.</p>`}</section>
        <section class="panel full"><div class="panel-head"><h2>${TABS.services}</h2><a href="/api/${site}/insights/export.csv" download>Download as CSV</a></div><div class="scroll"><table>
          <thead><tr><th>${isHospital ? "Department" : "Service"}</th><th class="num">Waiting</th><th class="num">Longest wait now</th><th class="num">Served</th><th class="num">Average wait</th><th class="num">Average visit</th><th>Called within target</th></tr></thead>
          <tbody>${d.services.map((s) => html`<tr data-line="${line(s.id)}"><td><span class="with-badge">${badge(s)}${s.name}${!s.accepting && html` <span class="tag">Paused</span>`}</span></td><td class="num">${s.waiting}</td><td class="num">${s.waiting ? minutes(s.longest_wait_seconds) : "–"}</td><td class="num">${s.served}</td><td class="num">${orDash(s.average_wait_seconds)}</td><td class="num">${orDash(s.average_service_seconds)}</td>
            <td><div class="meter"><i><b style="width:${(s.on_target ?? 0) * 100}%"></b></i><span>${percent(s.on_target)}</span></div></td></tr>`)}</tbody></table></div></section>
        <section class="panel full"><h2 style="margin-bottom:14px">${TABS.counters}</h2><div class="scroll"><table>
          <thead><tr><th>Name</th><th>Now</th><th class="num">Served</th><th class="num">Average visit</th><th></th></tr></thead>
          <tbody>${d.counters.map((c) => html`<tr><td>${c.name}</td><td>${c.status === "closed" ? html`<span class="muted">Closed</span>` : c.serving_token ? html`<strong>${c.serving_token}</strong> for <span data-since="${c.called_at}"></span>` : "Free"}</td><td class="num">${c.served}</td><td class="num">${orDash(c.average_service_seconds)}</td><td class="num">${toggle(c)}</td></tr>`)}</tbody></table></div></section>
      </div>`;
  },
  async services() {
    return html`<div class="two-forms"><section class="panel"><h2 style="margin-bottom:8px">${TABS.services}</h2><ul class="rows">
      ${queues.map((q) => html`<li data-line="${line(q.id)}"><strong class="with-badge" style="min-width:2.2rem">${isHospital ? badge(q) : q.prefix}</strong><span class="grow"><strong>${q.name}</strong>${!q.accepting && html` <span class="tag">Paused</span>`}<br><span class="muted small">${q.location}. Usually ${minutes(q.default_service_seconds)}</span></span>
        <button class="slim" data-pause="${q.id}">${q.accepting ? "Pause" : "Resume"}</button><button class="slim" data-edit-queue="${q.id}">Edit</button><button class="slim quiet danger" data-del-queue="${q.id}">Delete</button></li>`)}
      ${!queues.length && html`<li class="empty">Nothing here yet. Add the first one with the form.</li>`}</ul></section>
      <section class="panel"><h2 style="margin-bottom:16px">Add a ${isHospital ? "department" : "service"}</h2><form class="stack" id="add-queue">${queueFields({}, true)}<p class="form-error" role="alert"></p><button class="primary">Add</button></form></section></div>`;
  },
  async counters() {
    return html`<div class="two-forms"><section class="panel"><h2 style="margin-bottom:8px">${TABS.counters}</h2><ul class="rows">
      ${counters.map((c) => html`<li><span class="grow"><strong>${c.name}</strong>${c.status === "closed" && html` <span class="muted">closed</span>`}<br><span class="muted small">${c.queue_ids.map((id) => queue(id).name).join(", ") || "Serves nothing yet"}</span></span>
        ${toggle(c)}<button class="slim" data-edit-counter="${c.id}">Edit</button><button class="slim quiet danger" data-del-counter="${c.id}">Delete</button></li>`)}
      ${!counters.length && html`<li class="empty">No counters yet.</li>`}</ul></section>
      <section class="panel"><h2 style="margin-bottom:16px">Add a counter</h2><form class="stack" id="add-counter">${counterFields({ queue_ids: [] })}<p class="form-error" role="alert"></p><button class="primary">Add</button></form></section></div>`;
  },
  async staff() {
    const people = await api("/staff");
    return html`<div class="two-forms"><section class="panel"><h2 style="margin-bottom:8px">Staff accounts</h2><ul class="rows">${people.map((p) => html`<li><span class="grow"><strong>${p.display_name}</strong><br><span class="muted small">${p.username}, ${p.role}</span></span>
        ${p.id === me.id ? html`<span class="muted">You</span>` : html`<button class="slim quiet danger" data-del-staff="${p.id}" data-name="${p.display_name}">Remove</button>`}</li>`)}</ul></section>
      <section class="panel"><h2 style="margin-bottom:16px">Add someone</h2><form class="stack" id="add-staff" autocomplete="off">
        <label class="field">Name<input name="display_name" required maxlength="100"></label>
        <label class="field">Username<input name="username" required pattern="[A-Za-z0-9._\\-]{2,40}" autocapitalize="none"></label>
        <label class="field">Passcode <span>(8 characters or more)</span><input name="passcode" type="password" minlength="8" required autocomplete="new-password"></label>
        <label class="field">Role<select name="role"><option value="agent">Agent: works a counter</option><option value="manager">Manager: also sees figures and set-up</option></select></label>
        <p class="form-error" role="alert"></p><button class="primary">Add</button></form></section></div>`;
  },
  async activity() {
    const events = await api("/events?limit=100");
    return html`<section class="panel" style="margin-bottom:48px"><h2>Activity</h2><p class="muted" style="margin:4px 0 14px">Every action is recorded and cannot be edited. Names are never stored here.</p>
      <div class="scroll"><table><thead><tr><th>Time</th><th>What</th><th>Ticket</th><th>Where</th><th>Who</th></tr></thead><tbody>
      ${events.map((e) => html`<tr><td>${clockTime(e.at)}</td><td>${sentence(e.type.replaceAll("_", " ")).slice(0, -1)}${e.detail && html` <span class="muted">${e.detail}</span>`}</td><td>${e.token}</td><td>${[e.queue, e.counter].filter(Boolean).join(", ")}</td><td>${e.actor}</td></tr>`)}</tbody></table></div></section>`;
  },
};

const toggle = (c) => html`<button class="slim" data-toggle="${c.id}" data-to="${c.status === "open" ? "closed" : "open"}">${c.status === "open" ? "Close" : "Open"}</button>`;

function advice(r, d) {
  if (!r) return "";
  const text = r.unblocked
    ? `${plural(r.unblocked, "person is", "people are")} waiting for a service that no open counter covers.`
    : r.longest_after_seconds < r.longest_before_seconds - 60
      ? `The longest wait would drop from ${minutes(r.longest_before_seconds)} to ${minutes(r.longest_after_seconds)}, and people would wait ${minutes(r.average_saved_seconds)} less on average.`
      : `The ${d.waiting} people waiting would each wait ${minutes(r.average_saved_seconds)} less on average.`;
  return html`<section class="advice"><div><h2>Open ${r.counter} next</h2><p>${text}</p></div><button data-toggle="${r.counter_id}" data-to="open">Open ${r.counter}</button></section>`;
}
const queueFields = (q, isNew) => html`
  <label class="field">Name<input name="name" required maxlength="100" value="${q.name}"></label>
  ${isNew && html`<label class="field">Ticket letters <span>(1 to 4, like C in C-014)</span><input name="prefix" required pattern="[A-Za-z]{1,4}" maxlength="4"></label>`}
  <label class="field">Usual visit length <span>(minutes)</span><input name="mins" type="number" min="0.5" max="1440" step="0.5" required value="${(q.default_service_seconds ?? 300) / 60}"></label>
  <label class="field">What it covers<input name="description" maxlength="200" value="${q.description}"></label>
  <label class="field">Where to wait<input name="location" maxlength="200" value="${q.location}"></label>
  <label class="field">What to bring<input name="bring" maxlength="200" value="${q.bring}"></label>`;
const readQueue = (f) => ({
  name: f.elements.namedItem("name").value, default_service_seconds: Math.round(f.mins.value * 60),
  description: f.description.value, location: f.location.value, bring: f.bring.value,
});
const counterFields = (c) => html`<label class="field">Name<input name="name" required maxlength="100" value="${c.name}"></label>
  <fieldset><legend>Serves</legend>${queues.map((q) => html`<label class="check"><input type="checkbox" name="serves" value="${q.id}" ${c.queue_ids.includes(q.id) && "checked"}><span>${q.name}</span></label>`)}</fieldset>`;
const readCounter = (f) => {
  const queue_ids = [...f.querySelectorAll("[name=serves]:checked")].map((i) => Number(i.value));
  if (!queue_ids.length) throw new Error("Choose at least one service for this counter.");
  return { name: f.elements.namedItem("name").value, queue_ids };
};

async function submit(form, work, done) {
  const b = $("button.primary", form); b.disabled = true;
  try { await work(); document.activeElement?.blur(); done?.(); await refresh(); } catch (e) { $(".form-error", form).textContent = e.message; }
  b.disabled = false;
}
app.addEventListener("submit", (e) => {
  e.preventDefault();
  const f = e.target;
  $(".form-error", f).textContent = "";
  const added = () => { f.reset(); toast("Added"); };
  if (f.id === "add-queue") submit(f, () => post("/queues", { ...readQueue(f), prefix: f.prefix.value }), added);
  if (f.id === "add-counter") submit(f, async () => post("/counters", readCounter(f)), added);
  if (f.id === "add-staff") submit(f, () => post("/staff", { display_name: f.display_name.value, username: f.username.value, passcode: f.passcode.value, role: f.role.value }), added);
});
function editDialog(title, fields, save) {
  const d = openDialog(html`<h2 style="margin-bottom:16px">${title}</h2><form class="stack">${fields}<p class="form-error" role="alert"></p>
    <div class="actions"><button class="primary">Save</button><button type="button" data-close>Go back</button></div></form>`);
  $("form", d).onsubmit = (e) => { e.preventDefault(); submit(e.target, async () => save(e.target), () => d.close()); };
}
const patch = (path, body) => api(path, { method: "PATCH", body });
const remove = async (b, path, title, text) => {
  if (await confirmBox(title, text, "Delete")) act(b, async () => { await api(path, { method: "DELETE" }); refresh(); });
};

app.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const s = b.dataset;
  if ("out" in s) signOut();
  else if (s.toggle) act(b, async () => { await patch(`/counters/${s.toggle}`, { status: s.to }); await refresh(); });
  else if (s.pause) act(b, async () => { await patch(`/queues/${s.pause}`, { accepting: !queue(Number(s.pause)).accepting }); await refresh(); });
  else if (s.editQueue) { const q = queue(Number(s.editQueue)); editDialog(`Edit ${q.name}`, queueFields(q), (f) => patch(`/queues/${q.id}`, readQueue(f))); }
  else if (s.editCounter) { const c = counters.find((x) => x.id === Number(s.editCounter)); editDialog(`Edit ${c.name}`, counterFields(c), (f) => patch(`/counters/${c.id}`, readCounter(f))); }
  else if (s.delQueue) { const q = queue(Number(s.delQueue)); remove(b, `/queues/${q.id}`, `Delete ${q.name}?`, `This also deletes its ${plural(q.waiting, "waiting ticket")} and all its past figures. To stop new tickets only, use Pause.`); }
  else if (s.delCounter) { const c = counters.find((x) => x.id === Number(s.delCounter)); remove(b, `/counters/${c.id}`, `Delete ${c.name}?`, "Its past figures are deleted too. Anyone being served goes back to their place in line."); }
  else if (s.delStaff) remove(b, `/staff/${s.delStaff}`, `Remove ${s.name}?`, "They are signed out straight away.");
  else if (b.id === "autopilot") act(b, async () => { await post("/demo/autopilot", { on: s.on === "true" }); toast(s.on === "true" ? "Simulation running. Open the waiting-room screen to watch." : "Simulation stopped"); await refresh(); });
  else if (b.id === "reset") confirmBox("Load fresh sample data?", "This replaces every service, counter and ticket in this edition. Staff accounts stay.", "Replace everything")
    .then((yes) => yes && act(b, async () => { await post("/demo/reset"); toast("Fresh sample day loaded"); await refresh(); }));
});
