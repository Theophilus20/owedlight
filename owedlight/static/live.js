// Watches the charger of the computer or phone this page is open on, the way phone.js does in a real house.
// It does not look at the charger, or send anything, until the visitor presses the button that says yes.
import { Lamp } from "./stage.js";

const SETTLE = 1200;            // ignore a charger that flickers
const BEAT = 20 * 60_000;       // say "still here", so the server keeps this record
const root = document.documentElement, $ = (id) => document.getElementById(id);
const box = document.querySelector(".live"), words = JSON.parse(box.dataset.words), lamp = new Lamp(box);
let battery, me = null, seq = 0, power = 1, queue = [], answers = [], settle = null, busy = false, wait = 2000, fresh = 0, said = "", timer = null, got = null, mark = 0, stopped = false;

const clock = (ms) => new Date(ms).toLocaleTimeString(root.lang, { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
const long = (time) => { const s = Math.round(time), h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60; return (h ? `${h} h ` : "") + (h || m ? `${m} min ` : "") + `${s % 60} s`; };

function now(name) {
  for (const el of box.querySelectorAll("[data-when]")) el.hidden = el.dataset.when !== name;
}

function add(kind, at) { seq += 1; mark = at; queue.push({ seq, kind, power, at }); return seq; }

async function sign(text) {
  const bytes = Uint8Array.from(me.secret.match(/../g), (h) => parseInt(h, 16));
  const key = await crypto.subtle.importKey("raw", bytes, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return Array.from(new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(text))), (b) => b.toString(16).padStart(2, "0")).join("");
}

async function post(path, value) {
  const body = JSON.stringify({ device: me.id, ...value });
  return fetch(path, { method: "POST", body, headers: { "Content-Type": "application/json", "X-Device": me.id, "X-Sign": await sign(body) } });
}

async function flush() {
  if (busy || stopped) return;
  let soon = false;
  busy = true; clearTimeout(timer);
  try {
    if (!me) {
      const r = await fetch("/live/start", { method: "POST" });
      if (!r.ok) throw new Error(String(r.status));
      me = await r.json();
    }
    while (queue.length || answers.length) {
      const batch = queue.slice(0, 200), r = batch.length ? await post("/live/event", { sent: Date.now(), events: batch }) : await post("/live/answer", answers[0]);
      if (r.status === 403 || r.status === 400) { again(); soon = fresh === 1; }
      if (!r.ok) throw new Error(String(r.status));
      fresh = 0;
      if (batch.length) queue.splice(0, batch.length); else answers.shift();
      draw(await r.json());
    }
    $("lost").hidden = true; wait = 2000;
  } catch {
    if (stopped) return;
    $("lost").textContent = words.lost; $("lost").hidden = soon;
    timer = setTimeout(flush, soon ? 0 : wait);
    if (!soon) wait = Math.min(wait * 2, 8000);
  } finally { busy = false; }
}

// The server no longer knows this visitor. Start a clean record instead of guessing.
function again() {
  fresh += 1; me = null; seq = 0; queue = []; answers = [];
  box.dataset.seq = add("start", Date.now());
  if (!power && said) answers.push({ seq, answer: said });
}

// The server's totals, and the seconds since the last thing it was told.
function tick() {
  if (!got || queue.length) return;
  const more = Math.max(0, Date.now() - mark) / 1000;
  $("light").textContent = long(got.light + (power ? more : 0));
  $("dark").textContent = long(got.dark + (!power && said === "cut" ? more : 0));
}

function draw(news) {
  got = news; tick();
  const [on, off] = got.events;
  if (on?.kind === "on" && off?.kind === "off") $("was").textContent = words.was.replace("#", long(on.at - off.at));
  $("log").replaceChildren(...got.events.map((e) => {
    const row = document.createElement("tr");
    for (const text of [clock(e.at * 1000), words[e.kind] || "", e.kind === "off" ? words[e.said || "ask"] : ""]) row.append(Object.assign(document.createElement("td"), { textContent: text }));
    return row;
  }));
}

function changed(at) {
  const next = battery.charging ? 1 : 0;
  if (next === power) return;
  power = next;
  const n = add(power ? "on" : "off", at);
  if (power) {
    lamp.light(true); root.removeAttribute("data-out"); now("back");
  } else {
    box.dataset.seq = n; said = "";
    $("clock").textContent = clock(at); $("why").hidden = false; $("plugback").hidden = true;
    lamp.light(false, () => root.toggleAttribute("data-out", !power)); now("off");
  }
  if (box.getBoundingClientRect().top < -80) box.scrollIntoView({ block: "start" });
  flush();
}

function begin() {
  power = 1; now("watching"); lamp.light(true); add("start", Date.now()); flush();
  battery.addEventListener("chargingchange", () => { const at = Date.now(); clearTimeout(settle); settle = setTimeout(() => changed(at), SETTLE); });
  setInterval(tick, 1000);
  addEventListener("online", flush);
  setInterval(() => { add("beat", Date.now()); flush(); }, BEAT);
}

for (const button of box.querySelectorAll("[data-say]")) button.addEventListener("click", () => {
  said = button.dataset.say; answers.push({ seq: Number(box.dataset.seq), answer: said });
  $("why").hidden = true; $("plugback").hidden = false; $("plugback").tabIndex = -1; $("plugback").focus({ preventScroll: true });
  flush();
});

if (!navigator.getBattery || !window.crypto?.subtle) now("cannot");
$("agree").addEventListener("click", async () => {
  battery = await navigator.getBattery();
  $("stopping").hidden = $("mine").hidden = false;
  if (battery.charging) begin();
  else {
    lamp.light(false); now("plugin");
    battery.addEventListener("chargingchange", begin, { once: true });
  }
  const title = box.querySelector("[data-when]:not([hidden]) h1");
  title.tabIndex = -1; title.focus({ preventScroll: true });
});
$("stop").addEventListener("click", async () => {
  stopped = true; clearTimeout(timer); clearTimeout(settle);
  try {
    if (!(await fetch("/live/stop", { method: "POST" })).ok) throw new Error();
    me = null; location.reload();
  } catch { stopped = false; $("lost").textContent = words.still; $("lost").hidden = false; }
});
// Leaving the page deletes the record too. If this message is lost, the server drops it after an hour.
addEventListener("pagehide", () => { if (battery) navigator.sendBeacon("/live/stop"); }); // even if the first answer is still on its way
addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });
