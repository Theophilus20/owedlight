"""Letters are built from the record, approved by the owner, and sent once.

The facts come from finished days. A model may reword a letter, but its version is thrown
away if any number, address or link in it was not in the original.
"""

import hashlib
import json
import re
import time
from collections import Counter
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import chain, gateway, record, rules, services

MONTHS = ("January February March April May June July August September October November December").split()
NUMBER = re.compile(r"\d+(?:[.,:/-]\d+)*")
WORDS = re.compile(r"\b(two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
                   r"seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|"
                   r"half|double|twice|percent|per cent)\b|%", re.I)
LINK = re.compile(r"https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.\w+", re.I)
END = "\n\nThank you,\n"
NO_NAME, NO_NUMBER = "[your name]", "[your account or meter number]"
MONEY = {"GBP": "£", "USD": "$"}
ON_ITS_WAY = 120  # seconds. A send that takes longer was cut off in the middle


class NotAllowed(Exception):
    """The letter cannot be changed or sent this way. The message is safe to show."""


def day_words(iso, year=True):
    d = date.fromisoformat(iso)
    return f"{d.day} {MONTHS[d.month - 1]}" + (f" {d.year}" if year else "")


def span_words(a, b):
    return f"{day_words(a, a[:4] != b[:4])} to {day_words(b)}"


def clock(at, tz):
    return datetime.fromtimestamp(at, ZoneInfo(tz)).strftime("%H:%M")


def num(x):
    return f"{x:g}"


def length_words(seconds):
    h, m = divmod(int(seconds) // 60, 60)
    return " ".join(p for p in (f"{h} h" if h else "", f"{m} min" if m or not h else "") if p)


def exact_words(seconds):
    h, m, s = seconds // 3600, seconds // 60 % 60, seconds % 60
    return " ".join(p for p in (f"{h} h" if h else "", f"{m} min" if m else "", f"{s} s" if s and not h else "") if p) or "0 s"


def still_off(store):
    """When the cut that is going on now began. None if the light is on, or nobody said it is a power cut."""
    row = store.one("select id, at from events where power = 0 and id > coalesce((select max(id) from events where power = 1), 0) order by id limit 1")
    said = row and store.one("select answer from answers where event_id = ? order by id desc limit 1", row["id"])
    return row["at"] if said and said["answer"] == "cut" else None


def times_letter(store, owner="", account="", meter="", line=""):
    """A letter with the start and end of every cut, to the second. None if the record has no cut."""
    tz, since = store.get("tz"), still_off(store)
    cuts = [c for c in record.cuts(record.timeline(store)) if since is None or c["to"] <= since]
    if not cuts and since is None:
        return None

    def at(moment):
        return datetime.fromtimestamp(moment, ZoneInfo(tz)).strftime("%H:%M:%S")

    def day(moment):
        return day_words(record.local_day(moment, tz).isoformat())
    listed = "\n".join(f"- {day(c['from'])}, {at(c['from'])} to {'' if day(c['to']) == day(c['from']) else day(c['to']) + ', '}{at(c['to'])}"
                       f" ({exact_words(c['to'] - c['from'])})" for c in cuts)
    if since is not None:
        listed += ("\n" if cuts else "") + f"- {day(since)}, from {at(since)}. It is still off."
    many = len(cuts) + (since is not None) > 1
    dates = sorted({record.local_day(c[k], tz) for c in cuts for k in ("from", "to")} | ({record.local_day(since, tz)} if since is not None else set()))
    total = f"\n\nThat is {exact_words(sum(c['to'] - c['from'] for c in cuts))} in all." if many and since is None else ""
    numbers = "\n".join(f"{name} {value}" for name, value in (("Account", account), ("Meter", meter)) if value)
    body = (f"Hello,\n\nMy home had no electricity at {'these times' if many else 'this time'}:\n\n{listed}{total}\n\n"
            f"A device in my home wrote down each time as it happened. Please send me the times you recorded for "
            f"{f'my line ({line})' if line else 'the line that supplies my home'} on the same {'dates' if len(dates) > 1 else 'date'}, "
            f"and tell me whether a payment is due.{END}{owner or NO_NAME}\n{numbers or NO_NUMBER}")
    first, last = dates[0].isoformat(), dates[-1].isoformat()
    return f"{'Power cuts' if many else 'Power cut'} at my home, {span_words(first, last) if first != last else day_words(first)}", body


def record_csv(store, first, last):
    """The table that goes with a letter: one line a day, and one line a cut."""
    tz, rows = store.get("tz"), ["date,hours_light,hours_dark,hours_not_confirmed,hours_not_watched,cuts"]
    for d, page in sorted(chain.latest(store).items()):
        if first <= d <= last:
            s = page["seconds"]
            listed = "; ".join(f"{clock(c['from'], tz)} to {clock(c['to'], tz) if c['to'] < page['end'] else '24:00'}"
                               for c in page["cuts"])
            rows.append(",".join([d] + [f"{s[k] / 3600:.2f}" for k in record.STATES] + [listed]))
    return "\r\n".join(rows) + "\r\n"


def _numbers(store):
    return "\n".join(f"{name} {store.get(key)}" for key, name in (("account", "Account"), ("meter", "Meter")) if store.get(key))


def who(store):
    """The end of a letter. The company cannot find a customer by name alone, so a number has to be there too."""
    return (store.get("owner") or NO_NAME) + "\n" + (_numbers(store) or NO_NUMBER)


def new_details(store, before):
    """Puts a changed name or number into letters that are still waiting. `before` is what who() said until now."""
    for c in store.all("select id, body, original from claims where status = 'draft'"):
        body, original = (c[k].replace(END + before, END + who(store), 1) for k in ("body", "original"))
        # A letter the owner has edited may have another ending. Only its empty places are filled.
        for empty, value in ((NO_NAME, store.get("owner")), (NO_NUMBER, _numbers(store))):
            body = body.replace(empty, value or empty)
        store.db.execute("update claims set body = ?, original = ? where id = ?", (body, original, c["id"]))


def _line_name(store):
    return f"my line ({store.get('line')})" if store.get("line") else "the line that supplies my home"


def compose(store, found):
    """Subject and text for one finding. Every number comes from `found`."""
    kind = rules.book()[found["rule"]]["kind"]
    tz = store.get("tz")
    if kind == "hours_per_day":
        span = span_words(found["first"], found["last"])
        body = (f"My home is on Band {found['band']}, which should have at least {num(found['promised'])} hours of "
                f"supply a day.\n\n"
                f"I kept a record from {span}. Over those {found['days']} days my home had at most "
                f"{num(found['average'])} hours a day on average. Hours I could not confirm are counted as supplied. "
                f"On {found['short_days']} of the {found['days']} days it had less than {num(found['promised'])} hours. "
                f"The start and end of each cut are in the attached table.\n\n"
                f"Please send me:\n"
                f"1. the hours you recorded for {_line_name(store)} on the same dates\n"
                f"2. whether this line is due compensation for these dates, and when it will be credited")
        if found["state"] == "full":
            body += (f"\n3. whether the line will be moved to a lower band, because it was short on each of the "
                     f"{found['days']} days")
        subject = f"Supply hours on my line, {span}"
    elif kind == "count_cuts":
        listed = "\n".join(f"- {day_words(record.local_day(a, tz).isoformat())}, from {clock(a, tz)}, "
                           f"for {length_words(b - a)}" for a, b in found["cuts"])
        amount = MONEY[found["currency"]] + num(found["amount"])
        body = (f"My home has lost power {found['have']} times since {day_words(found['first'])}, for at least "
                f"3 hours each time:\n\n{listed}\n\n"
                f"I would like to claim the {amount} payment for more than 4 power cuts in a year. "
                f"The full record is attached.\n\n"
                f"Please tell me whether you accept the claim. If you do not, please send me your own record of "
                f"these cuts.")
        subject = f"Claim for {found['have']} power cuts since {day_words(found['first'])}"
    else:
        a, b = found["cuts"][0]
        start = f"{clock(a, tz)} on {day_words(record.local_day(a, tz).isoformat())}"
        end = f"{clock(b, tz)} on {day_words(record.local_day(b, tz).isoformat())}"
        amount = MONEY[found["currency"]] + num(found["amount"])
        body = f"My home had no power from {start} to {end}. That is {length_words(b - a)}.\n\n"
        if found["amount"]:
            body += f"From your published rules I expected about {amount}. "
        body += "I have not received a payment. Please tell me whether one is due, how much it is and when it will come."
        if found.get("list_by"):
            body += "\n\nSome food was spoiled. My list is below.\n\n[your list, or delete this part]"
        body += "\n\nMy record of the cut is attached."
        subject = f"Power cut from {day_words(record.local_day(a, tz).isoformat())}"
    return subject, f"Hello,\n\n{body}{END}{who(store)}"


def _tokens(text):
    return [t.rstrip(".,:/-") for t in NUMBER.findall(text)]


def _extra(pattern, text, original):
    """Matches in `text` beyond those in `original`. Repeats count, so a number cannot be reused elsewhere."""
    left = Counter(m.group(0).lower() for m in pattern.finditer(text))
    left -= Counter(m.group(0).lower() for m in pattern.finditer(original))
    return sorted(left)


def strange(text, original):
    """Numbers, number words, links and addresses in `text` that `original` does not have."""
    return (sorted(Counter(_tokens(text)) - Counter(_tokens(original)))
            + _extra(WORDS, text, original) + _extra(LINK, text, original))


def keeps_the_facts(text, original):
    """The same numbers in the same order, nothing added, and about the same length."""
    return (_tokens(text) == _tokens(original) and not strange(text, original)
            and 0.5 < len(text) / len(original) < 1.6)


def seal(to, subject, body, table):
    return hashlib.sha256(chain.canonical([to, subject, body, table]).encode()).hexdigest()


def period_of(found):
    """One letter for one stretch of days, however often the check runs."""
    return f"{found.get('first', '')}..{found.get('last', '')}"


def _earlier(store, found):
    """The last letter about the same thing. Each long cut is a claim of its own, so there it is the letter about that cut."""
    before = store.all("select * from claims where rule = ? and to_role = 'company' order by id desc", found["rule"])
    if rules.book()[found["rule"]]["kind"] == "long_cut":
        a, b = found["cuts"][0]
        before = [c for c in before if any(x < b and a < y for x, y in json.loads(c["facts"])["cuts"])]
    return before[0] if before else None


def stale(store, claim):
    """True if a late answer or a new band changed the days this letter is about."""
    if claim["to_role"] != "company":
        return False
    facts = json.loads(claim["facts"])
    return (record_csv(store, facts["first"], facts["last"]) != claim["record"]
            or facts.get("band", store.get("band")) != store.get("band"))


def withdraw(store, now=None):
    """Take back waiting letters that the record no longer supports. Runs after every finding had its chance to update them."""
    for c in store.all("select * from claims where status = 'draft'"):
        if not stale(store, c):
            continue
        if c["worded_by"] == "owner":
            store.db.execute("update claims set error = ? where id = ?", ("Your record no longer shows this shortfall.", c["id"]))
        else:
            store.db.execute("delete from claims where id = ? and status = 'draft' and worded_by != 'owner'", (c["id"],))
            store.note("A waiting letter was removed, because the record no longer shows the shortfall.", now)


def draft(store, found, gw=None, now=None):
    """Write a letter for a finding, unless one is already under way."""
    now = int(now or time.time())
    if found["state"] not in ("ask", "full", "claim", "auto"):
        return None
    if found["state"] == "auto" and found["cuts"][0][1] >= record.covered_until(store):
        return None  # the power is still out
    facts, table = chain.canonical(found), record_csv(store, found["first"], found["last"])
    subject, original = compose(store, found)
    old = _earlier(store, found)
    if old is not None and old["status"] != "draft":
        if old["status"] != "sent" or json.loads(old["facts"])["last"] >= found["first"]:
            return None  # approved and waiting, or these days were already claimed
        old = None
    if old is not None and old["worded_by"] == "owner":
        if stale(store, old):  # the owner's words stay, and are checked against the days as they are now
            store.db.execute("update claims set period = ?, facts = ?, record = ?, original = ?, error = null where id = ? and status = 'draft'",
                             (period_of(found), facts, table, f"{subject}\n{original}", old["id"]))
        return None
    if old is not None and (old["facts"], old["record"], old["original"]) == (facts, table, f"{subject}\n{original}"):
        return old["id"]
    body, by = original, "template"
    if gw is not None and gw.has("openrouter"):
        try:
            # The name and the customer number are not sent to the model. They are put back here.
            text = services.reword(gw, original.partition(END)[0]) + END + who(store)
            if keeps_the_facts(text, original):
                body, by = text, "model"
            else:
                store.note("A reworded letter changed a fact, so the plain one was kept.", now)
        except gateway.Unavailable as e:
            store.note(f"Rewording skipped: {e}", now)
    values = (period_of(found), facts, subject, body, table, f"{subject}\n{original}", by, now)
    if old is not None:
        store.db.execute("update claims set period = ?, facts = ?, subject = ?, body = ?, record = ?, original = ?,"
                         " worded_by = ?, created = ? where id = ? and status = 'draft' and worded_by != 'owner'", (*values, old["id"]))
        return old["id"]
    cur = store.db.execute("insert or ignore into claims (period, facts, subject, body, record, original, worded_by,"
                           " created, rule, to_role) values (?, ?, ?, ?, ?, ?, ?, ?, ?, 'company')",
                           (*values, found["rule"]))
    return cur.lastrowid if cur.rowcount else None


def get(store, claim_id):
    row = store.one("select * from claims where id = ?", int(claim_id))
    if row is None:
        raise NotAllowed("There is no such letter.")
    return row


def edit(store, claim_id, subject, body):
    claim = get(store, claim_id)
    subject, body = " ".join(subject.split())[:200], body.replace("\r\n", "\n").strip()[:6000]
    if not subject or not body:
        raise NotAllowed("The letter needs a subject and some text.")
    done = store.db.execute(
        "update claims set subject = ?, body = ?, worded_by = 'owner', status = 'draft', approved_hash = null,"
        " approved_at = null where id = ? and status in ('draft', 'approved')", (subject, body, claim["id"]))
    if not done.rowcount:
        raise NotAllowed("This letter has already gone, so it cannot be changed.")


def to_check(store, claim):
    """Things in the letter that the record does not back up, for the owner to look at."""
    return strange(claim["subject"] + "\n" + claim["body"], claim["original"])


def contact(store, role):
    return store.one("select * from contacts where role = ?", role)


def good_address(address):
    return bool(re.fullmatch(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[A-Za-z]{2,}", address)) and len(address) <= 200


def set_contact(store, role, name, address):
    if role not in ("company", "regulator"):
        raise NotAllowed("Unknown kind of contact.")
    address = address.strip()
    if not good_address(address):
        raise NotAllowed("That does not look like one email address.")
    store.db.execute("insert into contacts values (?, ?, ?) on conflict (role) do update set name = excluded.name,"
                     " address = excluded.address", (role, " ".join(name.split())[:80] or address, address))


def approve(store, claim_id, shown, checked=False, now=None):
    """The owner says yes to exactly what was on the page. `shown` is the seal of that text."""
    claim = get(store, claim_id)
    who = contact(store, claim["to_role"])
    if claim["status"] != "draft":
        raise NotAllowed("This letter is not waiting for approval.")
    if who is None:
        raise NotAllowed("Add the address on the Settings page first.")
    if stale(store, claim):
        raise NotAllowed("Your record changed after this letter was written. Run the 9 pm check, then read it again.")
    if "[your" in claim["body"]:
        raise NotAllowed("Fill in the parts in square brackets first.")
    now_seal = seal(who["address"], claim["subject"], claim["body"], claim["record"])
    if shown != now_seal:
        raise NotAllowed("The letter changed after this page was opened. Read it again.")
    odd = to_check(store, claim)
    if odd and not checked:
        raise NotAllowed("These are not in your record: " + ", ".join(odd) + ". Tick the box if they are right.")
    done = store.db.execute("update claims set status = 'approved', approved_hash = ?, approved_at = ?, error = null"
                            " where id = ? and status = 'draft'", (now_seal, int(now or time.time()), claim["id"]))
    if not done.rowcount:
        raise NotAllowed("This letter is not waiting for approval.")


def send(store, gw, claim_id, now=None):
    """Send an approved letter once. If anything about it changed, it does not go."""
    now = int(now or time.time())
    claim = get(store, claim_id)
    if claim["status"] != "approved":
        raise NotAllowed("Only an approved letter can be sent.")
    who = contact(store, claim["to_role"])
    if who is None or stale(store, claim) or seal(who["address"], claim["subject"], claim["body"], claim["record"]) != claim["approved_hash"]:
        store.db.execute("update claims set status = 'draft', approved_hash = null where id = ? and status = 'approved'",
                         (claim["id"],))
        raise NotAllowed("Something changed after you approved it. Read it and approve it again.")
    services.inbox(gw)  # fails here, before anything is marked, if email is not set up
    took = store.db.execute("update claims set status = 'sending', sent_to = ?, sent_at = ? where id = ? and status = 'approved'",
                            (who["address"], now, claim["id"]))
    if not took.rowcount:
        raise NotAllowed("This letter is already being sent.")
    try:
        message, thread = services.send_mail(gw, who["address"], claim["subject"], claim["body"], claim["record"])
    except Exception as e:
        # Whatever broke, it may or may not have gone. Never try again by itself.
        said = str(e) if isinstance(e, gateway.Unavailable) else "The answer from AgentMail could not be read."
        store.db.execute("update claims set status = 'unclear', sent_at = null, error = ? where id = ?", (said, claim["id"]))
        raise gateway.Unavailable(said) from e
    remind = _remind(store, now)
    store.db.execute("update claims set status = 'sent', sent_at = ?, message_id = ?, thread_id = ?, remind_on = ?"
                     " where id = ?", (now, message, thread, remind, claim["id"]))


def _remind(store, now):
    return (record.local_day(now, store.get("tz")) + timedelta(days=int(store.get("remind_days", "") or 21))).isoformat()


def cut_off(claim, now):
    """Nobody knows whether this letter went: the service gave no clear answer, or the program stopped in the middle."""
    return claim["status"] == "unclear" or (claim["status"] == "sending" and now - (claim["sent_at"] or 0) > ON_ITS_WAY)


def resolve_unclear(store, claim_id, went, now=None):
    """After an unclear send, the owner looks in the inbox and says what happened."""
    now, claim = int(now or time.time()), get(store, claim_id)
    done = cut_off(claim, now) and store.db.execute(
        "update claims set status = ?, sent_at = ?, remind_on = ?, approved_hash = null, error = null where id = ? and status = ?",
        ("sent" if went else "draft", now if went else None, _remind(store, now) if went else None, claim["id"], claim["status"])).rowcount
    if not done:
        raise NotAllowed("This letter is not in that state.")


def mail(store):
    """Every letter and every answer as plain text, without the owner's name and numbers, which come after the thanks."""
    out = {f"letter-{c['id']}": f"{c['subject']}\n{c['body'].split(END)[0]}" for c in store.all("select * from claims order by id desc")}
    return {**{f"answer-{r['id']}": f"{r['subject']}\n{r['body'][:4000]}" for r in store.all("select * from replies order by id desc")}, **out}


def find(store, gw, question):
    """Letters and answers with every word asked for, then the ones Pinecone calls closest in meaning."""
    everything, asked = mail(store), question.casefold().split()
    exact = [i for i, text in everything.items() if all(w in text.casefold() for w in asked)]
    if not gw.has("pinecone"):
        return exact, [], ""
    try:
        services.learn(gw, everything)
        return exact, [i for i in services.nearest(gw, question) if i in everything and i not in exact], ""
    except gateway.Unavailable as e:
        return exact, [], str(e)


def receive(store, event, now=None):
    """Save a reply. Its text is kept to be read by a person and is never acted on."""
    if not str(event.get("event_type", "")).startswith("message.received"):
        return False
    msg = event.get("message") or {}
    text = str(msg.get("extracted_text") or msg.get("text") or msg.get("preview") or "")[:20000]
    claim = store.one("select id from claims where thread_id = ? and thread_id != ''", str(msg.get("thread_id") or ""))
    sender = msg.get("from") or msg.get("from_") or ""
    done = store.db.execute(
        "insert or ignore into replies (event_id, claim_id, sender, subject, body, at) values (?, ?, ?, ?, ?, ?)",
        (str(event.get("event_id") or msg.get("message_id") or "")[:200], claim["id"] if claim else None,
         str(sender)[:200], str(msg.get("subject") or "")[:300], text, int(now or time.time())))
    return bool(done.rowcount)


OUTCOMES = ("paid", "refused", "waiting")


def set_outcome(store, claim_id, outcome, now=None):
    claim = get(store, claim_id)
    if claim["status"] != "sent" or outcome not in OUTCOMES:
        raise NotAllowed("That does not fit this letter.")
    store.db.execute("update claims set outcome = ? where id = ?", (outcome, claim["id"]))


def escalate(store, claim_id, now=None):
    """A letter to the regulator about a letter the company refused or did not answer."""
    claim = get(store, claim_id)
    now = int(now or time.time())
    if claim["to_role"] != "company" or claim["status"] != "sent" or claim["outcome"] == "paid":
        raise NotAllowed("There is nothing to take further here.")
    today = record.local_day(now, store.get("tz")).isoformat()
    if claim["outcome"] != "refused" and today < (claim["remind_on"] or today):
        raise NotAllowed(f"Wait until {day_words(claim['remind_on'])}, or mark the letter as refused.")
    company = contact(store, "company")
    name = company["name"] if company else "the company"
    sent = day_words(record.local_day(claim["sent_at"], store.get("tz")).isoformat())
    what = "The company refused." if claim["outcome"] == "refused" else "I have had no answer that settles it."
    body = (f"Hello,\n\nI wrote to {name} on {sent} about my electricity supply. {what}\n\n"
            f"Please look into it. My letter is copied below, and my record is attached.{END}{who(store)}"
            f"\n\nMy letter of {sent}\n\n{claim['body']}")
    subject = f"Complaint about {name}: {claim['subject']}"
    cur = store.db.execute("insert or ignore into claims (rule, period, facts, to_role, subject, body, record, original,"
                           " worded_by, created) values (?, ?, ?, 'regulator', ?, ?, ?, ?, 'template', ?)",
                           (claim["rule"], claim["period"], claim["facts"], subject, body, claim["record"],
                            f"{subject}\n{body}", now))
    if not cur.rowcount:
        raise NotAllowed("There is already a letter to the regulator about this.")
    return cur.lastrowid
