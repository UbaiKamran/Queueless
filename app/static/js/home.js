import { $, act, api, app, askSooner, badge, html, isHospital, line, live, loadConfig, openDialog, post, randomKey,
  render, rosette, site, soonerButtons, topBar, waitRange } from "./core.js";

const TEXT = {
  bank: { title: "What can we help you with?", intro: "Tap a service to get your ticket. No need to stand in line: come up when we call you." },
  hospital: { title: "Where do you need to go?", intro: "Tap a department to get your ticket, then take a seat. If this is an emergency, tell the nearest member of staff now." },
  campus: { title: "Which office do you need?", intro: "Tap an office to get your ticket. Check what to bring first, then wait anywhere: your phone will tell you when to come." },
};
const kiosk = new URLSearchParams(location.search).has("kiosk");
const config = await loadConfig();
const savedKey = `queueless-ticket-${site}`;
let services = [], mine = null;

document.body.classList.toggle("kiosk", kiosk);
render(app, html`${topBar(config, "")}
  <main class="wrap">
    <div class="home-head">
      <h1>${TEXT[site].title}</h1>
      <p>${TEXT[site].intro}</p>
    </div>
    <div id="mine"></div>
    <ol class="services ${isHospital ? "sign" : ""}" id="services"></ol>
  </main>`);

const waitWords = (q) => !q.accepting ? "Not taking tickets now" : waitRange(q, "Opens later");

function bankService(q) {
  return html`<li><button class="service" id="q${q.id}" data-id="${q.id}" ${!q.accepting && "disabled"}>
    <span class="mark">${rosette(q.prefix)}<b>${q.prefix}</b></span>
    <span class="what"><span class="name">${q.name}</span><span class="muted">${q.description}</span>
      <span class="wait">${waitWords(q)}<span class="muted" style="font-weight:400"> · ${q.waiting ? `${q.waiting} waiting` : "nobody waiting"}</span></span></span>
  </button></li>`;
}
function campusService(q) {
  return html`<li><button class="service" id="q${q.id}" data-id="${q.id}" ${!q.accepting && "disabled"}>
    <span class="call-no">${q.prefix}</span><span class="name">${q.name}</span>
    <span class="ruled"><span>${q.description}</span><span><em>Bring</em> ${q.bring || "nothing special"}</span><span><em>Where</em> ${q.location}</span></span>
    <span class="wait">${waitWords(q)}<small>${q.waiting ? `${q.waiting} waiting` : "nobody waiting"}</small></span>
  </button></li>`;
}
function hospitalService(q, i, all) {
  // Column n-1-i counted from the left: the first department uses the innermost line, so lines never cross.
  const step = innerWidth <= 640 ? 9 : 15, start = innerWidth <= 640 ? 8 : 24, end = all.length * step + (innerWidth <= 640 ? 26 : 58);
  const x = (j) => start + (all.length - 1 - j) * step;
  return html`<li style="--n:${all.length}">
    <button class="service" id="q${q.id}" data-id="${q.id}" data-line="${line(q.id)}" ${!q.accepting && "disabled"}>
      ${all.slice(i + 1).map((o, k) => html`<i class="lane" data-line="${line(o.id)}" style="left:${x(i + 1 + k)}px"></i>`)}
      <i class="turn" style="left:${x(i)}px;width:${end - x(i) + 6}px"></i>
      ${badge(q)}
      <span class="what"><span class="name">${q.name}</span><span class="muted">${q.location}${q.location && q.description && ". "}${q.description}</span></span>
      <span class="wait">${waitWords(q)}<small>${q.waiting ? `${q.waiting} waiting` : "nobody waiting"}</small></span>
    </button></li>`;
}
const draw = () => render($("#services"), services.length
  ? services.map({ bank: bankService, hospital: hospitalService, campus: campusService }[site])
  : html`<li class="empty">No services are set up yet. A manager can add them on the Manager screen.</li>`);

live(async () => {
  services = await api("/queues");
  draw();
  const key = !kiosk && localStorage.getItem(savedKey);
  if (!key) return;
  const t = await api(`/track/${key}`).catch((e) => { if (e.status === 404) localStorage.removeItem(savedKey); });
  mine = t && ["waiting", "serving"].includes(t.status) ? t : null;
  render($("#mine"), mine
    ? html`<div class="note mine"><span>You already have ticket <strong>${t.token}</strong> for ${t.queue.name}.</span>
        <a class="btn slim" href="/${site}/ticket/${key}">Open my ticket</a></div>` : "");
});
addEventListener("resize", () => services.length && draw());

// One tap: the ticket is issued straight away. Anything else is an optional tap on the ticket itself.
const retryKeys = new Map(); // a double tap or a retry returns the same ticket
$("#services").onclick = (e) => {
  const button = e.target.closest("[data-id]");
  if (!button) return;
  const id = Number(button.dataset.id);
  if (mine?.queue.id === id) { location.href = `/${site}/ticket/${mine.key}`; return; }
  if (!retryKeys.has(id)) retryKeys.set(id, randomKey());
  act(button, async () => {
    const t = await post(`/queues/${id}/tickets`, {}, { "Idempotency-Key": retryKeys.get(id) });
    retryKeys.delete(id);
    if (kiosk) return kioskDone(t);
    localStorage.setItem(savedKey, t.key);
    location.href = `/${site}/ticket/${t.key}`;
  });
};

function kioskDone(ticket) {
  const d = openDialog(html`<div class="kiosk-done"></div>`);
  let closing;
  const show = (t) => {
    render($(".kiosk-done", d), html`<h2>Your ticket for ${t.queue.name}</h2>
      <p class="token">${t.token}</p><p><strong>${waitRange(t, "We will call you when a counter opens")}</strong></p>
      ${t.red_flag && html`<p class="note alert" role="alert"><strong>Tell the nearest member of staff now.</strong> Your ticket has been moved up.</p>`}
      <div class="qr-row"><img src="/api/${site}/track/${t.key}/qr.svg" alt="QR code for this ticket"><p>Scan to follow your place on your phone, or watch the screen.</p></div>
      ${soonerButtons(config, t)}
      <button class="primary wide" data-close>Done</button>`);
    clearTimeout(closing);
    closing = setTimeout(() => d.open && d.close(), 25000);
  };
  show(ticket);
  d.addEventListener("click", (e) => {
    const b = e.target.closest("[data-sooner]");
    if (b) act(b, async () => show(await askSooner(ticket.key, b.dataset.sooner)));
  });
}
