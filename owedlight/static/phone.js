"use strict";
// Watches the charger. Everything it notices is written to the phone first and sent second,
// because the router often dies in the same second as the light.

const TICK = 10_000;       // look at the charger and write "still here"
const ASLEEP = 90_000;     // a longer silence means the page was not running
const SETTLE = 4_000;      // ignore a charger that flickers
const SET_BACK = 10_000;   // a clock moved back by more than this cannot be trusted across the change
const BEAT_MINUTE = 58;    // check in just before each hour, so the 9 pm tally is complete

const FONTS = "https://fonts.googleapis.com/css2?family=Unbounded:wght@200..900&family=Onest:wght@400..800&display=swap";

// iPhones and Firefox hide the charger. A router dies with the light, so there the Wi-Fi is watched instead.
// It looks like a battery to the rest of this page: `charging` says whether the thing being watched has power.
const wifi = new EventTarget();
Object.defineProperty(wifi, "charging", { get: () => navigator.onLine });
for (const kind of ["online", "offline"]) addEventListener(kind, () => wifi.dispatchEvent(new Event("chargingchange")));
let net = !navigator.getBattery;

const $ = (id) => document.getElementById(id);
const KEY = "owedlight";
const fresh = () => ({ seq: 0, queue: [], answers: [], watching: false, lastTick: 0, power: null, since: 0, lastBeat: "", lastSent: 0, ask: null });
const kept = () => { try { return JSON.parse(localStorage.getItem(KEY) || "{}"); } catch { return {}; } };
let me = Object.assign(fresh(), kept());
let battery = null, lock = null, busy = false, refused = false, retryAt = 0, wait = 10_000, touched = Date.now(), settle = null, clips = {}, other = false;

const level = () => (battery && !net ? Math.round(battery.level * 100) : undefined);
const save = () => { if (!other) localStorage.setItem(KEY, JSON.stringify(me)); };
const lang = () => (WORDS[me.lang] ? me.lang : (navigator.languages || [navigator.language]).map((l) => l.toLowerCase().split("-")[0]).find((l) => WORDS[l]) || "en");
const t = (key, v = {}) => WORDS[lang()][key].replace(/\{(\w+)\}/g, (_, k) => v[k]);
const clock = (ms) => new Date(ms).toLocaleTimeString(lang(), { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

function problem(key) { $("problem").hidden = !key; $("problem").textContent = key ? t(key) : ""; }

function show() {
  document.documentElement.lang = lang();
  document.querySelectorAll("[data-t]").forEach((el) => { el.textContent = t((net && el.dataset.net) || el.dataset.t); });
  $("lang").value = lang();
  document.body.dataset.power = me.id && me.watching ? (me.power ? "on" : "off") : me.id ? "ready" : "pair";
  $("pair").hidden = Boolean(me.id);
  $("ready").hidden = !me.id || me.watching;
  $("watch").hidden = !me.id || !me.watching;
  $("linked").hidden = !me.id;
  if (!me.watching) return;
  $("state").textContent = t(me.power ? "on" : "off");
  $("since").textContent = t("since", { t: clock(me.since) });
  $("sent").textContent = me.lastSent ? clock(me.lastSent) : t("never");
  $("waiting").textContent = me.queue.length + me.answers.length;
  $("screen").textContent = t(lock ? "stays" : "sleeps");
  $("battery").textContent = level() === undefined ? "" : level() + "%";
  $("battery").parentNode.hidden = net;
  $("ask").hidden = !me.ask;
  if (me.ask) {
    const kind = me.ask.power ? "On" : "Off";
    $("askText").textContent = t("ask" + kind, { t: clock(me.ask.at) });
    $("yes").textContent = t("yes" + kind);
    $("no").textContent = t(net && !me.ask.power ? "noNet" : "no" + kind);
  }
  $("nightClock").textContent = clock(Date.now());
  $("nightState").textContent = t(me.power ? "on" : "off");
}

function add(kind, at, more = {}) {
  me.seq += 1;
  me.queue.push({ seq: me.seq, kind, power: me.power, at, level: level(), ...more });
}

// True if the page was asleep. The missing stretch is reported as a gap, never guessed.
function gap(now) {
  if (me.lastTick - now > SET_BACK) return setBack(now);
  if (!me.lastTick || now - me.lastTick <= ASLEEP) return false;
  const before = me.power;
  me.power = battery.charging ? 1 : 0;
  add("gap", now, { gap_from: me.lastTick });
  if (me.power !== before) me.since = now;
  if (me.power !== before || !me.power) me.ask = { seq: me.seq, power: me.power, at: now };
  me.lastTick = now;
  return true;
}

// The phone's clock was moved back. What is waiting was timed by the old clock, so it moves back by as much.
// Nobody can say how long the page was away, so one number is left out: the server counts that stretch as unknown.
function setBack(now) {
  const by = me.lastTick - now;
  for (const e of me.queue) { e.at -= by; if (e.gap_from) e.gap_from -= by; }
  me.power = battery.charging ? 1 : 0;
  me.since = me.lastTick = now;
  retryAt = 0;
  me.seq += 1;
  add("start", now);
  me.ask = me.power ? null : { seq: me.seq, power: 0, at: now };
  return true;
}

function changed(at) {
  const now = Date.now(), power = battery.charging ? 1 : 0;
  if (gap(now)) return finish();
  if (power === me.power) return;
  me.power = power;
  me.since = at;
  add(power ? "on" : "off", at);
  me.ask = { seq: me.seq, power, at };
  me.lastTick = now;
  say(power ? "Back" : "Gone");
  finish();
}

function finish() { save(); show(); flush(); }

function notice() {
  const at = Date.now();
  clearTimeout(settle);
  settle = setTimeout(() => { settle = null; changed(at); }, SETTLE);
}

function tick() {
  if (!me.watching || !battery) return;
  const now = Date.now();
  if (!gap(now) && (battery.charging ? 1 : 0) !== me.power && settle === null) notice();
  me.lastTick = now;
  const d = new Date(now), hour = d.toDateString() + d.getHours();
  if (d.getMinutes() >= BEAT_MINUTE && me.lastBeat !== hour) { me.lastBeat = hour; add("beat", now); }
  if (!lock) stayOn();
  save();
  show();
  flush();
  $("night").hidden = now - touched < 45_000 || Boolean(me.ask);
}

async function sign(text) {
  const bytes = Uint8Array.from(me.secret.match(/../g), (h) => parseInt(h, 16));
  const key = await crypto.subtle.importKey("raw", bytes, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(text)));
  return Array.from(mac, (b) => b.toString(16).padStart(2, "0")).join("");
}

async function post(path, value) {
  const body = JSON.stringify({ device: me.id, ...value });
  const stop = new AbortController(), timer = setTimeout(() => stop.abort(), 25_000);
  try {
    return await fetch(path, { method: "POST", body, signal: stop.signal,
      headers: { "Content-Type": "application/json", "X-Device": me.id, "X-Sign": await sign(body) } });
  } finally { clearTimeout(timer); }
}

async function flush() {
  if (busy || other || !me.id || Date.now() < retryAt || !(me.queue.length || me.answers.length)) return;
  busy = true;
  let size = 200;
  try {
    while (me.queue.length) {
      const batch = me.queue.slice(0, size);
      const r = await post("/event", { sent: Date.now(), events: batch, sense: net ? "net" : undefined });
      refused = r.status === 403;
      if (refused) { problem("notPaired"); throw new Error("refused"); }
      if (r.status === 400) { // one of them is wrong in itself. Find it and leave it out, so the rest can go
        size = Math.ceil(batch.length / 2);
        if (batch.length === 1) { me.queue = me.queue.filter((e) => e.seq > batch[0].seq); save(); }
        continue;
      }
      if (!r.ok) throw new Error(String(r.status));
      const last = batch[batch.length - 1].seq;
      me.queue = me.queue.filter((e) => e.seq > last);
      me.lastSent = Date.now();
      size = Math.min(200, size * 2);
      save();
    }
    while (me.answers.length) {
      const r = await post("/answer", me.answers[0]);
      if (!r.ok && r.status !== 403 && r.status !== 400) throw new Error(String(r.status));
      me.answers.shift();
      save();
    }
    wait = 10_000;
    problem(null);
  } catch (e) {
    retryAt = Date.now() + wait;
    wait = Math.min(wait * 2, 120_000);
    if (e.message !== "refused") problem("offline");
  } finally { busy = false; show(); }
}

async function stayOn() {
  if (document.visibilityState !== "visible" || !navigator.wakeLock) return;
  try {
    lock = await navigator.wakeLock.request("screen");
    lock.addEventListener("release", () => { lock = null; show(); });
  } catch { lock = null; }
}

// The spoken clips are kept on the phone, so they still play with no internet.
async function loadClips() {
  if (lang() !== "en" && lang() !== "es") return;
  for (const name of ["gone", "back"]) {
    try {
      const r = await fetch(`/clip/${name}-${lang()}.mp3`);
      if (r.ok) clips[name] = URL.createObjectURL(await r.blob());
    } catch { /* the phone's own voice is used instead */ }
  }
}

function say(what) {
  const clip = clips[what.toLowerCase()];
  const own = () => {
    if (!window.speechSynthesis) return;
    // Few phones have a voice for every language here. Without one it says it in English.
    const voices = speechSynthesis.getVoices(), mine = voices.find((v) => v.lang.toLowerCase().startsWith(lang()));
    const code = mine || !voices.length ? lang() : "en", words = new SpeechSynthesisUtterance(WORDS[code]["said" + what]);
    if (mine) words.voice = mine;
    words.lang = mine ? mine.lang : code;
    speechSynthesis.speak(words);
  };
  if (clip) new Audio(clip).play().catch(own); else own();
}

// Two open copies of this page would number their reports twice, so only one of them may watch.
async function alone() {
  if (!navigator.locks) return;
  const told = setTimeout(() => {
    other = true;
    document.querySelectorAll("main, #linked").forEach((el) => { el.inert = true; });
    problem("twice");
  }, 1500);
  await new Promise((go) => navigator.locks.request(KEY, () => { go(); return new Promise(() => {}); }));
  clearTimeout(told);
  if (other) { location.reload(); await new Promise(() => {}); }
  me = Object.assign(fresh(), kept());
}

async function watch(first) {
  if (!window.isSecureContext) return problem("insecure");
  await alone();
  try { battery = net ? wifi : await navigator.getBattery(); } catch { net = true; battery = wifi; }
  const now = Date.now();
  me.watching = true;
  if (first || me.power === null) {
    me.power = battery.charging ? 1 : 0;
    me.since = now;
    me.ask = null;
    // Hours between stopping and starting again are a gap too.
    if (me.seq && me.lastTick) add("gap", now, { gap_from: me.lastTick }); else add("start", now);
    if (!me.power) me.ask = { seq: me.seq, power: 0, at: now };
    me.lastTick = now;
  }
  battery.addEventListener("chargingchange", notice);
  stayOn();
  loadClips();
  save();
  tick();
  setInterval(tick, TICK);
}

for (const code in WORDS) $("lang").add(new Option(WORDS[code].name, code));
$("lang").onchange = () => { me.lang = $("lang").value; clips = {}; save(); show(); loadClips(); };
$("start").onclick = () => { if (window.speechSynthesis) speechSynthesis.getVoices(); watch(true); };
$("stop").onclick = () => {
  if (!confirm(t("stopSure"))) return;
  tick();
  me.watching = false;
  save();
  flush().finally(() => location.reload());
};
// Sends what is still waiting, tells the server, and only then forgets its own secret.
$("leave").onclick = async () => {
  if (!confirm(t("leaveSure"))) return;
  $("leave").disabled = true;
  retryAt = 0;
  if (me.watching && battery) { tick(); add("beat", Date.now()); save(); }
  flush();
  while (busy) await new Promise((r) => setTimeout(r, 200));
  try {
    if ((me.queue.length || me.answers.length) && !refused) throw new Error("waiting");
    const r = await post("/leave", { leave: true });
    if (!r.ok && r.status !== 403) throw new Error(String(r.status)); // 403: it was already disconnected in Settings
    localStorage.setItem(KEY, JSON.stringify({ lang: me.lang }));
    me.watching = false;
    location.reload();
  } catch { $("leave").disabled = false; problem("leaveLater"); }
};
function reply(choice) {
  if (!me.ask) return;
  me.answers.push({ seq: me.ask.seq, answer: choice });
  me.ask = null;
  retryAt = 0;
  finish();
}
$("yes").onclick = () => reply(me.ask.power ? "grid" : "cut");
$("no").onclick = () => reply(me.ask.power ? "generator" : "unplugged");
$("pairForm").onsubmit = async (e) => {
  e.preventDefault();
  problem(null);
  try {
    const r = await fetch("/pair", { method: "POST", body: JSON.stringify({ code: $("code").value }), headers: { "Content-Type": "application/json", "Accept-Language": lang() } });
    const got = await r.json();
    if (!r.ok) { $("problem").hidden = false; $("problem").textContent = got.error; return; }
    me = Object.assign(fresh(), { lang: me.lang, id: got.id, secret: got.secret });
    save();
    show();
  } catch { problem("offline"); }
};
for (const kind of ["pointerdown", "keydown"]) addEventListener(kind, () => { touched = Date.now(); $("night").hidden = true; });
addEventListener("online", () => { retryAt = 0; flush(); });
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && me.watching) { stayOn(); tick(); } });
// Another tab was connected or started. Show the same thing here.
addEventListener("storage", (e) => { if (e.key === KEY && !battery && !other && !me.watching) location.reload(); });
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/worker.js", { scope: "/phone" }).catch(() => {});
show();
if (me.id && me.watching) watch(false);
// Last of all, and never waited for: with the router dead this request could hang.
document.head.append(Object.assign(document.createElement("link"), { rel: "stylesheet", href: FONTS, crossOrigin: "anonymous" }));
