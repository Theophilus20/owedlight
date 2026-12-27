"""The owner's pages, under /home. `signin.py` decides who gets to see them."""

import hmac
import json
import re
import time

from . import chain, evening, events, letters, look, record, rules, services, showroom, web, words
from .gateway import Gateway, Unavailable
from .store import data_dir
from .web import esc

NAV = showroom.NAV
TABS = [("/home", "Today"), ("/home/record", "Record"), ("/home/letters", "Letters"), ("/home/rules", "My rules"), ("/home/settings", "Settings")]
BANDS = tuple("ABCDE")
LETTER = re.compile(r"/home/letters/([1-9][0-9]{0,8})(?:/([a-z]+))?")
ZONES = {"ng": "Africa/Lagos", "gb": "Europe/London", "ny": "America/New_York"}
STATUS = {"draft": "Waiting for you", "approved": "Approved, not sent", "sending": "Being sent", "unclear": "Not sure it was sent",
          "sent": "Sent"}


class Page:
    def __init__(self, req, store, gw):
        self.req, self.store, self.gw, self.t, self.now = req, store, gw, req.t, int(time.time())
        self.tz = store.get("tz")

    def form(self, action, inside, label, kind=""):
        key = self.store.secret("form_key")
        return (f'<form method="post" action="{action}"><input type="hidden" name="key" value="{key}">{inside}'
                f'<button class="{kind}">{esc(label)}</button></form>')

    def button(self, action, label, kind="", **values):
        return self.form(action, "".join(f'<input type="hidden" name="{esc(k)}" value="{esc(v)}">' for k, v in values.items()), label, kind)

    def show(self, title, body, status=200, ground="cream", out=False):
        note = self.req.query.get("said", "")
        return look.page(self.req, title, NAV, self.tabs(SAID.get(note) and self.t(SAID[note])) + body, status, "", out, ground)

    def tabs(self, note=""):
        here = self.req.path
        links = "".join(f'<a href="{href}"{" aria-current=page" if here == href or (href != "/home" and here.startswith(href + "/")) else ""}>{esc(self.t(name))}</a>'
                        for href, name in TABS)
        leave = f'<form method="post" action="/home/out"><button class="quiet">{esc(self.t("Sign out"))}</button></form>' if self.req.mine == "signed in" else ""
        return f'<div class="tabs"><div role="navigation" aria-label="{esc(self.t("My home"))}">{links}</div>{leave}</div>' + (f'<p class="note" role="status">{esc(note)}</p>' if note else "")


SAID = {"saved": "Saved.", "sent": "The letter has been sent.", "approved": "Approved.",
        "checked": "The evening check ran.", "removed": "Disconnected. The hours it saved are still in your record."}



def sorry(p, error):
    back = p.req.headers.get("Referer") or "/home"
    path = web.urlsplit(back).path
    return p.show(p.t("Not done"), f"""<section class="wide-page"><div>{look.title(p.t('That was not done.'))}
<p class="lead">{esc(p.t(str(error)))}</p><p><a class="button main" href="{esc(web.back_to(path))}">{esc(p.t('Go back'))}</a></p></div></section>""", 400)


def questions(p):
    out = ""
    for q in record.open_questions(p.store)[:3]:
        net = p.store.get("net." + q["device"], "")
        at = f"{letters.clock(q['at'], p.tz)}, {look.day_name(p.req, record.local_day(q['at'], p.tz).isoformat())}"
        out += f"""<div class="ask"><h2>{esc(p.t('What happened at {time}?', time=at))}</h2>
<p>{esc(p.t('{device} lost the internet.' if net else '{device} stopped charging.', device=q['name']))}</p><div class="row">
{p.button('/home/answer', p.t('The power went'), 'main', event=q['id'], choice='cut')}
{p.button('/home/answer', p.t('Only the internet stopped') if net else p.t('Someone unplugged it'), event=q['id'], choice='unplugged')}</div></div>"""
    return out


def today(p):
    t, s = p.t, p.store
    newest = "select e.*, d.name, d.removed from events e join devices d on d.id = e.device{} order by e.at desc, e.id desc limit 1"
    here = s.one("select name from devices where removed is null order by created desc limit 1")
    # A phone that was disconnected says nothing about the light now, only about the hours it saved.
    last = s.one(newest.format(" where d.removed is null")) or s.one(newest.format(""))
    if last is None:
        title, text = ((t("{device} is connected but not watching yet.", device=here["name"]), t("Open the phone page on it and press Start watching.")) if here else
                       (t("No phone is connected yet."), t("Connect an old phone or a laptop. The record starts the moment it does.")))
        link = "" if here else f'<p><a class="button main" href="/home/settings">{esc(t("Connect a device"))}</a></p>'
        return p.show(t("Today"), f"""<section class="stage"><div class="panel">{look.title(title)}
<p class="lead">{esc(text)}</p>{link}</div>{look.bulb(True)}</section>""", ground="sea")
    line = record.timeline(s)
    week = look.week(p.req, s, p.now, line)
    gone = last["removed"] is not None
    quiet = gone or p.now - last["at"] > 2 * 3600
    since = s.one("select at from events where device = ? and id > coalesce((select max(id) from events where device = ? and power != ?), 0)"
                  " order by id limit 1", last["device"], last["device"], last["power"])["at"]
    at = letters.clock(since, p.tz) + ", " + look.day_name(p.req, record.local_day(since, p.tz).isoformat())
    link = ""
    if gone and here:
        title, text = t("{device} is connected but not watching yet.", device=here["name"]), t("Open the phone page on it and press Start watching.")
    elif gone:
        when = letters.clock(last["at"], p.tz) + ", " + look.day_name(p.req, record.local_day(last["at"], p.tz).isoformat())
        title = t("No phone is connected.")
        text = t("{device} sent its last report at {time}. Nothing is being counted now. The hours it saved are below.", device=last["name"], time=when)
        link = f'<p><a class="button main" href="/home/settings">{esc(t("Connect a device"))}</a></p>'
    elif quiet:
        title = t("No word since {time}.", time=letters.clock(last["at"], p.tz))
        text = t("{device} has not checked in. Its internet may be down, or its page may be closed. These hours count as unknown until it does.", device=last["name"])
    else:
        title = t("The light is on.") if last["power"] else t("The light is off.")
        text = t("Since {time}. Reported by {device}.", time=at, device=last["name"])
    gen = ""
    if last["power"] and not quiet and last["kind"] in ("on", "gap", "beat"):
        ev = s.one("select e.id, (select answer from answers where event_id = e.id order by id desc limit 1) said from events e where device = ? and at = ? and power = 1 order by id limit 1", last["device"], since)
        if ev and ev["said"] != "generator":
            gen = f'<details class="small"><summary>{esc(t("Is this your own power?"))}</summary>{p.button("/home/answer", t("Yes, my generator or inverter is on"), event=ev["id"], choice="generator")}</details>'
        elif ev:
            gen = f'<p class="small">{esc(t("You said this is your own generator, so these hours count as a power cut."))}</p>' + p.button("/home/answer", t("The power is back"), event=ev["id"], choice="grid")
    start, _ = record.day_bounds(record.local_day(p.now, p.tz), p.tz)
    until = max(start, min(p.now, record.covered_until(s)))
    spoken = s.get("evening.text", "")
    speech = ""
    if spoken:
        when = letters.clock(int(s.get("evening.at")), p.tz)
        same = p.req.lang == (s.get("lang", "") or "en")
        spoken = spoken if same else json.loads(s.get("evening.said", "{}")).get(p.req.lang, spoken)
        player = '<audio controls preload="none" src="/home/evening.mp3"></audio>' if same and s.get("evening.audio", "") else \
            f'<button type="button" data-read="{esc(spoken)}" hidden>{esc(t("Read it aloud"))}</button>'
        speech = f'<div class="said"><h2>{esc(t("The count at {time}", time=when))}</h2><p>{esc(spoken)}</p>{player}</div>'
    waiting = s.one("select count(*) from claims where status in ('draft', 'approved', 'unclear')")[0]
    mail = f'<p><a class="button main" href="/home/letters">{esc(t("A letter is waiting for you"))}</a></p>' if waiting else ""
    broken = f'<p class="alarm">{esc(t("Page {n} of the record was changed after it was written. No letters will be made until this is looked at.", n=s.get("broken")))}</p>' if s.get("broken", "") else ""
    promised = rules.book()["ng-band"]["bands"].get(s.get("band")) if s.get("place") == "ng" else None
    return p.show(t("Today"), f"""<section class="stage"><div class="panel">{broken}{look.title(title)}<p class="lead">{esc(text)}</p>{link}{gen}
{questions(p)}{mail}<h2>{esc(t('Today so far'))}</h2>{look.day_strip(week['days'][-1][1])}{look.tally_lines(p.req, record.tally(line, start, until))}{speech}
{p.button('/home/evening', t('Run the 9 pm check now'), 'quiet')}</div>
{look.bulb(bool(last['power']) and not quiet)}</section>
{look.week_part(p.req, week, t('Your week'), promised)}""", ground="sea", out=not last["power"] and not quiet)


def record_page(p):
    t, rows = p.t, chain.pages(p.store)
    filed = {r["n"]: r for r in p.store.all("select * from filed")}
    bad = set(chain.check(rows))
    out = ""
    for r in reversed(rows):
        b = json.loads(r["body"])
        cuts = ", ".join(f"{letters.clock(c['from'], b['tz'])} {t('to')} {letters.clock(c['to'], b['tz'])}" for c in b["cuts"]) or t("None")
        s = b["seconds"]
        copy = f"Box, {esc(filed[r['n']]['filed_at'][:16].replace('T', ' '))}" if r["n"] in filed else esc(t("Not yet"))
        fix = f' <span class="tag">{esc(t("corrects page {n}", n=b["corrects"]))}</span>' if "corrects" in b else ""
        mark = f' <span class="tag bad">{esc(t("does not match"))}</span>' if r["n"] in bad else ""
        out += (f"<tr><td>{r['n']}</td><th scope=row>{look.day_name(p.req, r['date'], True)}{fix}{mark}</th><td class='hours'>{look.day_strip(b['hours'])}</td><td>{look.hm(p.req, s['light'])}</td>"
                f"<td>{look.hm(p.req, s['dark'])}</td><td>{look.hm(p.req, s['unsure'] + s['unknown'])}</td><td>{esc(cuts)}</td>"
                f"<td><code>{r['hash'][:10]}</code></td><td>{copy}</td></tr>")
    head = "".join(f"<th scope=col>{esc(t(x))}</th>" for x in ("Page", "Day", "Hours", "Light", "Dark", "Not sure", "Cuts", "Fingerprint", "Copy"))
    state = (t("Page {n} does not match. It was changed after it was written.", n=min(bad)) if bad else
             t("Every page matches.") if rows else t("The first page is written after midnight, when the first day is over."))
    return p.show(t("Record"), f"""<section class="wide-page">{look.title(t('One page for each day.'))}
<p class="lead">{esc(t('Each page has a fingerprint of the page before it, so a changed page no longer matches. If you answer a question late, a correction is added and the old page stays.'))}</p>
<p class="{'alarm' if bad else 'fine'}">{esc(state)}</p><div class="wide sheet"><table class="plain days"><thead><tr>{head}</tr></thead><tbody>{out}</tbody></table></div>
<p><a class="button" href="/home/record.json" download="owedlight-record.json">{esc(t('Download the record'))}</a></p></section>""", ground="deep")


def found(p, asked):
    t, s = p.t, p.store
    exact, near, trouble = letters.find(s, p.gw, asked)

    def line(i):
        kind, n = i.split("-")
        if kind == "letter":
            c = s.one("select * from claims where id = ?", int(n))
            return f'<li><a href="/home/letters/{n}"><strong>{esc(c["subject"])}</strong><span>{esc(t("Your letter"))}</span></a></li>'
        r = s.one("select * from replies where id = ?", int(n))
        inside = f'<strong>{esc(r["subject"] or r["sender"])}</strong><span>{esc(t("Answer from {name}", name=r["sender"]))}</span>'
        return f'<li><a href="/home/letters/{r["claim_id"]}">{inside}</a></li>' if r["claim_id"] else f'<li class="said"><strong>{esc(r["subject"] or r["sender"])}</strong><p class="text">{esc(r["body"][:1500])}</p></li>'

    def part(title, ids):
        return f'<h2>{esc(t(title))}</h2><ul class="mail">{"".join(map(line, ids))}</ul>' if ids else ""
    none = "" if exact or near else f'<p class="lead">{esc(t("Nothing found."))}</p>'
    return (none + part("With those words", exact) + part("Close in meaning", near) + (f'<p class="small">{esc(trouble)}</p>' if trouble else "")
            + f'<p><a class="button" href="/home/letters">{esc(t("All letters"))}</a></p>')


def letters_page(p):
    t, out = p.t, ""
    for c in p.store.all("select * from claims order by id desc"):
        status = t(STATUS[c["status"]])
        if c["status"] == "sent" and c["outcome"]:
            status = t({"paid": "Paid", "refused": "Refused", "waiting": "Waiting for an answer"}[c["outcome"]])
        out += (f'<li><a href="/home/letters/{c["id"]}"><strong>{esc(c["subject"])}</strong><span>{esc(status)}</span></a></li>')
    body = f'<ul class="mail">{out}</ul>' if out else f'<p class="lead">{esc(t("No letters yet. One is written when the record shows the company fell short."))}</p>'
    asked = " ".join(p.req.query.get("find", "").split())[:200]
    if out or asked:
        body = f"""<form class="find" method="get" action="/home/letters" role="search"><label>{esc(t("Find in your letters and the answers"))}
<input type="search" name="find" value="{esc(asked)}" maxlength="200" required></label><button>{esc(t("Find"))}</button></form>""" + (found(p, asked) if asked else body)
    lost = "" if asked else "".join(f'<li><strong>{esc(r["sender"])}</strong><p class="text">{esc(r["body"][:1500])}</p></li>' for r in
                   p.store.all("select * from replies where claim_id is null order by id desc limit 20"))
    other = f'<h2>{esc(t("Other mail"))}</h2><ul class="replies">{lost}</ul>' if lost else ""
    return p.show(t("Letters"), f'<section class="wide-page">{look.title(t("Letters"))}{body}{other}</section>', ground="coral")


def letter_page(p, claim):
    t, s = p.t, p.store
    who = letters.contact(s, claim["to_role"])
    to = claim["sent_to"] or (who["address"] if who else "")
    path = f"/home/letters/{claim['id']}"
    act = ""
    if claim["error"]:
        act += f'<p class="alarm">{esc(t(claim["error"]))}</p>'
    if claim["status"] in ("draft", "approved"):
        if who is None:
            act += f'<p class="alarm">{esc(t("There is no address for this letter yet."))}</p><p><a class="button main" href="/home/settings#contacts">{esc(t("Add the address"))}</a></p>'
        elif letters.stale(s, claim):
            act += f'<p class="alarm">{esc(t("Your record changed after this letter was written. Run the 9 pm check, then read it again."))}</p>' + p.button("/home/evening", t("Run the 9 pm check now"), "main")
        elif letters.NO_NAME in claim["body"] or letters.NO_NUMBER in claim["body"]:
            act += (f'<p class="alarm">{esc(t("The company needs your name and your account or meter number to find you."))}</p>'
                    f'<p><a class="button main" href="/home/settings#home">{esc(t("Add them in Settings"))}</a></p>')
        elif "[your" in claim["body"]:
            act += f'<p class="alarm">{esc(t("Fill in the parts in square brackets first."))}</p>'
        elif claim["status"] == "draft":
            odd = letters.to_check(s, claim)
            tick = (f'<p class="alarm">{esc(t("These are not in your record: {list}", list=", ".join(odd)))}</p><label class="tick"><input type="checkbox" name="checked" value="1" required> '
                    f'{esc(t("I have checked them and they are right"))}</label>') if odd else f'<p>{esc(t("Every number in it matches your record."))}</p>'
            seal = letters.seal(who["address"], claim["subject"], claim["body"], claim["record"])
            act += p.form(path + "/send", f'{tick}<input type="hidden" name="seal" value="{seal}">', t("Send it to {name}", name=who["name"]), "main")
        else:
            act += p.button(path + "/again", t("Send it now"), "main")
        act += (f'<details{" open" if "[your" in claim["body"] else ""}><summary>{esc(t("Change the letter"))}</summary>' + p.form(path + "/edit", (
            f'<label>{esc(t("Subject"))}<input name="subject" value="{esc(claim["subject"])}" maxlength="200" required></label>'
            f'<label>{esc(t("Letter"))}<textarea name="body" rows="16" required>{esc(claim["body"])}</textarea></label>'), t("Save the changes")) + "</details>")
    elif claim["status"] == "sending" and not letters.cut_off(claim, p.now):
        act += f'<p class="lead">{esc(t("It is being sent. Open this page again in two minutes."))}</p>'
    elif claim["status"] in ("unclear", "sending"):
        act += f"""<h2>{esc(t('Was it sent?'))}</h2><p>{esc(t('The connection broke while it was being sent. Look in your AgentMail sent folder before you try again.'))}</p>
<div class="row">{p.button(path + '/unclear', t('Yes, it is there'), 'main', went=1)}{p.button(path + '/unclear', t('No, it was not sent'), went=0)}</div>"""
    else:
        sent = look.day_name(p.req, record.local_day(claim["sent_at"], p.tz).isoformat(), True)
        act += f'<p>{esc(t("Sent on {day}.", day=sent))} {esc(t("Look for an answer by {day}.", day=look.day_name(p.req, claim["remind_on"], True)) if claim["remind_on"] else "")}</p>'
        act += f'<h2>{esc(t("What did they say?"))}</h2><div class="row">' + "".join(
            p.button(path + "/outcome", t(n), "main" if claim["outcome"] == k else "", outcome=k)
            for k, n in (("paid", "They paid"), ("refused", "They refused"), ("waiting", "No answer yet"))) + "</div>"
        if claim["to_role"] == "company" and claim["outcome"] != "paid":
            act += p.button(path + "/escalate", t("Write to the regulator"), "quiet")
    replies = "".join(f'<li><strong>{esc(r["sender"])}</strong><p class="text">{esc(r["body"])}</p></li>' for r in
                      s.all("select * from replies where claim_id = ? order by id", claim["id"]))
    if replies:
        act += f'<h2>{esc(t("Replies"))}</h2><p class="small">{esc(t("The agent keeps replies for you to read. It never acts on them."))}</p><ul class="replies">{replies}</ul>'
    return p.show(claim["subject"], f'<section class="split letterside"><div>{look.title(t(STATUS[claim["status"]]))}{act}</div>{look.letter_view(p.req, claim, to, t("Sent") if claim["status"] == "sent" else "")}</section>', ground="coral")


def rules_page(p):
    cards = "".join(look.rule_card(p.req, r, f, p.tz) for r, f in look.verdicts(p.store, p.now))
    return p.show(p.t("The rules"), f"""<section class="wide-page">{look.title(p.t('The rules in {place}', place=p.t(rules.PLACES[p.store.get('place')])))}
<p class="lead">{esc(p.t('Ordinary code does these checks. No AI decides whether you are owed anything. An hour nobody can confirm is counted as light.'))}</p>
<div class="cards">{cards}</div></section>""", ground="yellow")


def settings(p, typed=None, wrong=None):
    """One form and one Save for the whole page. After a mistake, `typed` puts back everything that was written."""
    t, s, wrong = p.t, p.store, wrong or {}

    def label(name, says, inside, hint="", optional=False):
        tag = f' <em class="opt">{esc(t("optional"))}</em>' if optional else ""
        bad = f'<small class="wrong">{esc(t(wrong[name]))}</small>' if name in wrong else ""
        return f'<label>{esc(t(says))}{tag}{inside}{bad}{f"<small>{esc(t(hint))}</small>" if hint else ""}</label>'

    def box(name, says, now, hint="", optional=False, size=100, more=""):
        value = esc((typed or {}).get(name, now))
        flag = ' aria-invalid="true"' if name in wrong else ""
        return label(name, says, f'<input name="{name}" value="{value}" maxlength="{size}" autocomplete="off"{flag}{more}>', hint, optional)

    def pick(name, says, now, choices, hint=""):
        now = (typed or {}).get(name, now)
        inside = "".join(f'<option value="{k}"{" selected" if k == now else ""}>{esc(v)}</option>' for k, v in choices.items())
        return label(name, says, f'<select name="{name}">{inside}</select>', hint)

    contacts = ""
    for role, title, needed in (("company", "Your electricity company", True), ("regulator", "Your regulator", False)):
        c = letters.contact(s, role) or {"name": "", "address": ""}
        tag = "" if needed else f' <em class="opt">{esc(t("optional"))}</em>'
        note = "Needed before a letter can be sent." if needed else "Only used if the company does not answer."
        contacts += (f'<div class="part"><h3>{esc(t(title))}{tag}</h3><p class="small">{esc(t(note))}</p>'
                     + box(role + "_name", "Name", c["name"], size=80)
                     + box(role + "_address", "Complaints email", c["address"], size=200, more=' type="email"') + "</div>")
    devices = "".join(f"""<li><strong>{esc(d['name'])}</strong> <span>{esc(t('Last heard {time}', time=letters.clock(d['last'], p.tz) + ', ' + look.day_name(p.req, record.local_day(d['last'], p.tz).isoformat())) if d['last'] else t('Not heard from yet'))}</span>
<button class="quiet" name="remove" value="{esc(d['id'])}" formnovalidate data-sure="{esc(t('Disconnect {name}? The hours it saved stay in your record. To use it again you need a new code.', name=d['name']))}">{esc(t('Disconnect'))}</button></li>""" for d in s.all(
        "select d.*, (select max(at) from events where device = d.id) last from devices d where removed is null order by created"))
    code = p.req.cookies.get("code", "")
    waiting = events.waiting_code(s, code)
    shown = (f"""<div class="code" role="status"><p>{esc(t('Type this on {name} before {time}:', name=waiting['name'], time=letters.clock(waiting['expires'], p.tz)))}</p>"""
             f"<strong>{esc(code)}</strong></div>") if waiting else ""
    host = p.req.headers.get("X-Forwarded-Host") or p.req.headers.get("Host") or ""
    phone = f'<p><code>{"https" if p.req.https else "http"}://{esc(host)}/phone</code></p>'
    said = SAID.get(p.req.query.get("said", ""))
    told = t("Not saved. Look at the box marked in red.") if wrong else t(said) if said else ""
    secret = label("mail_secret", "AgentMail signing secret", f'<input name="mail_secret" type="password" autocomplete="new-password" placeholder="'
                   f'{esc(t("Saved")) if s.get("mail_secret") else "whsec_"}"{" aria-invalid=true" if "mail_secret" in wrong else ""}>',
                   "Answers always reach your AgentMail inbox. To read them here too, make a webhook there and paste its signing secret.", True)
    secret = f'<details{" open" if "mail_secret" in wrong else ""}><summary>{esc(t("Show the answers here too"))}</summary>{secret}</details>'
    # The first button is what the Enter key presses, so it has to be Save.
    return look.page(p.req, t("Settings"), NAV, p.tabs() + f"""<section class="wide-page">{look.title(t('Settings'))}
<form id="settings" method="post" action="/home/settings" data-lost="{esc(t('Not saved. Check the internet, then press Save again.'))}">
<input type="hidden" name="key" value="{s.secret('form_key')}"><button class="enter" tabindex="-1" aria-hidden="true"></button><div class="cards settings">
<div id="devices"><h2>{esc(t('Connected devices'))}</h2><ul class="list">{devices or '<li>' + esc(t('Nothing yet')) + '</li>'}</ul>{shown}<div class="part">
{box("device", "Name for a new device", "", optional=True, size=40, more=f' placeholder="{esc(t("Kitchen phone"))}"')}
<button name="make" value="code" formnovalidate>{esc(t('Make a code'))}</button></div>
<p class="small">{esc(t('Open this address on the phone and type the code there. Use a socket that goes dead in a power cut.'))}</p>{phone}</div>
<div id="home"><h2>{esc(t('Your home'))}</h2>{pick("place", "Place", s.get("place"), {k: t(v) for k, v in rules.PLACES.items()})}
{pick("band", "Band, in Nigeria", s.get("band"), {b: b for b in BANDS}, "It is on your bill or prepaid receipt.")}
{box("owner", "Your name", s.get("owner"), "Needed before a letter can be sent.")}
<div class="part"><p class="small">{esc(t('The company finds you by one of these two numbers. No letter can go without one.'))}</p>
{box("account", "Account number", s.get("account"))}{box("meter", "Meter number", s.get("meter"))}</div>
{box("line", "Name of your line", s.get("line"), "Also called the feeder. Leave it empty if you do not know it.", True)}
{pick("lang", "Language for the spoken count", s.get("lang", "") or "en", words.LANGS, "Deepgram reads English and Spanish. For the others your browser reads it, if it has a voice." if p.gw.has("deepgram") else
      "Your browser reads it, if it has a voice for this language.")}</div>
<div id="contacts"><h2>{esc(t('Where letters go'))}</h2><p>{esc(t('Copy each address from the bill or the official website. Letters go nowhere else.'))}</p>{contacts}<div class="part">{secret}</div></div>
</div><div class="save"><button class="main">{esc(t('Save'))}</button><p id="told" role="status"{' class="bad"' if wrong else ''}>{esc(told)}</p></div></form></section>""",
                     400 if wrong else 200)


def save_settings(p, form):
    s, wrong = p.store, {}
    if form["place"] not in ZONES or form["band"] not in BANDS or form["lang"] not in words.LANGS:
        raise letters.NotAllowed("Choose from the lists.")
    secret = form["mail_secret"].strip()
    try:
        with s.write() as db:
            before = letters.who(s)
            for k in ("place", "band", "lang", "line", "owner", "account", "meter"):
                s.set(k, " ".join(form[k].split())[:100])
            s.set("tz", ZONES[form["place"]])
            letters.new_details(s, before)
            for role in ("company", "regulator"):
                name, address = form[role + "_name"].strip(), form[role + "_address"].strip()
                if address:
                    try:
                        letters.set_contact(s, role, name, address)
                    except letters.NotAllowed as e:
                        wrong[role + "_address"] = str(e)
                elif name:
                    wrong[role + "_address"] = "Type the email too, or clear the name."
                else:
                    db.execute("delete from contacts where role = ?", (role,))
            if secret.startswith("whsec_"):
                s.set("mail_secret", secret)
            elif secret:
                wrong["mail_secret"] = "The signing secret starts with whsec_."
            if wrong:
                raise letters.NotAllowed("Not saved.")  # and nothing else on the page is saved either
    except letters.NotAllowed:
        pass
    # These two work even when something else on the page is still wrong.
    if form.get("remove"):
        events.remove_device(s, form["remove"])
    if form.get("make"):
        code = events.new_code(s, form["device"].strip() or p.t("Phone"))
        p.req.cookie("code", code, seconds=events.CODE_LIFE)
        p.req.cookies["code"] = code
    return settings(p, form, wrong) if wrong else web.go("/home/settings?said=" + ("removed" if form.get("remove") else "saved"))


def post(p, path, form):
    s, gw = p.store, p.gw
    if path == "/home/answer":
        events.answer(s, int(form["event"]), form["choice"])
        chain.close_days(s)
        return web.go("/home")
    if path == "/home/evening":
        evening.run(s, None, gw, say=lambda *_: None)
        return web.go("/home?said=checked")
    if path == "/home/settings":
        return save_settings(p, form)
    found = LETTER.fullmatch(path)
    if found and found.group(2):
        n, act = int(found.group(1)), found.group(2)
        here = f"/home/letters/{n}"
        if act == "edit":
            letters.edit(s, n, form["subject"], form["body"])
            return web.go(here + "?said=saved")
        if act == "send":
            services.inbox(gw)  # find out that email is off before asking for a decision
            letters.approve(s, n, form["seal"], form.get("checked") == "1")
            letters.send(s, gw, n)
            return web.go(here + "?said=sent")
        if act == "again":
            letters.send(s, gw, n)
            return web.go(here + "?said=sent")
        if act == "unclear":
            letters.resolve_unclear(s, n, form["went"] == "1")
            return web.go(here)
        if act == "outcome":
            letters.set_outcome(s, n, form["outcome"])
            return web.go(here + "?said=saved")
        if act == "escalate":
            return web.go(f"/home/letters/{letters.escalate(s, n)}")
    return None


def make(store_of, gateway_of=Gateway):
    def app(req):
        store = store_of()
        try:
            p = Page(req, store, gateway_of(store))
            if req.method == "POST":
                form = req.form()
                if not web.same_site(req) or not hmac.compare_digest(form.get("key", "").encode(), store.secret("form_key").encode()):
                    return web.Reply("Open the page again and press the button there.", 403, "text/plain")
                try:
                    return post(p, req.path, form)
                except (letters.NotAllowed, events.Refused, Unavailable) as e:
                    return sorry(p, e)
                except (KeyError, ValueError, OverflowError):
                    return sorry(p, "Something was missing from the form.")
            pages = {"/home": today, "/home/record": record_page, "/home/letters": letters_page,
                     "/home/rules": rules_page, "/home/settings": settings}
            if req.path in pages:
                return pages[req.path](p)
            found = LETTER.fullmatch(req.path)
            if found and not found.group(2):
                claim = store.one("select * from claims where id = ?", int(found.group(1)))
                return letter_page(p, claim) if claim else None
            if req.path == "/home/evening.mp3" and store.get("evening.audio", ""):
                file = data_dir() / "audio" / "evening.mp3"
                return web.Reply(file.read_bytes(), 200, "audio/mpeg") if file.is_file() else None
            if req.path == "/home/record.json":
                return web.as_json([dict(r) for r in chain.pages(store)])
            return look.lost(req, NAV) if req.method == "GET" else None
        finally:
            store.close()
    return app
