"""The parts every page shares."""

import re
import unicodedata
from datetime import timedelta

from . import chain, hours, letters, record, rules, words
from .web import Reply, esc, file

FONTS = "https://fonts.googleapis.com/css2?family=Unbounded:wght@200..900&family=Onest:wght@400..800&display=swap"
BULB = ("M32 2C17.6 2 6 13.4 6 27.6c0 8.2 3.9 14 8.6 18.7 2.6 2.6 4.2 5 4.8 7.7h25.2c.6-2.7 2.2-5.1 4.8-7.7C54.1 41.6 58 35.8 "
        "58 27.6 58 13.4 46.4 2 32 2ZM20 57h24v3.2a2.4 2.4 0 0 1-2.4 2.4H22.4A2.4 2.4 0 0 1 20 60.2Z")
WIRE = ('<path d="M26 54V45C26 41 15.5 40.5 15.5 34V19.5"/><circle cx="28.4" cy="26.6" r="7.2"/>'
        '<path d="M38 54V45c0-4.5 2.5-5.5 5-8.6M40.6 19.5v8.6a5.2 5.2 0 0 0 10.4 0v-8.6"/>')
MARK = f'<svg class="mark" viewBox="0 0 64 64" aria-hidden="true"><path class="glass" d="{BULB}"/><g class="wire">{WIRE}</g></svg>'
LINES = "https://nigeriacurrently.com/lagos-customers-endure-outages-as-band-a-feeders-fail/"
PAID = "https://businessday.ng/news/article/discos-begin-paying-out-compensation-for-electricity-supply-failures/"
GROUND = {"sea": "#00b49b", "coral": "#e2625e", "yellow": "#ffdd00", "deep": "#004f46", "cream": "#fff1c4"}


def called(req, href, name):
    """The owner's pages are a sign-in for everyone who has not signed in."""
    return esc(req.t("Sign in" if href == "/home" and not req.mine else name))


def pick(req, options, here):
    """The choice between the sample house and the real thing."""
    links = "".join(f'<a href="{href}"{" aria-current=page" if href == here else ""}>{esc(req.t(name))}</a>' for href, name in options)
    return f'<div class="pick" role="group" aria-label="{esc(req.t("Choose what to try"))}">{links}</div>'


def foot(req, nav):
    t = req.t
    pages = "".join(f'<li><a href="{href}">{called(req, href, name)}</a></li>' for href, name in nav)
    proof = "".join(f'<li><a href="{url}" rel="noreferrer">{esc(t(name))}</a></li>' for url, name in (
        (LINES, "Band A lines in Lagos, August 2026"), (PAID, "Money paid back in Lagos, February 2026")))
    return f"""<footer><div class="about">{MARK}<div><p class="sign">Owedlight</p>
<p>{esc(t("Counts the hours your house has no electricity and writes the complaint to your power company."))}</p></div></div>
<div><h2>{esc(t("Pages"))}</h2><ul class="pages">{pages}</ul></div>
<div><h2>{esc(t("News reports we used"))}</h2><ul>{proof}</ul></div></footer>"""


def page(req, title, nav, body, status=200, note="", out=False, ground="sea", scripts=()):
    t, here = req.t, req.path
    links = "".join(
        f'<a href="{href}"{" aria-current=page" if here == href or (href != "/" and here.startswith(href + "/")) else ""}>{called(req, href, name)}</a>'
        for href, name in nav)
    tongues = "".join(
        f'<li><a href="/set?lang={code}&amp;back={esc(here)}" hreflang="{code}" lang="{code}"{" aria-current=true" if code == req.lang else ""}>{name}</a></li>'
        for code, name in words.LANGS.items())
    dark = req.theme == "dark"
    marks = f' data-ground="{ground}"' + (f' data-theme="{req.theme}"' if req.theme else "") + (" data-out" if out else "")
    about = esc(t("Counts the hours your house has no electricity and writes the complaint to your power company."))
    host = req.headers.get("X-Forwarded-Host") or req.headers.get("Host") or ""
    card = (f'<meta property="og:image" content="https://{host}/static/card.png"><meta name="twitter:card" content="summary_large_image">\n'
            if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host) else "")
    return Reply(f"""<!doctype html>
<html lang="{req.lang}"{marks}><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} | Owedlight</title>
<meta name="description" content="{about}"><meta property="og:title" content="Owedlight"><meta property="og:description" content="{about}">
{card}<meta name="theme-color" content="{GROUND[ground]}">
<link rel="icon" href="/static/icon.svg" type="image/svg+xml">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="{esc(FONTS)}">
<link rel="stylesheet" href="{file('app.css')}">
<script src="{file('first.js')}"></script><script src="{file('app.js')}" type="module"></script>{"".join(f'<link rel="modulepreload" href="{file(name)}">' for name in scripts)}</head>
<body><a class="skip" href="#main">{esc(t('Skip to the page'))}</a>
<header class="top"><a class="name" href="/">{MARK}<span>Owedlight</span></a>
<input type="checkbox" id="menu" aria-label="{esc(t('Pages'))}"><label class="burger" for="menu" aria-hidden="true"><i></i><i></i></label>
<div class="tools"><nav aria-label="{esc(t('Pages'))}">{links}</nav>
<details class="lang"><summary>{words.LANGS[req.lang]}</summary><ul>{tongues}</ul></details>
<a class="rocker" href="/set?theme={'light' if dark else 'dark'}&amp;back={esc(here)}" aria-label="{esc(t('Light page') if dark else t('Dark page'))}" title="{esc(t('Light page') if dark else t('Dark page'))}"><i></i></a></div></header>
<main id="main">{f'<p class="note">{esc(note)}</p>' if note else ''}{body}</main>
{foot(req, nav)}
</body></html>""", status)


def plain(text):
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def breadth(word):
    """About how wide a word is in the heading letters, in ems. Accents take no room."""
    return sum(.38 if c in "ijlI.,:;!'’" else .54 if c in "ftr" else 1.26 if c in "mwMW" else .84 for c in plain(word))


def title(text, last=False):
    """A heading in the size its longest word can take. `last` paints the last word."""
    long, all_of_it = max(map(breadth, text.split()), default=0), len(plain(text))
    size = next((s for s, word, line in (("xl", 4.75, 22), ("l", 6.7, 31), ("m", 8.7, 41)) if long <= word and all_of_it <= line), "s")
    first, _, end = text.rpartition(" ")
    inside = f"{esc(first)} <em>{esc(end)}</em>" if last else esc(text)
    inside = re.sub(r"[^\s<>]+-[^\s<>]+", r'<span class="whole">\g<0></span>', inside)
    return f'<h1 class="{size}">{inside}</h1>'


def hm(req, seconds):
    """9 h 05 min"""
    h, m = divmod(round(seconds / 60), 60)
    return f"{h} h {m:02d} min" if m else f"{h} h"


def num(req, value):
    """19.6, or 19,6 where people write it that way"""
    return words.number(req.lang, letters.num(value))


def when(at, tz):
    return letters.clock(at, tz)


def day_name(req, iso, year=False):
    return hours.short_day(iso, req.lang) + (f" {iso[:4]}" if year else "")


STATES = [("L", "Light"), ("D", "Power cut"), ("U", "Waiting for your answer"), ("?", "Not watched")]


def bulb(lit):
    """The bulb from the logo, big enough to light the page. The cord of the plug hangs from `.hem`."""
    glass = BULB.split("Z")[0] + "Z"
    return (f'<div class="bulb" data-lit="{int(lit)}"><svg viewBox="-28 -20 120 104" aria-hidden="true"><defs>'
            '<radialGradient id="warm" cx=".5" cy=".4" r=".66"><stop offset="0" stop-color="#fffbe0"/><stop offset=".42" stop-color="#ffe84a"/>'
            '<stop offset="1" stop-color="#ffc21a"/></radialGradient><radialGradient id="halo"><stop offset=".3" stop-color="#fff3a0" stop-opacity=".8"/>'
            '<stop offset=".62" stop-color="#ffdd00" stop-opacity=".22"/><stop offset="1" stop-color="#ffdd00" stop-opacity="0"/></radialGradient></defs>'
            f'<circle class="halo" cx="32" cy="27" r="56" fill="url(#halo)"/><path class="cold" d="{glass}"/><path class="hot" d="{glass}" fill="url(#warm)"/>'
            f'<g class="wire">{WIRE}</g><path class="shine" d="M12.6 24.5C13.8 16.4 19.6 10.6 27 9"/>'
            '<path class="cap" d="M19 56.4h26v4.9H19zM20.4 62.6h23.2V67H20.4zM22 68.3h20v2.9q0 4.3-5 4.3H27q-5 0-5-4.3z"/>'
            '<rect class="hem" x="31" y="74" width="2" height="2"/></svg></div>')


def week_part(req, week, title, pays):
    """Seven days as rows of 24 squares, and the hours a day they come to. `pays` is the promise, if there is one."""
    t, days = req.t, week["days"]
    if not days:
        return ""
    seen = {c for _, hours_of, _ in days for c in hours_of}
    said_as = {c: t(name) for c, name in STATES}
    rows = ""
    for name, letters_of, light in days:
        said = ", ".join(f"{n} h {said_as[c].lower()}" for n, c in hours.runs(letters_of))
        rows += (f'<div class="day"><b>{esc(name)}</b><span class="hrs" role="img" aria-label="{esc(said)}">{hours.boxes(hours.fit(letters_of))}</span>'
                 f'<em>{"" if light is None else num(req, light) + " h"}</em></div>')
    score = ""
    if week["average"] is not None:
        short = pays and week["average"] < pays
        label = t("hours of light a day, at most") if seen & {"U", "?"} else t("hours of light a day")
        score = (f'<p class="score{" short" if short else ""}"><strong>{num(req, week["average"])}</strong><span>{esc(label)}'
                 f'{"<b>" + esc(t("The house pays for {n}.", n=pays)) + "</b>" if pays else ""}</span></p>')
    legend = "".join(f'<li><i class="{hours.BOX[c]}"></i>{esc(said_as[c])}</li>' for c, _ in STATES if c in seen | {"L", "D"})
    return f"""<section class="wide-page" id="week"><div class="sheet dusk week"><div><h2 class="big">{esc(title)}</h2>
<p>{esc(t('Each row is a day and each square is one hour.'))}</p><ul class="legend">{legend}</ul>{score}</div>
<div class="rows"><div class="axis" aria-hidden="true"><span>00:00</span><span>06:00</span><span>12:00</span><span>18:00</span></div>{rows}</div></div></section>"""


def gauge(have, need, total=24):
    """Blocks filled up to what you have, with a mark at what is needed."""
    size = 480 / total
    blocks = "".join(f'<rect x="{i * size:g}" y="14" width="{size - 3:g}" height="46" rx="5"/>' for i in range(total))
    fill = max(0, min(total, have)) * size
    return (f'<svg class="gauge" viewBox="0 -2 486 66" aria-hidden="true"><g class="empty">{blocks}</g>'
            f'<svg x="0" y="0" width="{fill:g}" height="64"><g class="full">{blocks}</g></svg>'
            f'<path class="need" d="M{need * size - 1.5:g} 4v60M{need * size - 8:g}-1h13l-6.5 9z"/></svg>')


def rule_card(req, rule, found, tz):
    """What a rule says, and what this home's record says about it."""
    t = req.t
    state, kind = found["state"], rule["kind"]
    if kind == "hours_per_day":
        if state == "watching":
            now = t("{have} of {need} finished days so far. The check starts after that.", have=found["have"], need=found["need"])
            meter = gauge(found["have"], found["need"], found["need"])
        else:
            now = t("Over the last {days} finished days you had at most {average} hours a day on average. Your band promises {promised}.",
                    days=found["days"], average=num(req, found["average"]), promised=found["promised"])
            now += " " + {"fine": t("The company gave the hours it promised."), "ask": t("That is short, so it writes a letter."),
                          "full": t("It was short on every one of the seven days, so it writes a letter.")}[state]
            meter = gauge(found["average"], found["promised"])
    elif kind == "count_cuts":
        now = t("{have} long cuts since {first}. A claim needs {need}.", have=found["have"], need=found["need"],
                first=day_name(req, found["first"], True))
        meter = gauge(found["have"], found["need"], found["need"])
        if state == "claim":
            now += " " + t("That is enough, so it writes a letter.")
    else:
        now = t("Your longest cut so far is {have} hours. The rule starts after {need}.", have=num(req, found["have"]), need=found["need"])
        size = max(1, found["need"] / 24)
        meter = gauge(found["have"] / size, found["need"] / size, max(1, round(found["need"] / size)))
        if state == "auto":
            now += " " + t("That is enough, so it writes a letter.")
    sources = "".join(f'<li><a href="{esc(s["url"])}" rel="noreferrer">{esc(s["name"])}</a></li>' for s in rule["sources"])
    return f"""<article class="rule {'hot' if state in ('ask', 'full', 'claim', 'auto') else ''}">
<h2>{esc(t(rule['title']))}</h2><div class="now">{meter}<p>{esc(now)}</p></div><p>{esc(t(rule['says']))}</p>
<div class="care"><h3>{esc(t('What it cannot do'))}</h3><p>{esc(t(rule['limit']))}</p>
<ul>{sources}</ul><p>{esc(t('Checked on {day}.', day=day_name(req, rule['checked'], True)))}</p></div></article>"""


def letter_view(req, claim, to, stamp=""):
    """The letter exactly as it will be sent."""
    t = req.t
    rows = [r.split(",") for r in claim["record"].strip().splitlines()] or [[]]
    names = [t(n) for n in ("Day", "Light", "Dark", "Not confirmed", "Not watched", "Cuts")]
    table = "<tr>" + "".join(f"<th scope=col>{esc(n)}</th>" for n in names) + "</tr>" + "".join(
        "<tr>" + "".join(f"<td>{esc(c)}</td>" for c in r) + "</tr>" for r in rows[1:])
    return f"""<div class="letter"><dl><dt>{esc(t('To'))}</dt><dd>{esc(to or t('No address yet'))}</dd>
<dt>{esc(t('Subject'))}</dt><dd>{esc(claim['subject'])}</dd></dl><div class="signed"><div class="text" lang="en">{esc(claim['body'])}</div>{f'<p class="seal">{esc(stamp)}</p>' if stamp else ''}</div>
{f'<details><summary>{esc(t("Attached table"))}</summary><div class="wide"><table>{table}</table></div></details>' if claim["record"] else ''}</div>"""


def tally_lines(req, sums):
    t = req.t
    names = [("light", "Light"), ("dark", "Power cut"), ("unsure", "Waiting for your answer"), ("unknown", "Not watched")]
    return '<dl class="tally">' + "".join(
        f'<div class="{k}"><dt>{esc(t(n))}</dt><dd>{hm(req, sums[k])}</dd></div>' for k, n in names if sums[k] or k in ("light", "dark")) + "</dl>"


def day_strip(letters_of):
    """One day as 24 squares."""
    return f'<span class="hrs strip" aria-hidden="true">{hours.boxes(hours.fit(letters_of))}</span>'


def week(req, store, now, line=None):
    """The last seven days, with today cut off at the last report, and the hours a day they come to."""
    tz = store.get("tz")
    line = record.timeline(store) if line is None else line
    first = store.one("select min(at) from events")[0]
    if not first:
        return {"days": [], "average": None}
    heard = record.covered_until(store)
    today, begin = record.local_day(now, tz), record.local_day(first, tz)
    days, best, whole = [], 0, 0
    for i in range(6, -1, -1):
        day = today - timedelta(days=i)
        if day < begin:
            continue
        start, end = record.day_bounds(day, tz)
        letters_of, light = record.by_hour(line, start, end), None
        if day == today:
            letters_of = letters_of[:max(0, (min(now, heard) - start + 1800) // 3600)]
        if end <= heard:  # a finished day, counted the way the rule counts it
            had = end - start - record.tally(line, start, end)["dark"]
            best, whole, light = best + had, whole + 1, rules.hours(had)
        days.append((day_name(req, day.isoformat()), letters_of, light))
    return {"days": days, "average": rules.hours(best / whole) if whole else None}


def lost(req, nav):
    return page(req, req.t("There is no page here."), nav, f"""<section class="wide-page">{title(req.t('There is no page here.'))}
<p><a class="button main" href="/">{esc(req.t('Go to the first page'))}</a></p></section>""", 404)


def verdicts(store, now):
    found = rules.judge(store.get("place"), store.get("band"), chain.latest(store), record.timeline(store), now, store.get("tz"))
    return [(rules.book()[f["rule"]], f) for f in found]
