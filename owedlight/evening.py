"""The job that runs at 9 pm, on the owner's clock. It can run twice without harm."""

import json
import time

from . import chain, letters, record, rules, services, words
from .gateway import Gateway, Unavailable
from .store import data_dir

CLIPS = {"gone": "The power has gone. I have written down the time.", "back": "The power is back. I have written down the time."}
VOICES = ("en", "es")  # what Deepgram reads here. For the others the browser reads the count


def summary(store, now, lang="en"):
    """The last 24 hours in a few spoken sentences."""
    s = record.tally(record.timeline(store), now - 86400, now)
    promised = rules.book()["ng-band"]["bands"].get(store.get("band")) if store.get("place") == "ng" else None

    def t(text, seconds=0, **values):
        return words.say(lang, text, time=words.length(lang, seconds), **values)
    # What was not watched since the last report is not worth reading out if it is short.
    quiet = min(s["unknown"], max(0, now - record.covered_until(store)))
    unknown = s["unknown"] - quiet if quiet < 3900 else s["unknown"]
    if s["light"] + s["dark"] + s["unsure"] == 0:
        return t("I have no record of the last 24 hours.")
    said = [t("In the last 24 hours you had {time} of light.", s["light"]) if s["light"] >= 30 else
            t("I saw no light in the last 24 hours.")]
    if s["dark"]:
        said.append(t("The power was out for {time}.", s["dark"]))
    if s["unsure"]:
        said.append(t("I still need you to confirm {time}. Tell me if it was a power cut.", s["unsure"]))
    if unknown >= 60:
        said.append(t("No device was watching for {time}.", unknown))
    if promised:
        said.append(t("Your band promises {n} hours.", n=promised))
        if s["dark"] > (24 - promised) * 3600:
            said.append(t("You were at least {time} short.", s["dark"] - (24 - promised) * 3600))
    return " ".join(said)


def _save(name, data):
    folder = data_dir() / "audio"
    folder.mkdir(exist_ok=True)
    part = folder / (name + ".part")
    part.write_bytes(data)
    part.replace(folder / name)


def run(store, now=None, gw=None, say=print):
    now = int(now or time.time())
    gw = gw or Gateway(store)
    did = []

    def step(name, work):
        try:
            did.append(f"{name}: {work()}")
        except (Unavailable, letters.NotAllowed, KeyError, ValueError, OSError) as e:
            did.append(f"{name}: not done. {e}")
            store.note(f"{name}: {e}", now)

    step("Days finished", lambda: len(chain.close_days(store, now)))
    bad = chain.check(chain.pages(store))
    if bad:
        step("Record", lambda: f"page {bad[0]} does not match its fingerprint. No letter was written")
        store.set("broken", bad[0])
    else:
        store.set("broken", "")
        step("Letters", lambda: _letters(store, now, gw))
        if gw.has("box"):
            step("Pages filed in Box", lambda: services.file_pages(gw))
    if gw.has("pinecone"):
        step("Letters Pinecone can search", lambda: services.learn(gw, letters.mail(store)))
    lang = store.get("lang", "") or "en"
    text = summary(store, now, lang)
    store.set("evening.text", text)
    store.set("evening.said", json.dumps({code: summary(store, now, code) for code in words.LANGS}))
    store.set("evening.at", now)
    store.set("evening.audio", "")
    if gw.has("deepgram") and lang in VOICES:
        step("Tally spoken", lambda: _voice(store, gw, text, lang))
    for line in [text, *did]:
        say(line)
    return did


def _letters(store, now, gw):
    found = rules.due(store.get("place"), store.get("band"), chain.latest(store), record.timeline(store), now,
                      store.get("tz"))
    made = [letters.draft(store, f, gw, now) for f in found]
    letters.withdraw(store, now)
    return sum(1 for m in made if m)


def _voice(store, gw, text, lang):
    for name, text_ in CLIPS.items():
        file = f"{name}-{lang}.mp3"
        if not (data_dir() / "audio" / file).exists():
            _save(file, services.speak(gw, words.say(lang, text_), lang))
    _save("evening.mp3", services.speak(gw, text, lang))
    store.set("evening.audio", "evening.mp3")
    return "yes"
