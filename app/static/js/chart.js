// Two-line chart, arrivals against finished visits, with a crosshair tooltip and a table behind it.
import { $, clockTime, html, raw, render } from "./core.js";

let tableOpen = false; // the page redraws often; keep the table as the reader left it
const W = 640, H = 250, L = 30, R = 12, T = 12, B = 26;

export function flowChart(el, flow) {
  if (!el) return;
  if (!flow.some((d) => d.arrived || d.served)) return render(el, html`<p class="empty">Figures appear here once tickets are taken.</p>`);
  const top = Math.max(...flow.map((d) => Math.max(d.arrived, d.served)));
  const step = [1, 2, 5, 10, 20, 50, 100, 200, 500].find((s) => top / s <= 4) ?? 1000;
  const max = Math.ceil(top / step) * step;
  const x = (i) => L + (i * (W - L - R)) / Math.max(1, flow.length - 1);
  const y = (v) => T + (1 - v / max) * (H - T - B);
  const path = (key) => flow.map((d, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(d[key]).toFixed(1)}`).join("");
  const ticks = Array.from({ length: max / step + 1 }, (_, i) => i * step);
  const every = Math.ceil(flow.length / 6);
  render(el, html`${raw(`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Arrivals and finished visits per half hour. The table below has the numbers.">
    ${ticks.map((t) => `<line class="grid" x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}"/><text x="${L - 8}" y="${y(t) + 4}" text-anchor="end">${t}</text>`).join("")}
    ${flow.map((d, i) => i % every ? "" : `<text x="${x(i)}" y="${H - 6}" text-anchor="${i ? "middle" : "start"}">${clockTime(d.at)}</text>`).join("")}
    <path class="s1" d="${path("arrived")}"/><path class="s2" d="${path("served")}"/>
    <g class="cursor" visibility="hidden"><line class="grid" y1="${T}" y2="${H - B}" style="stroke:var(--muted)"/><circle class="s1" r="5"/><circle class="s2" r="5"/></g></svg>`)}
    <div class="tip" hidden></div>
    <details ${tableOpen && "open"}><summary>Show as a table</summary><table><thead><tr><th>Half hour from</th><th class="num">Arrived</th><th class="num">Finished</th></tr></thead>
      <tbody>${flow.map((d) => html`<tr><td>${clockTime(d.at)}</td><td class="num">${d.arrived}</td><td class="num">${d.served}</td></tr>`)}</tbody></table></details>`);
  $("details", el).ontoggle = (e) => { tableOpen = e.target.open; };
  const svg = $("svg", el), cursor = $(".cursor", el), tip = $(".tip", el);
  svg.onpointermove = (e) => {
    const box = svg.getBoundingClientRect(), scale = box.width / W;
    const i = Math.max(0, Math.min(flow.length - 1, Math.round(((e.clientX - box.left) / scale - L) / ((W - L - R) / Math.max(1, flow.length - 1)))));
    const d = flow[i];
    cursor.setAttribute("visibility", "visible");
    const [l, a, s] = cursor.children;
    l.setAttribute("x1", x(i)); l.setAttribute("x2", x(i));
    a.setAttribute("cx", x(i)); a.setAttribute("cy", y(d.arrived)); s.setAttribute("cx", x(i)); s.setAttribute("cy", y(d.served));
    tip.hidden = false;
    tip.textContent = `${clockTime(d.at)}: ${d.arrived} arrived, ${d.served} finished`;
    tip.style.left = `${Math.max(0, Math.min(box.width - tip.offsetWidth, x(i) * scale - tip.offsetWidth / 2))}px`;
  };
  svg.onpointerleave = () => { cursor.setAttribute("visibility", "hidden"); tip.hidden = true; };
}
