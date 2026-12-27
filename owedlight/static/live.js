// The real test. It watches the charger of the device this page is open on, or its internet where a browser hides the charger.
// It does not look at either one, or send anything, until the visitor presses the button that says yes.
import { Lamp } from "./stage.js";

const SETTLE = 1200;            // ignore a charger or a connection that flickers
const BEAT = 20 * 60_000;       // say "still here", so the server keeps this record
const LOOK = 5000, LOOK_FOR = 15 * 60_000;  // ask the server if the internet is there, but not for hours on a forgotten tab
const root = document.documentElement, $ = (id) => document.getElementById(id);
const box = document.querySelector(".live"), words = JSON.parse(box.dataset.words), lamp = new Lamp(box);
let way = navigator.getBattery ? "charger" : "net", view = "asking", how = "sensed", power = 1, said = "", offSeq = 0;
let battery = null, me = null, got = null, mark = 0, begun = false, stopped = false;
let log = [], sent = 0, told = [], toldSent = 0;   // everything since the start, so a server that restarted can be told again
let running = null, timer = null, settle = null, wait = 2000, refused = 0, looking = null, lookUntil = 0, misses = 0, missedAt = 0, turn = 0;

const clock = (ms) => new Date(ms).toLocaleTimeString(root.lang, { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
const long = (time) => { const s = Math.round(time), h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60; return (h ? `${h} h ` : "") + (h || m ? `${m} min ` : "") + `${s % 60} s`; };
const unsent = () => sent < log.length || toldSent < told.length;

function show(name = view) {
  view = name;
  const flags = new Set([way, view, how, said || "ask", said ? "told" : "", ["off", "back"].includes(view) ? "happened" : "", unsent() ? "kept" : "saved"]);
  for (const el of box.querySelectorAll("[data-when]")) el.hidden = el.dataset.when !== view;
  for (const el of box.querySelectorAll("[data-if]")) el.hidden = !el.dataset.if.split(" ").every((flag) => flags.has(flag));
}

// A button that was just pressed has often gone. Put the reader back on the heading.
function land() {
  const title = [...box.querySelectorAll("h1")].find((h) => h.offsetParent);
  if (title) { title.tabIndex = -1; title.focus({ preventScroll: true }); }
}

function note(text = "") { $("lost").textContent = text; $("lost").hidden = !text; }

// What the server is told

function add(kind, at) {
  const seq = (log.length ? log[log.length - 1].seq : 0) + 1;
  log.push({ seq, kind, power, at, how: how === "pressed" ? how : way }); mark = at;
  return seq;
}

async function sign(text) {
  const bytes = Uint8Array.from(me.secret.match(/../g), (h) => parseInt(h, 16));
  const key = await crypto.subtle.importKey("raw", bytes, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return Array.from(new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(text))), (b) => b.toString(16).padStart(2, "0")).join("");
}

async function post(path, value) {
  const body = JSON.stringify({ device: me.id, ...value });
  return fetch(path, { method: "POST", body, headers: { "Content-Type": "application/json", "X-Device": me.id, "X-Sign": await sign(body) } });
}

const flush = () => { running = running || send().finally(() => { running = null; }); return running; };

async function send() {
  clearTimeout(timer);
  try {
    while (!stopped && unsent()) {
      if (!me) {
        const r = await fetch("/live/start", { method: "POST", body: JSON.stringify({ tz: Intl.DateTimeFormat().resolvedOptions().timeZone }) });
        if (!r.ok) throw new Error(String(r.status));
        me = await r.json();
      }
      const batch = log.slice(sent, sent + 200).map(({ how: _, ...event }) => event);
      const r = batch.length ? await post("/live/event", { sent: Date.now(), events: batch }) : await post("/live/answer", told[toldSent]);
      if ((r.status === 403 || r.status === 400) && refused < 2) { refused += 1; r.status === 403 ? forgotten() : unreadable(); continue; }
      if (!r.ok) throw new Error(String(r.status));
      refused = 0;
      if (batch.length) sent += batch.length; else toldSent += 1;
      draw(await r.json());
    }
    if (stopped) return;
    note(); wait = 2000;
  } catch {
    if (stopped) return;
    note(way === "net" && !power ? "" : words.lost); refused = 0;
    timer = setTimeout(flush, wait); wait = Math.min(wait * 2, 8000);
  }
  show();
}

// The server restarted and no longer knows this device. Tell it everything again.
function forgotten() { me = null; sent = toldSent = 0; }

// A report can only be wrong in itself if the clock of this device was changed. Start a clean record instead of guessing.
function unreadable() {
  me = null; log = []; told = []; sent = toldSent = 0;
  offSeq = add("start", Date.now());
  if (!power && said) told.push({ seq: offSeq, answer: said });
}

// What the server says back

// The server's totals, and the seconds since the last thing it was told.
function tick() {
  if (!got || unsent()) return;
  const more = Math.max(0, Date.now() - mark) / 1000;
  $("light").textContent = long(got.light + (power ? more : 0));
  $("dark").textContent = long(got.dark + (!power && said === "cut" ? more : 0));
}

function draw(news) {
  got = news; tick();
  const [on, off] = got.events;
  if (on?.kind === "on" && off?.kind === "off") $("was").textContent = words.was.replace("#", long(on.at - off.at));
  $("log").replaceChildren(...got.events.map((e) => {
    const row = document.createElement("tr"), mine = log.find((x) => x.seq === e.seq);
    const what = e.kind === "start" ? words.start : words[(mine?.how || way) + (e.kind === "on" ? 1 : 0)];
    for (const text of [clock(e.at * 1000), what, e.kind === "off" ? words[e.said || "ask"] : ""]) row.append(Object.assign(document.createElement("td"), { textContent: text }));
    return row;
  }));
}

// What happens on this device

function changed(next, at, by = "sensed") {
  if (next === power || !begun || stopped) return;
  power = next; how = by;
  const seq = add(power ? "on" : "off", at);
  if (power) {
    lamp.light(true); root.removeAttribute("data-out"); show("back");
  } else {
    offSeq = seq; said = "";
    $("clock").textContent = clock(at); $("paper").hidden = true;
    lamp.light(false, () => root.toggleAttribute("data-out", !power)); show("off");
  }
  lookUntil = Date.now() + LOOK_FOR;
  if (box.getBoundingClientRect().top < -80) box.scrollIntoView({ block: "start" });
  flush();
}

function tell(answer) { said = answer; told.push({ seq: offSeq, answer }); show(); land(); flush(); }

function plug() { const at = Date.now(); clearTimeout(settle); settle = setTimeout(() => changed(battery.charging ? 1 : 0, at), SETTLE); }

async function reachable() {
  if (!navigator.onLine) return false;
  const stop = new AbortController(), late = setTimeout(() => stop.abort(), 8000);
  try { await fetch("/live/ping", { cache: "no-store", signal: stop.signal }); return true; }  // any answer at all means the internet is there
  catch { return false; } finally { clearTimeout(late); }
}

// Two misses in a row are a lost connection. One answer means it is back.
async function look() {
  clearTimeout(looking);
  if (stopped) return;
  const mine = turn += 1;
  let next = LOOK;
  if (how !== "pressed" || power) {
    const at = Date.now(), there = await reachable();
    if (mine !== turn || stopped) return;  // a newer look has started
    if (there) { misses = 0; changed(1, Date.now()); }
    else {
      if (!misses) missedAt = at;
      misses += 1; next = 1500;
      if (misses > 1) changed(0, missedAt);
    }
  }
  if (!document.hidden && (Date.now() < lookUntil || !power)) looking = setTimeout(look, next);
}

function watchNet() {
  way = "net"; how = "sensed"; misses = 0;
  battery?.removeEventListener("chargingchange", plug); battery?.removeEventListener("chargingchange", begin); clearTimeout(settle);
  begin();
}

function begin() {
  const first = !begun;
  if (first) { power = 1; add("start", Date.now()); }
  listen(first);
  lamp.light(true); show("watching"); flush();
}

function listen(first) {
  begun = true; lookUntil = Date.now() + LOOK_FOR;
  $("stopping").hidden = $("mine").hidden = false;
  if (first) {
    setInterval(tick, 1000);
    addEventListener("online", flush);
    setInterval(() => { add("beat", Date.now()); flush(); }, BEAT);
  }
  if (way === "charger") return battery.addEventListener("chargingchange", plug);
  addEventListener("offline", look); addEventListener("online", look);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { lookUntil = Date.now() + LOOK_FOR; look(); } });
  look();
}

// Changing the language or the colours loads the page again. The test carries on where it was.
const KEEP = "owedlight.live";
let leaving = 0;
document.addEventListener("click", (e) => {
  if (!begun || stopped || !e.target.closest?.('a[href^="/set?"]')) return;
  const form = $("paper").hidden ? null : $("paper").querySelector("form");
  try {
    sessionStorage.setItem(KEEP, JSON.stringify({ me, got, way, how, view, power, said, offSeq, log, told, sent, toldSent, typed: form && String(new URLSearchParams(new FormData(form))) }));
    leaving = Date.now();
  } catch { /* the browser keeps nothing, so the test starts again */ }
});

async function carryOn(old) {
  ({ me, way, how, view, power, said, offSeq, log, told, sent, toldSent } = old);
  mark = log[log.length - 1].at;
  $("clock").textContent = clock(log.find((e) => e.seq === offSeq)?.at || mark);
  lamp.light(!!power); root.toggleAttribute("data-out", !power); show();
  $("stopping").hidden = $("mine").hidden = false;
  if (old.got) draw(old.got);
  if (way === "charger") battery = await navigator.getBattery();
  sent = Math.max(0, Math.min(sent, log.length - 1));  // sending the last line twice changes nothing, and brings the record back
  listen(true);
  if (way === "charger" && battery.charging !== !!power) plug();
  await flush();
  if (old.typed !== null && power && said === "cut") letter(false, new URLSearchParams(old.typed));
}

let old = null;
try { old = JSON.parse(sessionStorage.getItem(KEEP)); sessionStorage.removeItem(KEEP); } catch { /* nothing kept */ }
if (!window.crypto?.subtle || !window.AbortController) view = "cannot";
show();
if (old?.log?.length && view === "asking") carryOn(old);
root.classList.remove("again");
for (const button of box.querySelectorAll(".agree")) button.addEventListener("click", async () => {
  button.disabled = true;  // one press is enough
  if (way === "net") { watchNet(); return land(); }
  try { battery = await navigator.getBattery(); } catch { way = "net"; show(); return land(); }  // this browser refuses, so ask about the internet
  if (battery.charging) begin();
  else {
    $("stopping").hidden = false;
    lamp.light(false); show("plugin");
    battery.addEventListener("chargingchange", begin, { once: true });
  }
  land();
});
for (const button of box.querySelectorAll(".instead")) button.addEventListener("click", () => { watchNet(); land(); });
for (const button of box.querySelectorAll(".went")) button.addEventListener("click", () => { changed(0, Date.now(), "pressed"); tell("cut"); });
$("returned").addEventListener("click", () => { changed(1, Date.now(), "pressed"); land(); });
for (const button of box.querySelectorAll("[data-say]")) button.addEventListener("click", () => tell(button.dataset.say));

// The letter. It opens on this page, because leaving the page deletes the record.

async function letter(done, typed) {
  const form = $("paper").querySelector("form");
  typed = typed || new URLSearchParams(form ? new FormData(form) : "");
  if (!done) typed.delete("done");
  try {
    let r;
    for (let i = 0; i < 2; i += 1) {
      await flush();
      if (unsent()) throw new Error("not sent yet");
      r = await fetch("/live/letter", { method: "POST", body: typed });
      if (r.status !== 403) break;
      forgotten();
    }
    if (r.status === 409) return note((await r.json()).error);
    if (!r.ok) throw new Error(String(r.status));
    const page = new DOMParser().parseFromString(await r.text(), "text/html").getElementById("paper");
    $("paper").replaceWith(page); note();
    page.querySelector("form").addEventListener("submit", (e) => { e.preventDefault(); e.stopPropagation(); letter(true); });
    page.querySelector("#copy")?.addEventListener("click", copy);
    const to = page.querySelector("[aria-invalid]") || page.querySelector("#ready h2") || page.querySelector("h2");
    to.focus({ preventScroll: true }); (to.closest("label") || to).scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  } catch { note(words.lost); box.scrollIntoView({ block: "start" }); }
}

async function copy() {
  const letter = $("paper").querySelector(".letter .text"), button = $("copy");
  try { await navigator.clipboard.writeText(letter.textContent); button.textContent = words.copied; }
  catch { getSelection().selectAllChildren(letter); }  // the browser said no, so select it for the reader to copy
}
$("write").addEventListener("click", () => letter(false));

$("stop").addEventListener("click", async () => {
  stopped = true; clearTimeout(timer); clearTimeout(settle); clearTimeout(looking);
  try {
    if (!(await fetch("/live/stop", { method: "POST" })).ok) throw new Error();
    location.reload();
  } catch { stopped = false; note(words.still); flush(); if (way === "net") look(); }
});
// Leaving the page deletes the record too. If this message is lost, the server drops it after an hour.
addEventListener("pagehide", () => { if (begun && Date.now() - leaving > 5000) navigator.sendBeacon("/live/stop"); }); // even if the first answer is still on its way
addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });
for (const button of box.querySelectorAll(".agree")) button.disabled = false;  // until here a press would have done nothing
