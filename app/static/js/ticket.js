import { $, act, api, app, askSooner, clockTime, confirmBox, html, isCampus, isHospital, line, live, loadConfig, plural, post,
  render, rosette, site, soonerButtons, toast, topBar, waitRange } from "./core.js";

const key = location.pathname.split("/").pop();
const config = await loadConfig();
let last = null;
render(app, html`${topBar(config, null)}<main class="wrap"><div class="ticket-page" id="page" aria-live="polite"></div></main>`);

const refresh = live(async () => {
  let t;
  try { t = await api(`/track/${key}`); } catch (e) {
    if (e.status !== 404) throw e;
    render($("#page"), html`<h1>We can't find this ticket</h1><p style="margin:14px 0 20px">The link may be incomplete, or the service was removed. You can take a new ticket.</p><a class="btn primary" href="/${site}">Take a ticket</a>`);
    return;
  }
  const calledNow = t.status === "serving" && last && (last.status !== "serving" || t.call_count > last.call_count);
  if (calledNow) { navigator.vibrate?.([300, 120, 300, 120, 300]); chime(); }
  last = t;
  document.title = t.status === "serving" ? `Go to ${t.counter} · ${t.token}` : t.status === "waiting" ? `${t.ahead} ahead · ${t.token}` : t.token;
  draw(t);
});

function chime() {
  try {
    const ctx = new AudioContext();
    [660, 880].forEach((f, i) => {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.frequency.value = f; o.connect(g).connect(ctx.destination);
      g.gain.setValueAtTime(0.25, ctx.currentTime + i * 0.25); g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + i * 0.25 + 0.6);
      o.start(ctx.currentTime + i * 0.25); o.stop(ctx.currentTime + i * 0.25 + 0.6);
    });
  } catch { /* sound is a bonus; the page already says it */ }
}

function headline(t) {
  if (t.status === "serving") return html`<div class="your-turn"><span>It's your turn. Go to</span><strong>${t.counter}</strong><span>${t.queue.location}</span></div>`;
  if (t.status === "waiting") return html`<p class="big-wait">${t.ahead ? `${plural(t.ahead, "person", "people")} ahead of you` : "You're next"}</p>
    <p style="font-size:1.15rem;margin-top:6px">${t.eta_seconds == null ? "No counter is open for this service yet. You keep your place."
      : t.eta_seconds < 45 ? "Please stay close by, we will call you any moment."
      : html`Expected wait: <strong>${waitRange(t)}</strong>`}</p>`;
  if (t.status === "skipped") return html`<p class="big-wait">We called you but missed you</p><p style="margin-top:6px">Speak to any member of staff before ${clockTime(t.completed_at + t.restore_seconds)} and they can put you back in line.</p>`;
  if (t.status === "served") return html`<p class="big-wait">All done</p><p style="margin-top:6px">Your visit finished at ${clockTime(t.completed_at)}. Thank you for coming in.</p>`;
  return html`<p class="big-wait">This ticket is cancelled</p><p style="margin-top:6px">You are no longer in line. Take a new ticket if you still need us.</p>`;
}

function footer(t) {
  if (t.status !== "waiting" && t.status !== "serving") return "";
  return html`<div class="slip-foot"><img class="qr" src="/api/${site}/track/${t.key}/qr.svg" alt="QR code for this ticket">
    <p>Scan to open this ticket on another phone. Keep it private: anyone with the link can cancel your place.</p></div>`;
}

function bankTicket(t) {
  return html`<article class="slip">${rosette(t.queue.prefix)}
    <h1 style="font-size:1.5rem">${t.queue.name}</h1><p class="muted">${config.name}, ${clockTime(t.created_at)}</p>
    <p class="token">${t.token}</p>${headline(t)}
    ${t.journey.length > 1 && html`<ol class="stops" style="margin-top:20px">${t.journey.map((s) => html`<li><span>${s.queue}</span><span class="muted">${s.called_at ? `${s.counter}, ${clockTime(s.called_at)}` : "waiting"}</span></li>`)}</ol>`}
    ${footer(t)}</article>`;
}
function campusTicket(t) {
  return html`<article class="due-card"><div class="due-head"><h1>${t.queue.name}</h1><p>${t.queue.location}</p></div>
    <p class="stamp"><span class="token">${t.token}</span><span>${config.name}, ${clockTime(t.created_at)}</span></p>
    ${headline(t)}
    <table class="due-lines"><thead><tr><th>Office</th><th>Arrived</th><th>Go to</th></tr></thead><tbody>
      ${t.journey.map((s) => html`<tr><td>${s.queue}</td><td>${clockTime(s.arrived_at)}</td><td>${s.called_at ? s.counter : ""}</td></tr>`)}<tr><td colspan="3"></td></tr></tbody></table>
    ${footer(t)}</article>`;
}
function hospitalTicket(t) {
  const over = !["waiting", "serving"].includes(t.status);
  return html`<article class="route-card" data-line="${line(t.queue.id)}">
    <div class="route-head"><div><h1 style="font-size:1.35rem">${t.queue.name}</h1><p>${t.queue.location}</p></div><p class="token">${t.token}</p></div>
    <div class="route-body">${headline(t)}
      <h2 style="margin:26px 0 14px">Your visit</h2>
      <ol class="route">${t.journey.map((s, i) => {
        const here = i === t.journey.length - 1 && !over;
        return html`<li class="${here ? "" : "done"}"><p class="stop">${s.queue}</p><p class="muted">${s.location}</p>
          <p>${s.called_at && !(here && t.status === "waiting") ? `${s.counter}, called at ${clockTime(s.called_at)}` : `Arrived ${clockTime(s.arrived_at)}`}</p></li>`;
      })}</ol>${footer(t)}</div></article>`;
}

function draw(t) {
  render($("#page"), html`${isHospital ? hospitalTicket(t) : isCampus ? campusTicket(t) : bankTicket(t)}
    ${t.status === "waiting" && html`
      ${t.red_flag && html`<p class="note alert" role="alert" style="margin-bottom:18px"><strong>Tell the nearest member of staff now.</strong> Your ticket has been moved up and marked for them to check.</p>`}
      ${!t.red_flag && !t.can_ask_sooner && t.priority !== config.default_priority && html`<p class="note" style="margin-bottom:18px"><strong>You will be seen sooner.</strong> Staff may ask you about it at the counter.</p>`}
      <div class="sooner-list">${soonerButtons(config, t)}</div>
      ${t.queue.bring && html`<p class="note" style="margin-bottom:18px"><strong>Have ready:</strong> ${t.queue.bring}</p>`}
      <div class="actions"><button id="delay" ${!t.delays_left && "disabled"}>I need 10 more minutes</button><button id="leave" class="quiet danger">Leave the line</button></div>`}
    ${!["waiting", "serving"].includes(t.status) && html`<a class="btn primary" href="/${site}">Take a new ticket</a>`}`);
}

$("#page").onclick = (e) => {
  const b = e.target.closest("button");
  if (b?.id === "delay") act(b, async () => { await post(`/track/${key}/delay`); toast("Done. People behind you may go first."); refresh(); });
  if (b?.dataset.sooner) act(b, async () => { await askSooner(key, b.dataset.sooner); refresh(); });
  if (b?.id === "leave") confirmBox("Leave the line?", "You will lose your place and need a new ticket to come back.", "Leave the line")
    .then((yes) => yes && act(b, async () => { await post(`/track/${key}/cancel`); refresh(); }));
};
