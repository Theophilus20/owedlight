// The light, and the plug you can pull out of the wall.
import { ask } from "./app.js";

const root = document.documentElement;
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
const near = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const svg = (name, set = {}) => { const el = document.createElementNS("http://www.w3.org/2000/svg", name); for (const k in set) el.setAttribute(k, set[k]); return el; };

// Old bulbs do not switch cleanly. One flicker, for people whom flashing harms.
export class Lamp {
  constructor(stage) { this.box = stage.querySelector(".bulb"); this.hem = this.box.querySelector(".hem"); this.timers = []; }

  light(on, then) {
    this.timers.forEach(clearTimeout);
    const was = this.box.dataset.lit === "1", set = (v) => { this.box.dataset.lit = v ? "1" : "0"; };
    const plan = calm || was === on ? [[0, on]] : [[0, on], [110, !on], [330, on]];
    this.timers = plan.map(([at, v], i) => setTimeout(() => { set(v); if (i === plan.length - 1) then?.(); }, at));
  }
}

// The plug ---------------------------------------------------------------------------

const POINTS = 18, GRAVITY = 2600;

class Cord {
  constructor(stage, lamp, pulled) {
    this.stage = stage; this.lamp = lamp; this.pulled = pulled;
    this.socket = stage.querySelector(".socket");
    this.layer = svg("svg", { class: "rope", "aria-hidden": "true" });
    this.line = this.layer.appendChild(svg("path", { class: "cord" }));
    this.plug = this.layer.appendChild(stage.querySelector(".socket .plug").cloneNode(true));
    stage.append(this.layer);
    this.socket.classList.add("live");
    this.mode = "in"; this.measure(); this.lay();
    this.moved = () => { this.measure(); if (this.mode === "in") this.lay(); this.start(); };
    new ResizeObserver(this.moved).observe(stage);
    document.fonts?.ready.then(this.moved);
    this.plug.addEventListener("touchstart", (e) => e.preventDefault(), { passive: false }); // or the finger scrolls the page
    this.plug.addEventListener("pointerdown", (e) => this.grab(e));
    this.plug.addEventListener("pointermove", (e) => { if (this.mode === "drag") this.hold(e); });
    for (const end of ["pointerup", "pointercancel"]) this.plug.addEventListener(end, () => this.drop());
  }

  measure() {
    const s = this.stage.getBoundingClientRect(), k = this.socket.getBoundingClientRect(), c = this.lamp.hem.getBoundingClientRect();
    this.size = k.width / 250;
    this.home = [k.left - s.left + 181 * this.size, k.top - s.top + 72 * this.size];
    this.hem = [c.left - s.left + c.width / 2, c.top - s.top];
    this.floor = s.height - 7;
    this.reach = near(this.home, this.hem) * 1.06 + 70 * this.size;
  }

  // Where the cord meets the plug, for a plug centred on `p` and turned by `a`.
  tail(p, a = this.turn) { const d = 38 * this.size; return [p[0] - Math.sin(a) * d, p[1] + Math.cos(a) * d]; }

  lay() {
    this.at = [...this.home]; this.turn = 0;
    const end = this.tail(this.at);
    this.rope = Array.from({ length: POINTS }, (_, i) => {
      const f = i / (POINTS - 1), x = this.hem[0] + (end[0] - this.hem[0]) * f, y = this.hem[1] + (end[1] - this.hem[1]) * f + Math.sin(f * Math.PI) * 60;
      return { x, y, px: x, py: y };
    });
    for (let i = 0; i < 90; i++) this.step();
    this.paint();
  }

  grab(e) { if (this.mode === "back") return; e.preventDefault(); this.plug.setPointerCapture(e.pointerId); this.mode = "drag"; this.plug.classList.add("held"); this.hold(e); }

  hold(e) {
    const s = this.stage.getBoundingClientRect(); let p = [e.clientX - s.left, e.clientY - s.top];
    const far = near(p, this.hem); if (far > this.reach) p = [this.hem[0] + (p[0] - this.hem[0]) * this.reach / far, this.hem[1] + (p[1] - this.hem[1]) * this.reach / far];
    this.at = p;
    if (this.stage.dataset.stage === "ready" && !this.sent && near(p, this.home) > 44 * this.size) { this.sent = true; this.pulled(); }
    this.start();
  }

  drop() { if (this.mode !== "drag") return; this.plug.classList.remove("held"); if (this.sent || this.stage.dataset.stage !== "ready") this.fall(); else this.back(); }

  fall(kick = 0) {
    this.mode = "loose";
    const end = this.rope[POINTS - 1]; [end.x, end.y] = this.tail(this.at); end.px = end.x - kick; end.py = end.y + kick * .7;
    this.start();
  }

  back(then) { this.mode = "back"; this.from = [...this.at]; this.lean = this.turn; this.since = performance.now(); this.then = then; this.sent = false; this.start(); }

  step() {
    const r = this.rope, link = this.reach / (POINTS - 1), last = POINTS - 1, dt = 1 / 90, fixed = this.mode !== "loose";
    for (let i = 1; i < POINTS; i++) {
      if (i === last && fixed) break;
      const p = r[i], vx = (p.x - p.px) * .985, vy = (p.y - p.py) * .985;
      p.px = p.x; p.py = p.y; p.x += vx; p.y += vy + GRAVITY * dt * dt;
    }
    for (let k = 0; k < 14; k++) {
      [r[0].x, r[0].y] = this.hem;
      if (fixed) [r[last].x, r[last].y] = this.tail(this.at);
      for (let i = 0; i < last; i++) {
        const a = r[i], b = r[i + 1], dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1, off = (d - link) / d;
        const wa = i === 0 ? 0 : 1, wb = i + 1 === last ? (fixed ? 0 : .12) : 1, sum = wa + wb || 1;
        a.x += dx * off * wa / sum; a.y += dy * off * wa / sum; b.x -= dx * off * wb / sum; b.y -= dy * off * wb / sum;
      }
      for (const p of r) { const low = this.floor - (p === r[last] ? 34 * this.size : 0); if (p.y > low) { p.y = low; p.px += (p.x - p.px) * .25; } }
    }
    if (!fixed) {
      const a = r[last - 2], b = r[last]; let want = Math.atan2(b.x - a.x, -(b.y - a.y));
      while (want - this.turn > Math.PI) want -= 2 * Math.PI; while (want - this.turn < -Math.PI) want += 2 * Math.PI;
      this.turn += (want - this.turn) * .12;
      const d = 38 * this.size; this.at = [b.x + Math.sin(this.turn) * d, b.y - Math.cos(this.turn) * d];
    } else if (this.mode === "drag") this.turn += (Math.max(-.5, Math.min(.5, (this.at[0] - this.home[0]) / 500)) - this.turn) * .1;
  }

  paint() {
    const r = this.rope; let d = `M${r[0].x.toFixed(1)} ${r[0].y.toFixed(1)}`;
    for (let i = 1; i < POINTS - 1; i++) d += `Q${r[i].x.toFixed(1)} ${r[i].y.toFixed(1)} ${((r[i].x + r[i + 1].x) / 2).toFixed(1)} ${((r[i].y + r[i + 1].y) / 2).toFixed(1)}`;
    this.line.setAttribute("d", d + `L${r[POINTS - 1].x.toFixed(1)} ${r[POINTS - 1].y.toFixed(1)}`);
    this.line.style.strokeWidth = `${9 * this.size}px`;
    this.plug.setAttribute("transform", `translate(${this.at[0].toFixed(1)} ${this.at[1].toFixed(1)}) rotate(${(this.turn * 57.3).toFixed(1)}) scale(${this.size.toFixed(3)})`);
    this.plug.classList.toggle("out", near(this.at, this.home) > 5);
  }

  start() { if (!this.going) { this.going = true; this.rest = 0; requestAnimationFrame((t) => { this.clock = t; this.frame(t); }); } else this.rest = 0; }

  frame(now) {
    if (this.mode === "back") {
      const f = Math.min(1, (now - this.since) / (calm ? 1 : 520)), e = 1 - (1 - f) ** 3;
      this.at = [this.from[0] + (this.home[0] - this.from[0]) * e, this.from[1] + (this.home[1] - this.from[1]) * e - Math.sin(e * Math.PI) * 50]; this.turn = this.lean * (1 - e);
      if (f === 1) { this.mode = "in"; this.at = [...this.home]; this.turn = 0; const then = this.then; this.then = null; then?.(); }
    }
    const before = this.rope.map((p) => [p.x, p.y]), steps = calm ? 60 : Math.min(4, Math.max(1, Math.round((now - this.clock) / 11.1)));
    this.clock = now;
    for (let i = 0; i < steps; i++) this.step();
    this.paint();
    const moved = Math.max(...this.rope.map((p, i) => near([p.x, p.y], before[i])));
    this.rest = moved < .25 && this.mode !== "drag" && this.mode !== "back" ? this.rest + 1 : 0;
    if (this.rest < 12) requestAnimationFrame((t) => this.frame(t)); else this.going = false;
  }
}

// The story on the first page ----------------------------------------------------------

function tell(stage) {
  const panel = stage.querySelector(".panel"), lamp = new Lamp(stage);
  const dark = (out) => { root.toggleAttribute("data-out", out); };

  // The answer to a form is a whole page. Its stage and its week are used.
  const show = (doc) => {
    const next = doc.querySelector(".stage"), state = next.dataset.stage, was = stage.dataset.stage;
    stage.dataset.stage = state;
    panel.replaceChildren(...document.importNode(next.querySelector(".panel"), true).childNodes);
    document.getElementById("week")?.replaceWith(document.importNode(doc.getElementById("week"), true));
    const head = panel.querySelector("h1"); head.tabIndex = -1; head.focus({ preventScroll: true });
    if (panel.getBoundingClientRect().top < 0) panel.scrollIntoView({ block: "start", behavior: calm ? "auto" : "smooth" });
    cord.moved();
    if (was === "off" && state === "done") cord.back(() => { lamp.light(true); dark(false); });
  };

  const send = async (form) => {
    try { show(await ask(form)); } catch { form.removeAttribute("data-live"); form.submit(); }
  };
  const pull = () => { lamp.light(false, () => dark(true)); };
  const cord = new Cord(stage, lamp, () => { pull(); send(panel.querySelector('form[action="/pull"]')); });
  if (stage.dataset.stage === "ask" || stage.dataset.stage === "off") { cord.at = [cord.home[0] + 30, cord.home[1] + 20]; cord.sent = true; cord.fall(); }

  stage.addEventListener("submit", (e) => {
    e.preventDefault();
    if (e.target.getAttribute("action") === "/pull") { cord.sent = true; cord.at = [cord.home[0] + 16, cord.home[1] - 6]; cord.fall(7); pull(); }
    send(e.target);
  });
}

const stage = document.querySelector(".stage[data-stage]");
if (stage) tell(stage);
