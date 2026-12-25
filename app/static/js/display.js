import { $, api, app, badge, html, line, live, loadConfig, render, syncClock, waitRange } from "./core.js";

const FRESH_MS = 6000;
const config = await loadConfig();
let sound = false;
let newestCall = null;
let freshUntil = 0;

render(app, html`<div class="board">
  <header class="board-top"><span class="org">${config.name}</span><button id="sound" class="slim">Turn on voice calls</button><span class="clock" id="clock"></span></header>
  <main class="board-main"><section class="calls" aria-live="polite" id="calls"></section><section id="next"></section></main></div>`);

const showTime = () => { $("#clock").textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); };
showTime(); setInterval(showTime, 1000);

// Browsers only allow sound after a tap, so voice calls start with this button.
$("#sound").onclick = (e) => {
  sound = !sound;
  e.target.textContent = sound ? "Turn off voice calls" : "Turn on voice calls";
  if (sound) say("Voice calls are on.");
};
function say(text) { const u = new SpeechSynthesisUtterance(text); u.rate = 0.9; speechSynthesis.speak(u); }
const spoken = (token) => { const [p, n] = token.split("-"); return `${p.split("").join(" ")}, ${Number(n)}`; };

const refresh = live(async () => {
  const b = await api("/board");
  syncClock(b.server_time);
  const top = b.serving[0];
  const newest = top?.call_id ?? 0;
  if (newestCall !== null && newest > newestCall) {
    freshUntil = Date.now() + FRESH_MS;
    setTimeout(() => refresh(), FRESH_MS + 100);
    if (sound) for (const c of b.serving.filter((c) => c.call_id > newestCall).reverse()) say(`Ticket ${spoken(c.token)}. Please go to ${c.counter}.`);
  }
  newestCall = Math.max(newest, newestCall ?? 0);
  render($("#calls"), html`<h2>Now calling</h2>${b.serving.length
    ? b.serving.slice(0, 9).map((c, i) => html`<div class="call ${i ? "" : "latest"} ${!i && Date.now() < freshUntil ? "fresh" : ""}" data-line="${line(c.queue_id)}">
        <span class="token">${c.token}</span><span class="to">${c.counter}<small>${c.queue}</small></span></div>`)
    : html`<p class="call">Nobody is being called right now.</p>`}`);
  render($("#next"), html`<h2>Coming up</h2>${b.queues.map((q) => html`<div class="next-row" data-line="${line(q.id)}">
      <b class="with-badge">${badge(q)}${q.name}</b><span>${waitRange(q, "Closed for now")}</span>
      <span class="toks">${q.next.map((t) => html`<span>${t}</span>`)}${q.waiting > q.next.length && html`<em>and ${q.waiting - q.next.length} more</em>`}${!q.waiting && html`<em>Nobody waiting</em>`}</span></div>`)}`);
});
