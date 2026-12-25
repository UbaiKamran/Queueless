import { $, act, api, app, badge, clockTime, confirmBox, html, isHospital, line, live, loadConfig, minutes, now, openDialog,
  plural, post, priorityTag, render, signIn, signOut, site, syncClock, toast, topBar } from "./core.js";

const config = await loadConfig();
const me = await signIn(config, "/desk");
const saved = `queueless-counter-${site}`;
let counters = [], queues = [], data = null;
let counterId = Number(localStorage.getItem(saved)) || 0;

render(app, html`${topBar(config, "/desk")}<main class="wrap">
  <h1 class="vh">Staff desk</h1>
  <div class="desk-bar" id="bar"></div>
  <div class="desk-grid"><section class="panel" id="now" aria-live="polite"></section><section class="panel" id="line"></section></div></main>`);

const queue = (id) => queues.find((q) => q.id === id) ?? { name: "", prefix: "?" };

const refresh = live(async () => {
  try {
    [counters, queues] = await Promise.all([api("/counters"), api("/queues")]);
    if (!counters.some((c) => c.id === counterId)) counterId = (counters.find((c) => c.status === "open" && !c.serving_token) ?? counters[0])?.id ?? 0;
    data = counterId ? await api(`/counters/${counterId}/desk`) : null;
  } catch (e) {
    if (e.status === 401) location.reload(); // session ended
    throw e;
  }
  if (data) syncClock(data.server_time);
  draw();
});

function draw() {
  const open = data?.counter.status === "open";
  render($("#bar"), html`<label class="field">Your counter<select id="counter">${counters.map((c) => html`<option value="${c.id}" ${c.id === counterId && "selected"}>${c.name}${c.status === "closed" ? " (closed)" : ""}</option>`)}</select></label>
    ${data && html`<button id="toggle">${open ? "Close counter" : "Open counter"}</button><button id="walkin">Add a ${config.person}</button>`}
    <div class="status"><div>${me.display_name} <button class="quiet slim" id="out">Sign out</button></div>
    ${data && html`<div class="muted small">${data.served} served this shift${data.average_seconds != null && `, ${minutes(data.average_seconds)} on average`}</div>`}</div>`);
  if (!data) {
    render($("#now"), html`<h2>No counters yet</h2><p class="empty">A manager needs to add a counter on the Manager screen first.</p>`);
    return render($("#line"), "");
  }
  render($("#now"), data.current ? current(data.current) : open ? idle() : html`<h2>${data.counter.name} is closed</h2>
    <p class="empty">Open it to start calling ${config.people}.</p><button class="primary wide" data-do="toggle">Open counter</button>`);
  render($("#line"), waitingList());
}

function current(t) {
  const q = queue(t.queue_id);
  return html`<div data-line="${line(t.queue_id)}"><h2 class="with-badge">${badge(q)}${q.name}</h2>
    <p class="token now-token">${t.token}</p>
    ${t.name && html`<p class="now-who">${t.name}</p>`}
    ${t.note && html`<p style="margin-top:4px">${t.note}</p>`}
    <p style="margin-top:12px">${priorityTag(config, t.priority)} ${t.call_count > 1 && html`<span class="tag">Called ${t.call_count} times</span>`}</p>
    ${t.journey.length > 1 && html`<p class="muted small" style="margin-top:12px">Came from ${t.journey.slice(0, -1).map((s) => s.queue).join(", then ")}</p>`}
    <div class="timer"><strong data-since="${t.called_at}"></strong> <span class="muted">${t.expected_seconds ? `usually ${minutes(t.expected_seconds)}` : ""}</span>
      <div class="track"><div class="fill" data-fill-since="${t.called_at}" data-expected="${t.expected_seconds || 300}"></div></div></div>
    <div class="now-actions">
      <button class="primary" id="serve" data-do="serve">Done <kbd>D</kbd></button>
      <button id="recall" data-do="recall">Call again <kbd>R</kbd></button>
      <button id="skip" data-do="skip">No-show <kbd>S</kbd></button>
      <button id="transfer" class="wide" style="min-height:46px;font-size:1rem" data-do="transfer">Send to another ${isHospital ? "department" : "service"} <kbd>T</kbd></button>
    </div></div>`;
}
function idle() {
  const next = data.waiting[0];
  return html`<h2>${next ? "Ready for the next " + config.person : "Nobody is waiting"}</h2>
    ${next ? html`<p class="token now-token">${next.token}</p><p>${queue(next.queue_id).name}, waiting ${minutes(now() - next.queued_at)}</p>`
      : html`<p class="empty">New tickets for this counter appear here by themselves.</p>`}
    <button class="primary wide" id="next" data-do="next" style="margin-top:22px" ${!next && "disabled"}>Call next <kbd>N</kbd></button>`;
}
function due(t) {
  const left = t.due_at - now();
  return left < 0 ? html`<span class="late">${minutes(-left)} over target</span>` : html`<span class="muted">due in ${minutes(left)}</span>`;
}
function waitingList() {
  return html`<div class="panel-head"><h2>In line</h2><span class="muted">${plural(data.waiting.length, "person", "people")}</span></div>
    ${data.waiting.length ? data.waiting.slice(0, 40).map((t) => html`<div class="line-row ${t.red_flag ? "flagged" : ""}" data-line="${line(t.queue_id)}">
      <span class="token">${t.token}</span>
      <div><div>${t.name || html`<span class="muted">${queue(t.queue_id).name}</span>`} ${t.priority !== config.default_priority && priorityTag(config, t.priority)} ${t.red_flag && html`<span class="tag" style="color:var(--bad)">Danger sign: assess now</span>`}</div>
        <div class="muted small">${data.counter.queue_ids.length > 1 && t.name && queue(t.queue_id).name + (t.note ? ". " : "")}${t.note}</div></div>
      <div class="when"><div>${minutes(now() - t.queued_at)}</div>${due(t)}</div>
      <button class="slim edit" id="edit-${t.token}" data-edit="${t.token}">${isHospital ? "Triage" : "Edit"}<span class="vh"> ${t.token}</span></button></div>`)
      : html`<p class="empty">The line is empty.</p>`}
    ${data.missed.length > 0 && html`<div class="missed"><h3>Missed their call</h3><ul class="rows">${data.missed.map((t) => html`<li><span class="token">${t.token}</span><span class="grow">${t.name} <span class="muted">at ${clockTime(t.skipped_at)}</span></span>
      <button class="slim" id="back-${t.token}" data-restore="${t.token}">Back in line</button></li>`)}</ul></div>`}`;
}

const actions = {
  next: () => post(`/counters/${counterId}/next`),
  serve: () => post(`/tickets/${data.current.token}/serve`, { counter_id: counterId }),
  recall: async () => { await post(`/tickets/${data.current.token}/recall`, { counter_id: counterId }); toast(`${data.current.token} called again`); },
  skip: () => post(`/tickets/${data.current.token}/skip`, { counter_id: counterId }),
  toggle: () => api(`/counters/${counterId}`, { method: "PATCH", body: { status: data.counter.status === "open" ? "closed" : "open" } }),
};
async function run(name, button) {
  if (name === "transfer") return sendOn(data.current.token, counterId);
  if (name === "toggle" && data.current && !(await confirmBox("Close this counter?", `${data.current.token} goes back into the line, in the same place as before.`, "Close counter"))) return;
  await act(button, actions[name]);
  await refresh();
  if (["serve", "skip"].includes(name)) $("#next")?.focus();
  if (name === "next") $("#serve")?.focus();
}

app.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.do) run(b.dataset.do, b);
  else if (b.id === "toggle") run("toggle", b);
  else if (b.id === "out") signOut();
  else if (b.id === "walkin") addWalkIn();
  else if (b.dataset.edit) editTicket(data.waiting.find((t) => t.token === b.dataset.edit));
  else if (b.dataset.restore) act(b, async () => { await post(`/tickets/${b.dataset.restore}/restore`); refresh(); });
});
app.addEventListener("change", (e) => {
  if (e.target.id !== "counter") return;
  counterId = Number(e.target.value); localStorage.setItem(saved, counterId); refresh();
});
let keyBusy = false;
addEventListener("keydown", async (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey || e.repeat || keyBusy || $("dialog") || /INPUT|SELECT|TEXTAREA/.test(e.target.tagName)) return;
  const name = { n: "next", d: "serve", r: "recall", s: "skip", t: "transfer" }[e.key.toLowerCase()];
  if (!name || !data) return;
  const allowed = name === "next" ? !data.current && data.counter.status === "open" && data.waiting.length : data.current;
  if (!allowed) return;
  keyBusy = true;
  try { await run(name); } finally { keyBusy = false; }
});

const priorityChoices = (selected) => html`<fieldset><legend>${isHospital ? "Triage level" : "Priority"}</legend>
  ${config.priorities.map((p) => html`<label class="check"><input type="radio" name="priority" value="${p.code}" ${p.code === selected && "checked"}>
    <span>${priorityTag(config, p.code)} <span class="muted">${p.help}. ${p.target_minutes ? `Within ${minutes(p.target_minutes * 60)}` : "Straight away"}</span></span></label>`)}</fieldset>`;
const serviceOptions = (except) => queues.filter((q) => q.id !== except).map((q) => html`<option value="${q.id}">${q.name} (${q.waiting} waiting)</option>`);

function submitting(d, work) {
  $("form", d).onsubmit = async (e) => {
    e.preventDefault();
    const b = $("button.primary", d); b.disabled = true;
    try { await work(e.target); d.close(); refresh(); } catch (err) { $(".form-error", d).textContent = err.message; b.disabled = false; }
  };
}
function sendOn(token, fromCounter) {
  const d = openDialog(html`<h2>Send ${token} on</h2><form class="stack" style="margin-top:16px">
    <p>They keep the same ticket and get a shorter target, because they have already waited once.</p>
    <label class="field">Send to<select name="queue">${serviceOptions(data.current.queue_id)}</select></label>
    <p class="form-error" role="alert"></p><div class="actions"><button class="primary">Send</button><button type="button" data-close>Go back</button></div></form>`);
  submitting(d, (f) => post(`/tickets/${token}/transfer`, { queue_id: Number(f.queue.value), counter_id: fromCounter }));
}
function editTicket(t) {
  if (!t) return;
  const d = openDialog(html`<h2>${t.token} ${t.name}</h2><form class="stack" style="margin-top:16px">
    ${t.note && html`<p class="note ${t.red_flag ? "alert" : ""}">${t.note}</p>`}
    ${priorityChoices(t.priority)}
    <label class="field">${isHospital ? "Department" : "Service"}<select name="queue"><option value="">${queue(t.queue_id).name} (stay here)</option>${serviceOptions(t.queue_id)}</select></label>
    <p class="form-error" role="alert"></p>
    <div class="actions"><button class="primary">Save</button><button type="button" data-close>Go back</button><button type="button" class="quiet danger" data-cancel>Remove from line</button></div></form>`);
  submitting(d, async (f) => {
    const p = f.querySelector("[name=priority]:checked").value;
    if (p !== t.priority || t.red_flag) await post(`/tickets/${t.token}/priority`, { priority: p });
    if (f.queue.value) await post(`/tickets/${t.token}/transfer`, { queue_id: Number(f.queue.value) });
  });
  $("[data-cancel]", d).onclick = async () => {
    d.close();
    if (await confirmBox(`Remove ${t.token} from the line?`, "Their ticket is cancelled and cannot be brought back.", "Remove")) act(null, async () => { await post(`/tickets/${t.token}/cancel`); refresh(); });
  };
}
function addWalkIn() {
  const d = openDialog(html`<h2>Add a ${config.person}</h2><form class="stack" style="margin-top:16px">
    <label class="field">${isHospital ? "Department" : "Service"}<select name="queue">${queues.filter((q) => q.accepting).map((q) => html`<option value="${q.id}" ${q.id === data.counter.queue_ids[0] && "selected"}>${q.name}</option>`)}</select></label>
    <label class="field">Name <span>(optional)</span><input name="who" maxlength="100" autocomplete="off"></label>
    <label class="field">${isHospital ? "Patient number" : "Phone or account number"} <span>(optional, stops double tickets)</span><input name="ref" maxlength="100" autocomplete="off"></label>
    <label class="field">Note <span>(optional)</span><input name="memo" maxlength="200" autocomplete="off"></label>
    ${priorityChoices(config.default_priority)}
    <p class="form-error" role="alert"></p><div class="actions"><button class="primary">Give a ticket</button><button type="button" data-close>Go back</button></div></form>`);
  submitting(d, async (f) => {
    const t = await post(`/queues/${f.queue.value}/tickets`, {
      name: f.who.value.trim() || undefined, customer_ref: f.ref.value.trim() || undefined, note: f.memo.value.trim() || undefined,
      priority: f.querySelector("[name=priority]:checked").value,
    });
    toast(`Ticket ${t.token} added`);
  });
}
