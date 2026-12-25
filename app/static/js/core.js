// Shared by every screen: API calls, safe HTML, live updates and small helpers.
export const site = document.documentElement.dataset.site;
export const isHospital = site === "hospital";
export const isCampus = site === "campus";
export const app = document.getElementById("app");
export const $ = (selector, root = document) => root.querySelector(selector);

// ---- safe HTML: html`...${value}...` escapes every value unless it is html itself ----
class Safe { constructor(s) { this.s = s; } toString() { return this.s; } }
export const raw = (s) => new Safe(s);
const escapes = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const put = (v) => Array.isArray(v) ? v.map(put).join("")
  : v instanceof Safe ? v.s
  : v == null || v === false ? "" : String(v).replace(/[&<>"']/g, (c) => escapes[c]);
export const html = (parts, ...values) => raw(parts.reduce((out, p, i) => out + put(values[i - 1]) + p));

// Replace contents only when they changed, and keep keyboard focus where it was.
// A redraw between pressing and releasing a button would swallow the click, so it waits for the release.
const drawn = new WeakMap();
const held = new Map();
let pressing = false;
addEventListener("pointerdown", () => { pressing = true; }, true);
for (const type of ["pointerup", "pointercancel"]) addEventListener(type, () => setTimeout(() => {
  pressing = false;
  const waiting = [...held];
  held.clear();
  for (const [el, content] of waiting) render(el, content);
  if (waiting.length) dispatchEvent(new Event("redrawn"));
}), true);

export function render(el, content) {
  if (pressing && drawn.has(el)) { held.set(el, content); return; }
  held.delete(el);
  const next = put(content);
  if (drawn.get(el) === next) return;
  const focused = el.contains(document.activeElement) ? document.activeElement.id : "";
  el.innerHTML = next;
  drawn.set(el, next);
  if (focused) document.getElementById(focused)?.focus();
  tick();
}

// ---- API ----
export class ApiError extends Error {
  constructor(code, message, status) { super(message); this.code = code; this.status = status; }
}
export async function api(path, { method = "GET", body, headers = {} } = {}) {
  let res;
  try {
    res = await fetch(`/api/${site}${path}`, {
      method, headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...headers },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError("offline", "Can't reach the server. Check the connection and try again.", 0);
  }
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(data.error, sentence(data.message || "Something went wrong."), res.status);
  return data;
}
export const post = (path, body, headers) => api(path, { method: "POST", body, headers });
export const randomKey = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");

// ---- words and numbers ----
export const sentence = (s) => { s = s[0].toUpperCase() + s.slice(1); return /[.!?]$/.test(s) ? s : s + "."; };
export const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
export function minutes(seconds) {
  const m = Math.round(seconds / 60);
  if (m < 1) return "under a minute";
  if (m < 60) return `${m} min`;
  return m % 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m / 60} h`;
}
export function waitRange(e, none = "No counter open") {
  if (e.eta_seconds == null) return none;
  if (e.eta_seconds < 45) return "No wait";
  const low = Math.max(1, Math.round(e.eta_low_seconds / 60)), high = Math.round(e.eta_high_seconds / 60);
  if (high >= 90) return `${minutes(e.eta_low_seconds)} to ${minutes(e.eta_high_seconds)}`;
  return low >= high ? `About ${high} min` : `${low} to ${high} min`;
}
export const clockTime = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
export const line = (queueId) => (queueId - 1) % 6;
export const badge = (q) => isHospital ? html`<span class="badge" aria-hidden="true">${q.prefix[0]}</span>` : "";

// ---- timers: <span data-since="epoch"> counts up without redrawing the page ----
let skew = 0;
export const syncClock = (serverTime) => { skew = serverTime - Date.now() / 1000; };
export const now = () => Date.now() / 1000 + skew;
function tick() {
  for (const el of document.querySelectorAll("[data-since]")) {
    const s = Math.max(0, Math.floor(now() - el.dataset.since));
    el.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }
  for (const el of document.querySelectorAll("[data-fill-since]")) {
    const share = (now() - el.dataset.fillSince) / el.dataset.expected;
    el.style.width = `${Math.min(100, share * 100)}%`;
    el.classList.toggle("over", share > 1);
  }
}
setInterval(tick, 1000);

// ---- live updates: refetch when the server says something changed, and now and then for estimates ----
export function live(refresh) {
  let running = false, again = false, failed = 0;
  const run = async () => {
    if (running) { again = true; return; }
    running = true;
    try { await refresh(); failed = 0; } catch (e) { if (e.status) console.error(e); failed += 1; }
    offline(failed > 1);
    running = false;
    if (again) { again = false; run(); }
  };
  let timer;
  const soon = () => { clearTimeout(timer); timer = setTimeout(run, 60); };
  new EventSource(`/api/${site}/stream`).addEventListener("change", soon);
  setInterval(run, 15000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) soon(); });
  run();
  return run;
}
function offline(on) {
  let bar = $(".offline");
  if (on && !bar) {
    bar = document.createElement("div");
    bar.className = "offline"; bar.setAttribute("role", "status");
    bar.textContent = "Connection lost. Trying again; what you see may be out of date.";
    document.body.prepend(bar);
  } else if (!on) bar?.remove();
}

// ---- feedback ----
let toastTimer;
export function toast(message, bad = false) {
  const el = $("#toast");
  el.textContent = message; el.className = bad ? "on bad" : "on";
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { el.className = ""; }, bad ? 6000 : 3000);
}
// Run an action from a button: no double clicks, and errors are always shown.
export async function act(button, work) {
  if (button?.disabled) return;
  if (button) button.disabled = true;
  try { return await work(); } catch (e) { toast(e.message, true); } finally { if (button) button.disabled = false; }
}

export function openDialog(content, { onClose } = {}) {
  const d = document.createElement("dialog");
  d.innerHTML = `<div class="inner">${content}</div>`;
  document.body.append(d);
  d.addEventListener("close", () => { d.remove(); onClose?.(); });
  d.addEventListener("click", (e) => { if (e.target === d || e.target.closest("[data-close]")) d.close(); });
  d.showModal();
  return d;
}
export function confirmBox(title, text, action) {
  return new Promise((resolve) => {
    let yes = false;
    const d = openDialog(html`<h2>${title}</h2><p style="margin:12px 0 22px">${text}</p>
      <div class="actions"><button class="primary" data-yes>${action}</button><button data-close>Go back</button></div>`,
      { onClose: () => resolve(yes) });
    $("[data-yes]", d).onclick = () => { yes = true; d.close(); };
  });
}

// ---- shared pieces ----
export async function loadConfig() {
  const c = await api("/config");
  syncClock(c.server_time);
  return c;
}
export function topBar(config, current) {
  const link = (view, label) => html`<a href="/${site}${view}" ${current === view ? raw('aria-current="page"') : ""}>${label}</a>`;
  return html`<header class="wrap"><div class="top">
    <a class="org" href="/${site}"><img src="/static/icon-${site}.svg" alt="">${config.name}</a>
    <nav aria-label="Screens">${link("", "Take a ticket")}${link("/display", "Waiting room")}${link("/desk", "Staff desk")}${link("/manage", "Manager")}</nav>
  </div></header>`;
}
export function priorityTag(config, code) {
  const i = config.priorities.findIndex((p) => p.code === code);
  const p = config.priorities[i];
  if (!p) return html`<span class="tag">${code}</span>`;
  return html`<span class="tag ${p.code}">${isHospital ? `${i + 1} ` : ""}${p.label}</span>`;
}

// The optional second tap, after the ticket is already in hand.
export function soonerButtons(config, t) {
  if (t.status !== "waiting") return "";
  const danger = config.red_flags && !t.red_flag && html`<button class="sooner urgent" data-sooner="danger"><strong>I feel seriously unwell</strong><span>Chest pain, trouble breathing, heavy bleeding or sudden weakness</span></button>`;
  const asks = t.can_ask_sooner && config.priorities.filter((p) => p.self_service && p.code !== config.default_priority)
    .map((p) => html`<button class="sooner" data-sooner="${p.code}"><strong>${SOONER[p.code] ?? p.label}</strong><span>${p.help}</span></button>`);
  return html`${danger}${asks}`;
}
const SOONER = { assisted: "I need to be seen sooner", access: "I need to be seen sooner", deadline: "My deadline is today" };
export const askSooner = (key, code) => post(`/track/${key}/sooner`, code === "danger" ? { red_flag: true } : { priority: code });

// Engraved rosette for the bank edition: one curve, turned and repeated. Each letter gets its own pattern.
export function rosette(seed, points = 200) {
  const n = 5 + (seed.charCodeAt(0) * 7) % 8, depth = 13 + (seed.charCodeAt(0) * 3) % 9;
  let paths = "";
  for (let k = 0; k < 9; k++) {
    let d = "";
    for (let i = 0; i <= points; i++) {
      const a = (i / points) * Math.PI * 2;
      const r = 36 + depth * Math.sin(n * a + (k * Math.PI * 2) / 9) * Math.cos((n - 3) * a * 0.5 * 2);
      d += `${i ? "L" : "M"}${(60 + r * Math.cos(a)).toFixed(1)} ${(60 + r * Math.sin(a)).toFixed(1)}`;
    }
    paths += `<path d="${d}Z"/>`;
  }
  return raw(`<svg class="rosette" viewBox="0 0 120 120" aria-hidden="true">${paths}<circle cx="60" cy="60" r="57"/><circle cx="60" cy="60" r="55.5"/></svg>`);
}

// Sign-in used by the desk and manager screens. Resolves with the signed-in person.
export async function signIn(config, page, needManager = false) {
  try {
    const me = await api("/me");
    if (!needManager || me.role === "manager") return me;
  } catch (e) { if (e.status !== 401) throw e; }
  return new Promise((resolve) => {
    render(app, html`${topBar(config, page)}<main class="wrap"><form class="panel login stack">
      <h1 style="font-size:2rem">${needManager ? "Manager sign in" : "Staff sign in"}</h1>
      <label class="field">Username<input name="username" autocomplete="username" autocapitalize="none" required></label>
      <label class="field">Passcode<input name="passcode" type="password" autocomplete="current-password" required></label>
      <p class="form-error" role="alert"></p>
      <button class="primary">Sign in</button>
      ${config.demo && html`<div class="note"><p>This is a demo. Sign in with one tap:</p>
        <div class="actions" style="margin-top:10px">${needManager ? "" : html`<button type="button" class="slim" data-demo="agent">As an agent</button>`}
        <button type="button" class="slim" data-demo="manager">As the manager</button></div></div>`}
    </form></main>`);
    const form = $("form");
    const submit = async (username, passcode) => {
      $(".form-error").textContent = "";
      try {
        const me = await post("/login", { username, passcode });
        if (needManager && me.role !== "manager") throw new Error("This account can't open the manager screen.");
        resolve(me);
      } catch (e) { $(".form-error").textContent = e.message; }
    };
    form.onsubmit = (e) => { e.preventDefault(); submit(form.username.value, form.passcode.value); };
    form.onclick = (e) => { const who = e.target.dataset?.demo; if (who) submit(who, "demo-1234"); };
  });
}
export async function signOut() { await post("/logout"); location.reload(); }
