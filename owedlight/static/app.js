// Comforts. Every page works without this file: the buttons are plain forms.
const busy = (form, on) => form.querySelectorAll("button").forEach((b) => (on ? b.setAttribute("aria-busy", "true") : b.removeAttribute("aria-busy")));

// Sends a form and gives back the page that answers it.
export async function ask(form) {
  const r = await fetch(form.getAttribute("action").split("#")[0], { method: "POST", body: new URLSearchParams(new FormData(form)) });
  if (!r.ok) throw new Error(String(r.status));
  return new DOMParser().parseFromString(await r.text(), "text/html");
}

// Settings are saved without leaving the page, so the phone code and your place on it stay.
async function keep(form, pressed) {
  const data = new URLSearchParams(new FormData(form));
  if (pressed?.name) data.set(pressed.name, pressed.value);
  form.inert = true;
  try {
    const r = await fetch(form.getAttribute("action"), { method: "POST", body: data });
    const got = new DOMParser().parseFromString(await r.text(), "text/html").getElementById("settings");
    if (!got) throw new Error(String(r.status));
    const y = scrollY, told = got.querySelector("#told"), words = told.textContent;
    told.textContent = "";
    form.replaceWith(got);
    scrollTo({ top: y, behavior: "instant" });
    const next = got.querySelector("[aria-invalid]") || (pressed?.name === "make" ? got.querySelector("[name=make]") : got.querySelector(".save button"));
    next.focus({ preventScroll: !next.matches("[aria-invalid]") });
    told.textContent = words; // written after it is on the page, so a screen reader says it
  } catch {
    form.inert = false;
    delete form.dataset.sent;
    busy(form, false);
    const told = form.querySelector("#told");
    told.className = "bad";
    told.textContent = form.dataset.lost;
  }
}

document.addEventListener("submit", async (e) => {
  const form = e.target, sure = e.submitter?.dataset.sure;
  if (sure && !confirm(sure)) return e.preventDefault();
  if (form.dataset.sent) return e.preventDefault();
  form.dataset.sent = "1";
  busy(form, true);
  if (form.id === "settings") { e.preventDefault(); return keep(form, e.submitter); }
  if (!("live" in form.dataset)) return;
  const card = form.closest(".cheat");
  if (!card) return; // stage.js looks after the plug
  e.preventDefault();
  try {
    const got = (await ask(form)).getElementById(card.id);
    document.getElementById("result")?.remove();
    card.replaceWith(got);
    got.querySelector("button").focus({ preventScroll: true });
  } catch { form.submit(); }
});
addEventListener("pageshow", () => document.querySelectorAll("form").forEach((f) => { delete f.dataset.sent; busy(f, false); }));

document.querySelectorAll("[data-read]").forEach((button) => {
  const lang = document.documentElement.lang;
  const voice = () => window.speechSynthesis?.getVoices().find((v) => v.lang.toLowerCase().startsWith(lang));
  const look = () => { button.hidden = !voice(); };
  look();
  window.speechSynthesis?.addEventListener?.("voiceschanged", look);
  button.addEventListener("click", () => {
    speechSynthesis.cancel();
    const words = new SpeechSynthesisUtterance(button.dataset.read);
    words.voice = voice();
    words.lang = words.voice.lang;
    speechSynthesis.speak(words);
  });
});

// Close the language list and the menu when something else is pressed.
document.addEventListener("pointerdown", (e) => {
  const list = document.querySelector(".lang[open]"), menu = document.getElementById("menu");
  if (list && !list.contains(e.target)) list.open = false;
  if (menu?.checked && !e.target.closest(".top")) menu.checked = false;
});
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  const list = document.querySelector(".lang[open]");
  if (list) { list.open = false; list.querySelector("summary").focus(); }
  document.getElementById("menu").checked = false;
});

if (document.querySelector(".stage[data-stage]")) import("./stage.js");
if (document.querySelector(".live")) import("./live.js").catch(() => { // too old to read it, so say so
  document.documentElement.classList.remove("again");
  document.querySelectorAll(".live [data-when]").forEach((el) => { el.hidden = el.dataset.when !== "cannot"; });
});
