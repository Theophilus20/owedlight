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
let typed = null;   // what was in the boxes of the letter before the page loaded again, until the letter is back
let due = "";   // "open": show the letter once the server has everything. "again": put the new time in it.
let late = false;   // the server could not be reached, so the page says the time is kept here
let tries = 0, running = null, timer = null, settle = null, wait = 2000, refused = 0, looking = null, lookUntil = 0, misses = 0, missedAt = 0, turn = 0;

const clock = (ms) => new Date(ms).toLocaleTimeString(root.lang, { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
const long = (time) => { const s = Math.round(time), h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60; return (h ? `${h} h ` : "") + (h || m ? `${m} min ` : "") + `${s % 60} s`; };
const unsent = () => sent < log.length || toldSent < told.length;

function show(name = view) {
  view = name;
  const flags = new Set([way, view, how, said || "ask", said ? "told" : "", ["off", "back"].includes(view) ? "happened" : "", late ? "kept" : "saved"]);
  box.toggleAttribute("data-sending", !late && unsent());  // for the third of a second until the server answers, "saved" is not true yet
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

// A request that hangs is given up after eight seconds, so it can be tried again.
function ask(path, options) {
  const stop = new AbortController(), late = setTimeout(() => stop.abort(), 8000);
  return fetch(path, { ...options, signal: stop.signal }).finally(() => clearTimeout(late));
}

async function post(path, value) {
  const body = JSON.stringify({ device: me.id, ...value });
  return ask(path, { method: "POST", body, headers: { "Content-Type": "application/json", "X-Device": me.id, "X-Sign": await sign(body) } });
}

const flush = () => {
  const slow = setTimeout(() => { late = unsent(); show(); }, 4000);  // a very slow connection
  running = running || send().finally(() => { running = null; });
  return running.finally(() => clearTimeout(slow));
};

async function send() {
  clearTimeout(timer);
  try {
    while (!stopped && unsent()) {
      if (!me) {
        const r = await ask("/live/start", { method: "POST", body: JSON.stringify({ tz: Intl.DateTimeFormat().resolvedOptions().timeZone }) });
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
    note(); wait = 2000; late = false;
    if (due && said === "cut") { const again = due === "again" && !$("paper").hidden; due = ""; again ? renew() : letter(false); }
  } catch {
    if (stopped) return;
    late = unsent(); note(way === "net" && !power ? "" : words.lost); refused = 0;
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
    if (said === "cut") due = due || "again";
  } else {
    offSeq = seq; said = due = ""; late = way === "net" && by === "sensed";
    $("clock").textContent = clock(at); $("paper").hidden = true;
    lamp.light(false, () => root.toggleAttribute("data-out", !power)); show("off");
  }
  lookUntil = Date.now() + LOOK_FOR;
  if ($("paper").hidden && box.getBoundingClientRect().top < -80) box.scrollIntoView({ block: "start" });  // someone reading the letter stays there
  flush();
}

function tell(answer) {
  said = answer; told.push({ seq: offSeq, answer });
  if (answer === "cut") due = "open"; else $("paper").hidden = true;
  show(); land(); flush();
}

function plug() { const at = Date.now(); clearTimeout(settle); settle = setTimeout(() => changed(battery.charging ? 1 : 0, at), SETTLE); }

async function reachable() {
  if (!navigator.onLine) return false;
  try { await ask("/live/ping", { cache: "no-store" }); return true; }  // any answer at all means the internet is there
  catch { return false; }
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
  if (!(begun || old) || stopped || e.ctrlKey || e.metaKey || e.shiftKey || !e.target.closest?.('a[href^="/set?"]')) return;
  const form = $("paper").hidden ? null : $("paper").querySelector("form");
  const kept = form ? String(new URLSearchParams(new FormData(form))) : typed ?? (due === "open" ? "" : null);
  try {
    sessionStorage.setItem(KEEP, JSON.stringify(!begun ? old : { me, got, way, how, view, power, said, offSeq, log, told, sent, toldSent, typed: kept }));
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
  typed = old.typed;
  if (typed !== null && said === "cut") due = "open";
  listen(true);
  if (way === "charger" && battery.charging !== !!power) plug();
  flush();
}

let old = null;
const moving = "moving" in root.dataset && root.classList.contains("again");  // the next page is already on its way, so leave everything for it
if (moving) setTimeout(() => location.reload(), 8000);  // it never came
else try { old = JSON.parse(sessionStorage.getItem(KEEP)); sessionStorage.removeItem(KEEP); } catch { /* nothing kept */ }
if (!window.crypto?.subtle || !window.AbortController) view = "cannot";
show();
if (old?.log?.length && view === "asking") carryOn(old);
if (!moving) root.classList.remove("again");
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

async function written(boxes) {
  let r;
  for (let i = 0; i < 2; i += 1) {
    await flush();
    if (unsent()) throw new Error("not sent yet");
    r = await ask("/live/letter", { method: "POST", body: boxes });
    if (r.status !== 403) break;
    forgotten();
  }
  if (!r.ok) throw new Error(String(r.status));
  return new DOMParser().parseFromString(await r.text(), "text/html").getElementById("paper");
}

const typedIn = () => { const form = $("paper").querySelector("form"); return new URLSearchParams(form ? new FormData(form) : typed || ""); };
const glide = (el, block) => el.scrollIntoView({ block, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });

async function letter(done) {
  const boxes = typedIn();
  if (!done) boxes.delete("done");
  try {
    const page = await written(boxes);
    $("paper").replaceWith(page); typed = null; tries = 0; note();
    page.querySelector("form").addEventListener("submit", (e) => { e.preventDefault(); e.stopPropagation(); letter(true); });
    page.querySelector("#copy")?.addEventListener("click", copy);
    const wrong = page.querySelector("[aria-invalid]"), to = wrong || page.querySelector("#ready h2") || page.querySelector("h2");
    to.focus({ preventScroll: true });
    if (done) glide(to.closest("label") || to, "center"); else glide(page, "start");
  } catch {
    note(words.lost);
    if (done) box.scrollIntoView({ block: "start" }); else again("open");
  }
}

// The letter did not arrive. Ask for it again in a moment, but not for ever.
function again(what) {
  due = what;
  if (unsent() || (tries += 1) > 6) return;  // while something is unsent, send() is already trying, and then opens the letter
  clearTimeout(timer); timer = setTimeout(flush, 1000 * tries);
}

// The light came back while the letter is open. Change the letter and leave the boxes alone, because someone may be typing in them.
async function renew() {
  const boxes = typedIn();
  if (!$("ready")) boxes.delete("done");
  try {
    const page = await written(boxes), now = $("paper");
    for (const part of [".letter", ".state", "#ready .row"]) {
      const fresh = page.querySelector(part), old = now.querySelector(part);
      if (fresh && old) old.replaceWith(fresh);
    }
    now.querySelector("#copy")?.addEventListener("click", copy);
    tries = 0;
  } catch { note(words.lost); again("again"); }
}

async function copy() {
  const letter = $("paper").querySelector(".letter .text"), button = $("copy");
  try { await navigator.clipboard.writeText(letter.textContent); button.textContent = words.copied; }
  catch { getSelection().selectAllChildren(letter); }  // the browser said no, so select it for the reader to copy
}
for (const button of box.querySelectorAll("[data-read-letter]")) button.addEventListener("click", () => ($("paper").hidden ? letter(false) : glide($("paper"), "start")));

$("stop").addEventListener("click", async () => {
  stopped = true; clearTimeout(timer); clearTimeout(settle); clearTimeout(looking);
  try {
    if (!(await ask("/live/stop", { method: "POST" })).ok) throw new Error();
    location.reload();
  } catch { stopped = false; note(words.still); flush(); if (way === "net") look(); }
});
// Leaving the page deletes the record too. If this message is lost, the server drops it after an hour.
addEventListener("pagehide", () => { if (begun && Date.now() - leaving > 5000) navigator.sendBeacon("/live/stop"); }); // even if the first answer is still on its way
addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });
for (const button of box.querySelectorAll(".agree")) button.disabled = false;  // until here a press would have done nothing
