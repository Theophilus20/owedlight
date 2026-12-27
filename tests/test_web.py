"""The site, through real requests: the sample house, the real test, what a phone talks to, and the owner's pages."""

import html
import http.client
import json
import re
import socket
import time
from datetime import datetime
from urllib.parse import unquote, urlencode
from zoneinfo import ZoneInfo

import pytest
from fake_services import Fake

from owedlight import door, events, letters, showroom, signin, web, words
from owedlight import site as whole
from owedlight.gateway import Gateway
from owedlight.store import Store


class Visitor:
    def __init__(self, server, lang="en"):
        self.port, self.cookies, self.known_key = server.server_port, {"lang": lang}, None

    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        head = {"Cookie": "; ".join(f"{k}={v}" for k, v in self.cookies.items()), **headers}
        if isinstance(body, dict):
            body, head["Content-Type"] = urlencode(body), "application/x-www-form-urlencoded"
        c.request(method, path, body, head)
        r = c.getresponse()
        r.text = r.read().decode(errors="replace")
        for v in r.headers.get_all("Set-Cookie") or []:
            name, value = v.split(";")[0].split("=", 1)
            self.cookies[name] = value
        c.close()
        return r

    def get(self, path):
        return self.ask("GET", path)

    def post(self, path, **form):
        """Send a form the way a browser does, using the key from the page."""
        if self.key:
            form["key"] = self.key
        r = self.ask("POST", path, form, **{"Sec-Fetch-Site": "same-origin"})
        return self.get(r.headers["Location"]) if r.status == 303 else r

    @property
    def key(self):
        if self.known_key is None:
            found = re.search(r'name="key" value="(\w+)"', self.get("/home/settings").text)
            self.known_key = found.group(1) if found else ""
        return self.known_key


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("OWEDLIGHT_DATA", str(tmp_path))
    monkeypatch.setenv("OWEDLIGHT_GATEWAY", "http://127.0.0.1:0")  # fails at once
    return tmp_path


@pytest.fixture
def site(data):
    open_ones = []

    def start(app, lang="en"):
        server = web.in_background(app)
        open_ones.append(server)
        return Visitor(server, lang)
    yield start
    for s in open_ones:
        s.shutdown()
        s.server_close()


class Spy(dict):
    """Remembers which sentences a language did not have."""
    missing = None

    def get(self, k, default=None):
        if k not in self and re.search("[a-z]{2}", re.sub(r"\{\w+\}", "", k)):
            self.missing.add(k)
        return super().get(k, default)


@pytest.fixture
def spy(monkeypatch):
    spies = {code: Spy(book) for code, book in words.BOOK.items()}
    for s in spies.values():
        s.missing = set()
    monkeypatch.setattr(words, "BOOK", spies)
    return lambda: {code: s.missing for code, s in spies.items() if s.missing}


def short_week(store, dark_hours=11):
    """A paired phone and eight finished days, each with one long cut."""
    from conftest import Phone
    p = Phone(store)
    midnight = p.at(time.strftime("%Y-%m-%d", time.gmtime(time.time() + 3600)) + " 00:00")
    first = midnight - 8 * 86400
    p.make("start", first, 1)
    for d in range(8):
        off = p.make("off", first + d * 86400 + 6 * 3600, 0)
        p.make("on", off + dark_hours * 3600, 1)
    p.make("beat", max(midnight, int(time.time()) - 30), 1)
    p.send(int(time.time()))
    for e in store.all("select id from events where power = 0"):
        events.answer(store, e["id"], "cut")
    return p


# The door

def test_the_door_pairs_and_records_and_shows_nothing_else(site, data):
    store = Store()
    v = site(door.make(Store))
    code = events.new_code(store, "Kitchen")
    assert v.ask("POST", "/pair", json.dumps({"code": "AAAA-AAAA"})).status == 403
    got = json.loads(v.ask("POST", "/pair", json.dumps({"code": code})).text)
    now = int(time.time() * 1000)
    raw = json.dumps({"device": got["id"], "sent": now, "events": [{"seq": 1, "kind": "start", "power": 1, "at": now}]}).encode()
    signed = {"X-Device": got["id"], "X-Sign": events.signature(got["secret"], raw)}
    assert v.ask("POST", "/event", raw).status == 403
    assert v.ask("POST", "/event", raw.replace(b'"power": 1', b'"power": 0'), **signed).status == 403
    assert json.loads(v.ask("POST", "/event", raw, **signed).text)["saved"] == 1
    assert store.one("select count(*) from events")[0] == 1
    for path in ("/settings", "/record", "/letters", "/record.json", "/sweater", "/evening.mp3", "/clip/evening.mp3"):
        assert v.get(path).status == 404, path
    for path in ("/evening", "/settings", "/letters/1/send"):
        assert v.ask("POST", path, b"").status == 404, path
    assert "Owedlight" in v.get("/phone").text and v.get("/worker.js").headers["Content-Type"] == "text/javascript"
    store.close()


def test_the_door_refuses_junk(site, data):
    v = site(door.make(Store))
    for body in (b"", b"[]", b"null", b"\xff\xfe", b'{"code": 5}', b'{"code": null}', b"[" * 50_000):
        assert v.ask("POST", "/pair", body).status == 403, body
    for body in (b"", b"[]", b"\xff"):
        assert v.ask("POST", "/event", body, **{"X-Device": "x", "X-Sign": "é".encode().decode("latin-1")}).status == 403
    assert v.ask("POST", "/mail", b"{}").status == 401
    assert v.ask("POST", "/event", b"x" * (web.MAX_BODY + 1)).status == 413
    for path in ("/static/../store.py", "/static/..%2fstore.py", "/static/", "/static/nothing"):
        assert v.get(path).status == 404, path


# Your own pages

# What the browser sends from an untouched Settings page.
BLANK = {"place": "ng", "band": "A", "lang": "en", **dict.fromkeys(
    ("device", "owner", "line", "account", "meter", "company_name", "company_address", "regulator_name", "regulator_address", "mail_secret"), "")}


def test_a_letter_from_the_record_to_the_company(site, data):
    store, fake = Store(), Fake()
    v = site(whole.make(Store, lambda s: Gateway(s, fake.base + "/v1/gateway/list"), unlocked=True))
    assert "No phone is connected yet." in v.get("/home").text
    short_week(store)
    assert "The light is on." in v.get("/home").text
    assert "The evening check ran." in v.post("/home/evening").text
    assert "A letter is waiting for you" in v.get("/home").text
    page = v.get("/home/letters/1").text
    assert "There is no address for this letter yet." in page and "Send it to" not in page
    v.post("/home/settings", **{**BLANK, "company_name": "Company", "company_address": "care@company.example"})
    page = v.get("/home/letters/1").text
    assert "The company needs your name and your account or meter number" in page and "Send it to" not in page
    told = {**BLANK, "company_name": "Company", "company_address": "care@company.example", "owner": "Ada"}
    v.post("/home/settings", **told)
    assert letters.NO_NUMBER in v.get("/home/letters/1").text and "Send it to" not in v.get("/home/letters/1").text  # a name is not enough
    v.post("/home/settings", **{**told, "account": "7701"})
    assert "Thank you,\nAda\nAccount 7701" in letters.get(store, 1)["body"]
    assert "Every number in it matches your record." in v.get("/home/letters/1").text
    v.post("/home/letters/1/edit", subject="Supply hours", body=letters.get(store, 1)["body"])
    page = v.get("/home/letters/1").text
    seal = re.search(r'name="seal" value="(\w+)"', page).group(1)

    v.post("/home/letters/1/edit", subject="Supply hours", body=letters.get(store, 1)["body"] + "\nYou owe me 90000 naira.")
    assert "The letter changed after this page was opened" in v.post("/home/letters/1/send", seal=seal).text
    assert not fake.mail
    page = v.get("/home/letters/1").text
    assert "These are not in your record: 90000" in page
    seal = re.search(r'name="seal" value="(\w+)"', page).group(1)
    v.post("/home/letters/1/send", seal=seal)
    assert not fake.mail and letters.get(store, 1)["status"] == "draft"  # the box was not ticked
    after = v.post("/home/letters/1/send", seal=seal, checked="1").text
    assert after.index('class="tabs"') < after.index("The letter has been sent.") < after.index("<h1")  # under the menu, where it is read
    assert len(fake.mail) == 1 and "90000" in json.dumps(fake.mail[0])
    v.post("/home/letters/1/send", seal=seal, checked="1")
    v.post("/home/letters/1/again")
    assert len(fake.mail) == 1
    assert "Paid" in v.post("/home/letters/1/outcome", outcome="paid").text or "They paid" in v.get("/home/letters/1").text
    store.close()


def test_your_pages_refuse_forms_from_elsewhere(site, data):
    store = Store()
    short_week(store)
    v = site(whole.make(Store, unlocked=True))
    key = v.key
    good = {**BLANK, "make": "code", "key": key}
    assert v.ask("POST", "/home/settings", {**BLANK, "make": "code"}, **{"Sec-Fetch-Site": "same-origin"}).status == 403
    assert v.ask("POST", "/home/settings", {**good, "key": "é"}, **{"Sec-Fetch-Site": "same-origin"}).status == 403
    for head in ({"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}, {"Origin": "https://evil.example"}, {"Origin": "null"}):
        assert v.ask("POST", "/home/settings", good, **head).status == 403, head
    assert v.ask("POST", "/home/settings", good, Origin=f"http://127.0.0.1:{v.port}").status == 303
    assert store.one("select count(*) from pair_codes")[0] == 1
    store.close()


def test_your_answers_change_the_day(site, data):
    store = Store()
    p = short_week(store)
    now = int(time.time())
    p.say("off", now - 20, 0)
    v = site(whole.make(Store, unlocked=True))
    page = v.get("/home").text
    assert "The light is off." in page and "Someone unplugged it" in page
    v.post("/home/answer", event=p.event(), choice="unplugged")
    assert "Someone unplugged it" not in v.get("/home").text
    p.say("on", now - 10, 1)
    v.post("/home/answer", event=p.event(), choice="generator")
    assert "You said this is your own generator" in v.get("/home").text
    assert "That was not done." in v.post("/home/answer", event=p.event(), choice="cut").text
    assert "That was not done." in v.post("/home/answer", event="abc", choice="cut").text
    store.close()


def test_every_page_of_yours_in_every_language(site, data, spy):
    store, fake = Store(), Fake()
    p = short_week(store)
    letters.set_contact(store, "company", "<script>alert(1)</script>", "care@company.example")
    store.set("owner", '"><img src=x onerror=alert(1)>')
    store.set("line", "<b>line</b>")
    make = whole.make(Store, lambda s: Gateway(s, fake.base + "/v1/gateway/list"), unlocked=True)
    all_of_them = {code: site(make, code) for code in words.LANGS}
    en, es = all_of_them["en"], all_of_them["es"]
    es.post("/home/evening")
    letters.receive(store, {"event_type": "message.received", "event_id": "m1", "message": {
        "from": "care@company.example", "subject": "Re", "text": "<script>alert(2)</script>"}})
    p.say("off", int(time.time()) - 5, 0)
    es.post("/home/settings", **{**BLANK, "company_address": "care@company.example", "owner": store.get("owner"), "account": "<u>9</u>", "line": store.get("line"), "device": "<i>x</i>", "make": "code"})
    assert "&lt;i&gt;x&lt;/i&gt;" in es.get("/home/settings").text
    for place in ("ng", "gb", "ny"):
        store.set("place", place)
        for path in ("/home", "/home/record", "/home/letters", "/home/letters/1", "/home/rules", "/home/settings", "/about"):
            for code, v in all_of_them.items():
                r = v.get(path)
                assert r.status == 200 and f'<html lang="{code}"' in r.text, (code, path, r.text[:200])
                assert "<script>alert" not in r.text and "<img src=x" not in r.text and "<b>line" not in r.text and "<u>9" not in r.text
                assert not re.search(r"\{\w+\}", r.text), path
    es.post("/home/letters/1/edit", subject="", body="")
    for v in all_of_them.values():
        v.post("/home/settings", **{**BLANK, "company_name": "x", "regulator_address": "x", "mail_secret": "nope"})
    es.post("/home/letters/1/send", seal=re.search(r'name="seal" value="(\w+)"', es.get("/home/letters/1").text).group(1))
    for v in all_of_them.values():
        assert v.get("/home/letters/1").status == 200 and v.get("/home/nothing").status == 404
        assert v.post("/home/evening").status == 200
    assert re.search(r"tuviste \d+ horas( y \d+ minutos?)? de luz", es.get("/home").text) and "heures de courant" in all_of_them["fr"].get("/home").text
    assert letters.get(store, 1)["status"] == "sent"
    assert not spy()
    assert en.get("/home/letters/99").status == 404 and en.get("/home/letters/x").status == 404
    assert "There is no page here." in en.get("/home/sweater").text
    store.close()


def test_pages_are_squeezed_for_slow_data(site):
    import gzip
    v = site(showroom.make())
    c = http.client.HTTPConnection("127.0.0.1", v.port, timeout=10)
    c.request("GET", "/", headers={"Accept-Encoding": "gzip"})
    r = c.getresponse()
    raw = r.read()
    c.close()
    assert r.headers["Content-Encoding"] == "gzip" and b"</html>" in gzip.decompress(raw) and len(raw) < 30_000


def test_a_page_says_when_a_device_goes_quiet(site, data):
    store = Store()
    from conftest import Phone
    Phone(store).say("start", int(time.time()) - 4 * 3600, 1)
    assert "No word since" in site(whole.make(Store, unlocked=True)).get("/home").text
    store.close()


# The showroom

def play(v, hours):
    v.post("/again")
    v.post("/pull")
    v.post("/tell", choice="cut")
    return v.post("/back", hours=hours).text


def test_the_showroom_only_writes_when_the_week_is_short(site):
    v = site(showroom.make())
    assert "No letter this time." in play(v, 2)
    assert "No letter this time." in play(v, 5)
    assert "19.6 hours a day. This house pays for 20." in play(v, 9)
    v.post("/again")
    v.post("/pull")
    v.post("/tell", choice="unplugged")
    assert "No letter this time." in v.post("/back", hours=9).text


def test_the_showroom_letter_and_visitors_kept_apart(site):
    app = showroom.make()
    a, b = site(app), site(app)
    play(a, 9)
    page = a.get("/letter").text
    assert "19.6 hours a day" in page
    assert "Approve this letter" in a.post("/approve", seal="wrong").text
    assert "Approved." in a.post("/approve", seal=re.search(r'name="seal" value="(\w+)"', page).group(1)).text
    assert "Pull the plug" in b.get("/").text and "Read the letter" not in b.get("/").text
    assert b.ask("GET", "/letter").status == 303
    b.post("/back", hours=9)  # out of turn
    b.post("/tell", choice="cut")
    assert "Read the letter" not in b.get("/").text
    assert a.ask("POST", "/pull", {}, **{"Sec-Fetch-Site": "cross-site"}).status == 403


@pytest.mark.parametrize("trick", [c[0] for c in showroom.CHEATS])
def test_every_trick_fails(trick, data):
    held, said, values = showroom.cheat(trick)
    assert held and said.format(**values)


def test_the_showroom_in_every_language(site, spy):
    app = showroom.make()
    for v in [site(app, code) for code in words.LANGS]:
        pages = [v.get(p).text for p in ("/", "/live", "/rules", "/cheat", "/about", "/nothing")]
        pages += [v.post("/pull").text, v.post("/tell", choice="cut").text, v.post("/back", hours=9).text, v.get("/letter").text]
        pages.append(v.post("/approve", seal=re.search(r'name="seal" value="(\w+)"', pages[-1]).group(1)).text)
        pages += [play(v, 2)] + [v.post("/cheat", trick=c[0]).text for c in showroom.CHEATS]
        assert not any(re.search(r"\{\w+\}", p) for p in pages)
        assert all("<html" in p for p in pages)
    assert not spy()


class Charger:
    """A visitor's laptop, signing what it sees the way live.js does."""
    def __init__(self, v):
        self.v, self.seq = v, 0
        got = json.loads(self.post("/live/start", b"").text)
        self.id, self.secret = got["id"], got["secret"]

    def post(self, path, raw, **head):
        return self.v.ask("POST", path, raw, **{"Sec-Fetch-Site": "same-origin", **head})

    def sign(self, path, **value):
        raw = json.dumps({"device": self.id, **value}).encode()
        return self.post(path, raw, **{"X-Device": self.id, "X-Sign": events.signature(self.secret, raw)})

    def say(self, kind, power, ago=0):
        self.seq += 1
        now = int(time.time() * 1000)
        return self.sign("/live/event", sent=now, events=[{"seq": self.seq, "kind": kind, "power": power, "at": now - ago * 1000}])


def test_a_visitor_uses_their_own_charger(site):
    app = showroom.make()
    c, other = Charger(site(app)), Charger(site(app))
    assert c.say("start", 1, 60).status == 200
    c.say("off", 0, 40)
    got = json.loads(c.sign("/live/answer", seq=2, answer="cut").text)
    assert [e["kind"] for e in got["events"]] == ["off", "start"] and got["events"][0]["said"] == "cut"
    got = json.loads(c.say("on", 1, 10).text)
    assert abs(got["light"] - 20) <= 2 and abs(got["dark"] - 30) <= 2
    assert json.loads(other.say("start", 1).text)["dark"] == 0  # nobody sees another visitor's record
    raw = json.dumps({"device": c.id, "sent": 1, "events": []}).encode()
    assert c.post("/live/event", raw, **{"X-Device": c.id, "X-Sign": "0" * 64}).status == 403
    assert other.post("/live/event", raw, **{"X-Device": c.id, "X-Sign": events.signature(c.secret, raw)}).status == 403
    deep = b"[" * 50_000
    assert c.post("/live/event", deep, **{"X-Device": c.id, "X-Sign": events.signature(c.secret, deep)}).status == 403
    assert c.v.ask("POST", "/live/start", b"", **{"Sec-Fetch-Site": "cross-site"}).status == 403
    assert c.post("/live/nothing", b"").status == 404
    assert "Read the letter" not in c.v.get("/").text  # the sample house is not touched


def test_the_real_test_asks_first_and_stop_deletes(site):
    c = Charger(site(showroom.make()))
    page = c.v.get("/live").text
    shown = re.findall(r'<div data-when="(\w+)">', page)
    assert shown == ["asking"] and "Yes, watch my charger" in page and 'id="mine" hidden' in page
    assert c.say("start", 1).status == 200
    assert c.v.ask("POST", "/live/stop", b"", **{"Sec-Fetch-Site": "cross-site"}).status == 403
    assert c.post("/live/stop", b"").status == 204
    assert c.say("off", 0).status == 403  # the record and its key are gone
    script = (web.STATIC / "live.js").read_text(encoding="utf-8")
    looks = [script[:m.start()] for m in re.finditer(r"navigator\.getBattery\(\)", script)]
    assert len(looks) == 2, "it looks at the charger in two places"
    assert looks[0].rindex("async function carryOn") > looks[0].rindex("sessionStorage.setItem")  # a test that was already allowed
    assert looks[1].rindex('".agree")) button.addEventListener("click"') > looks[1].rindex("carryOn(old)")
    assert len(re.findall(r'class="main huge agree" disabled', page)) == 2  # it cannot be pressed before it works


def test_the_letter_opens_while_the_light_is_still_off(site):
    c = Charger(site(showroom.make()))
    c.say("start", 1, 60)
    got = json.loads(c.say("off", 0, 50).text)
    assert write(c).status == 409  # nobody has said it was a power cut
    c.sign("/live/answer", seq=2, answer="cut")
    began = datetime.fromtimestamp(got["events"][0]["at"], ZoneInfo("Africa/Lagos")).strftime("%H:%M:%S")
    page = write(c).text
    assert f"from {began}. It is still off." in page and "The light is still off." in page and "at this time:" in page
    c.say("beat", 0, 30)  # a report in the middle does not end it
    assert f"from {began}. It is still off." in write(c).text and " to " not in re.search(r"\n- (.*)", write(c).text).group(1)
    c.say("on", 1, 20)
    page = write(c).text
    assert "still off" not in page and f"{began} to " in page and "(30 s)" in page and "The light came back at" in page
    c.say("off", 0, 10)
    assert "still off" not in write(c).text  # the second one has no answer yet
    c.sign("/live/answer", seq=5, answer="unplugged")
    assert "still off" not in write(c).text
    c.sign("/live/answer", seq=5, answer="cut")  # changed their mind
    page = write(c).text
    assert "(30 s)" in page and "It is still off." in page and "at these times:" in page and "in all" not in page


def test_no_sample_can_reach_the_real_services(site, data, monkeypatch):
    fake = Fake()
    store = Store()
    v = site(whole.make(Store, lambda s: Gateway(s, fake.base + "/v1/gateway/list")))
    monkeypatch.setenv("OWEDLIGHT_GATEWAY", fake.listing)
    page = play(v, 9)
    v.post("/approve", seal=re.search(r'name="seal" value="(\w+)"', v.get("/letter").text).group(1))
    held = [v.post("/cheat", trick=name).text for name, *_ in showroom.CHEATS]
    assert "Read the letter" in page and "The sample house is not connected to any email service." in held[-1]
    assert all("It did not work." in p for p in held) and not fake.calls
    store.close()


# The sign-in

def test_only_the_owner_gets_in(site, data):
    store = Store()
    short_week(store)
    store.set("owner", "Ada Obi")
    v = site(whole.make(Store, owner="https://owner.example/"))
    for path in ("/home", "/home/record", "/home/letters", "/home/letters/1", "/home/settings", "/home/rules", "/home/record.json", "/home/evening.mp3", "/home/in"):
        r = v.ask("GET", path)
        assert "Ada Obi" not in r.text and "Hours" not in r.text and r.status == (200 if path == "/home" else 303 if path == "/home/in" else 401), path
    assert 'href="https://owner.example/"' in v.get("/home").text and "Sign in</a>" in v.get("/").text
    for path in ("/home/settings", "/home/evening", "/home/answer", "/home/letters/1/send", "/home/out"):
        assert v.ask("POST", path, b"key=1", **{"Sec-Fetch-Site": "same-origin"}).status == 401, path
    for old in ("/settings", "/record", "/letters", "/record.json", "/evening.mp3"):
        assert v.get(old).status == 404, old

    front = site(signin.front(Store, "https://site.example/"))
    there = front.get("/").headers["Location"]
    assert there.startswith("https://site.example/home/in?pass=")
    enter = there.removeprefix("https://site.example")
    assert v.ask("HEAD", enter).status == 303 and "home" not in v.cookies  # a link preview does not use it up
    assert v.get(enter).headers["Location"] == "/home" and v.cookies["home"]
    page = v.get("/home").text
    assert "The light is on." in page and "Sign out" in page and "My home</a>" in v.get("/").text
    assert 'value="Ada Obi"' in v.get("/home/settings").text
    kept = " ".join(r[0] for r in store.all("select hash from passes"))
    assert v.cookies["home"] not in kept and enter[-20:] not in kept

    other = site(whole.make(Store))
    assert other.get(enter).headers["Location"] == "/home" and "home" not in other.cookies  # it worked once
    late = signin.give(store, "pass", 60, now=time.time() - 61)
    assert other.get("/home/in?pass=" + late).status == 303 and "home" not in other.cookies
    visit = signin.give(store, "visit", 60)
    assert other.get("/home/in?pass=" + visit).status == 303 and "home" not in other.cookies  # one is not the other
    other.cookies["home"] = signin.give(store, "pass", 60)
    assert "These pages are private." in other.get("/home").text
    other.cookies["home"] = "\"x"
    assert "These pages are private." in other.get("/home").text

    assert v.ask("POST", "/home/out", b"", **{"Sec-Fetch-Site": "cross-site"}).status == 403
    mine = v.cookies["home"]
    v.ask("POST", "/home/out", b"", **{"Sec-Fetch-Site": "same-origin"})
    v.cookies["home"] = mine  # an old copy of the cookie is worth nothing
    assert "These pages are private." in v.get("/home").text
    store.close()


def test_the_sign_in_page_in_every_language(site, data, spy):
    app, store = whole.make(Store, owner="https://owner.example/"), Store()
    for code in words.LANGS:
        v = site(app, code)
        assert v.get("/home").status == 200 and v.get("/home/settings").status == 401
        v.cookies["home"] = signin.give(store, "visit", 60)
        assert "/home/out" in v.get("/home").text
    assert site(whole.make(Store)).get("/home").status == 200
    assert not spy()
    store.close()


def cut(c, off=50, on=20):
    c.say("start", 1, 60)
    c.say("off", 0, off)
    c.sign("/live/answer", seq=2, answer="cut")
    return json.loads(c.say("on", 1, on).text)


def write(c, **typed):
    return c.v.ask("POST", "/live/letter", urlencode(typed).encode(), **{"Sec-Fetch-Site": "same-origin"})


def test_the_letter_from_the_real_test(site):
    app = showroom.make()
    c, other = Charger(site(app)), Charger(site(app))
    assert write(c).status == 409  # nothing to write about yet
    got = cut(c)
    r = write(c)
    assert r.status == 200 and 'name="name"' in r.text and 'name="account"' in r.text and "No address yet" in r.text
    at = datetime.fromtimestamp(got["events"][1]["at"], ZoneInfo("Africa/Lagos"))
    assert at.strftime("%H:%M:%S to ") in r.text and "(30 s)" in r.text and "[your name]" in r.text
    assert "Sample" not in r.text and "The letter is ready" not in r.text  # it is not the sample house, and nothing was filled in
    bad = write(c, done=1, email="nope")
    assert "Type your name." in bad.text and "Type one of these two numbers." in bad.text and "does not look like one email" in bad.text
    good = write(c, done=1, name=" Ada\r\nBcc: x <b>Obi</b> ", meter="0412 77", line="Surulere 3", email="care@power.example")
    assert "The letter is ready." in good.text and "<b>Obi" not in good.text
    letter = html.unescape(re.search(r'<div class="text" lang="en">(.*?)</div>', good.text, re.S).group(1))
    assert "Ada Bcc: x <b>Obi</b>\nMeter 0412 77" in letter and "my line (Surulere 3)" in letter
    link = html.unescape(re.search(r'href="(mailto:[^"]+)"', good.text).group(1))
    assert link.startswith("mailto:care@power.example?subject=Power%20cut") and unquote(link.split("&body=")[1]).replace("\r\n", "\n") == letter
    assert "Ada" not in write(c).text  # what was typed is not kept
    assert write(other).status == 409  # nobody reads another visitor's record
    assert c.v.ask("POST", "/live/letter", b"", **{"Sec-Fetch-Site": "cross-site"}).status == 403
    c.post("/live/stop", b"")
    assert write(c).status == 403


def test_the_letter_uses_the_visitors_own_clock(site):
    c = Charger(site(showroom.make()))
    for sent, used in ((b'{"tz":"America/New_York"}', "America/New_York"), (b'{"tz":"Nowhere/Land"}', "Africa/Lagos"), (b'{"tz":"../../etc"}', "Africa/Lagos"),
                       (b'{"tz":7}', "Africa/Lagos"), (b"[" * 9000, "Africa/Lagos"), (b"", "Africa/Lagos")):
        got = json.loads(c.post("/live/start", sent).text)
        c.id, c.secret, c.seq = got["id"], got["secret"], 0
        at = cut(c)["events"][1]["at"]
        assert datetime.fromtimestamp(at, ZoneInfo(used)).strftime("%H:%M:%S to ") in write(c).text, sent[:30]


def test_a_real_test_survives_a_server_restart(site):
    """live.js keeps every line and says it all again to a server that has forgotten it."""
    c = Charger(site(showroom.make()))
    before = cut(c)
    again = Charger(site(showroom.make()))
    now = int(time.time() * 1000)
    lines = [{"seq": e["seq"], "kind": e["kind"], "power": int(e["kind"] != "off"), "at": e["at"] * 1000} for e in reversed(before["events"])]
    assert again.sign("/live/event", sent=now, events=lines).status == 200
    again.sign("/live/answer", seq=2, answer="cut")
    after = json.loads(again.sign("/live/event", sent=now, events=lines[-1:]).text)  # the last line twice changes nothing
    assert [e["kind"] for e in after["events"]] == ["on", "off", "start"] and abs(after["dark"] - before["dark"]) <= 1


def test_the_internet_is_checked_without_a_visitor(site):
    v = site(showroom.make())
    assert v.get("/live/ping").status == 204 and "room" not in v.cookies


def test_the_real_test_in_every_language(site, spy):
    app = showroom.make()
    for code in words.LANGS:
        c = Charger(site(app, code))
        pages = [write(c).text, c.v.get("/live").text]
        cut(c)
        pages += [write(c).text, write(c, done=1, email="x").text, write(c, done=1, name="A", meter="1", email="a@b.co").text]
        assert not any(re.search(r"\{\w+\}", p) for p in pages)
    assert not spy()


def test_answers_cannot_fill_the_memory(site, monkeypatch):
    monkeypatch.setattr(showroom, "LIVE_EVENTS", 4)
    c = Charger(site(showroom.make()))
    c.say("off", 0)
    assert [c.sign("/live/answer", seq=1, answer="cut").status for _ in range(6)] == [200, 200, 200, 200, 403, 403]


def test_looking_costs_nothing(site):
    v = site(showroom.make())
    for path in ("/", "/live", "/rules", "/cheat", "/letter"):
        assert not v.get(path).headers.get_all("Set-Cookie")
    head = v.ask("HEAD", "/")
    assert head.status == 200 and head.text == "" and v.ask("HEAD", "/nothing").status == 404
    r = v.ask("POST", "/wp-login.php", b"", **{"Sec-Fetch-Site": "same-origin"})
    assert r.status == 404 and "room" not in v.cookies
    v.post("/pull")
    assert v.cookies["room"] and "The light is off." in v.get("/").text
    assert "The light is off." not in Visitor(type("S", (), {"server_port": v.port})()).get("/").text
    assert v.post("/tell", choice="cut") and v.post("/back", hours="\u00b2").status == 200


class Knock:
    """A request from one address, with nothing else in it."""
    def __init__(self, who="", key=""):
        self.headers, self.cookies, self.given = {"X-Forwarded-For": who}, {"room": key}, ""

    def cookie(self, name, value, days):
        self.given = value


def test_the_showroom_forgets_old_visitors(monkeypatch):
    monkeypatch.setattr(showroom, "ROOMS", 6)
    monkeypatch.setattr(showroom, "EACH", 2)
    rooms, judge = showroom.Rooms(), Knock("9.9.9.9")
    rooms.open(judge)
    for _ in range(9):
        rooms.open(Knock("1.1.1.1, 5.5.5.5"))  # the last address is the one our own proxy saw
    assert len(rooms.rooms) == 3 and rooms.find(Knock("", judge.given))
    for i in range(9):
        rooms.open(Knock(f"7.7.7.{i}"))
    assert len(rooms.rooms) == 6 and not rooms.find(Knock("", judge.given))
    for room in rooms.rooms.values():
        room.used -= showroom.LIFE + 1
    assert rooms.find(Knock()) is None and not rooms.rooms


def test_copies_of_the_sample_house_are_separate():
    a, b = showroom.Room(), showroom.Room()
    a.pull()
    assert a.store.one("select count(*) from events")[0] == b.store.one("select count(*) from events")[0] + 1
    b.pull(), b.tell("cut"), b.back(9)
    assert b.claim() and not a.claim() and not showroom.Room().claim()


# Every site

def test_headers_and_switches(site):
    v = site(showroom.make())
    r = v.get("/")
    assert "default-src 'none'" in r.headers["Content-Security-Policy"] and r.headers["X-Content-Type-Options"] == "nosniff"
    assert not re.search(r"<[^>]+\sstyle=|<style|\son\w+=", r.text), "the policy would block this"
    for bad in ("https://evil.example", "//evil.example", "/\\evil.example", "/a?b", "javascript:1"):
        assert v.get("/set?" + urlencode({"lang": "es", "back": bad})).headers["Location"] == "/"
    assert v.get("/set?theme=dark&back=/rules").headers["Location"] == "/rules"
    assert 'data-theme="dark"' in v.get("/rules").text and 'lang="es"' in v.get("/rules").text
    assert "og:image" not in r.text  # no picture address for a host that is not a real one
    page = v.ask("GET", "/", Host="show.example").text
    assert 'content="https://show.example/static/card.png"' in page
    assert "og:image" not in v.ask("GET", "/", Host='a.b"><script>').text
    assert v.get("/set?lang=xx&theme=<b>&back=/").status == 303 and 'lang="es"' in v.get("/").text


def test_one_save_keeps_the_code_and_everything_typed(site, data):
    store = Store()
    v = site(whole.make(Store, unlocked=True))
    page = v.get("/home/settings").text
    assert page.count("<form") == 1 and page.count(">Save<") == 1 and page.count(">optional<") == 4
    assert store.one("select count(*) from contacts")[0] == 0

    filled = {**BLANK, "owner": "Ada", "band": "B", "company_name": "Company", "company_address": "care@company.example"}
    shown = re.compile(r"<strong>(\w{4}-\w{4})</strong>")
    page = v.post("/home/settings", **{**filled, "device": "Kitchen", "make": "code"}).text
    code = shown.search(page).group(1)  # making a code saved the rest too
    assert "Type this on Kitchen before" in page and 'value="Ada"' in page and store.get("band") == "B"
    page = v.post("/home/settings", **{**filled, "meter": "12"}).text
    assert "Saved." in page and shown.search(page).group(1) == code and store.get("meter") == "12"
    v.get("/home")
    assert shown.search(v.get("/home/settings").text).group(1) == code

    # A mistake saves nothing, says which box, and gives back what was typed.
    page = v.post("/home/settings", **{**filled, "owner": "Bo", "company_address": "care", "regulator_name": "R"}).text
    assert page.count('aria-invalid="true"') == 2 and "Not saved." in page and 'value="Bo"' in page and 'value="care"' in page
    assert store.get("owner") == "Ada" and letters.contact(store, "company")["address"] == "care@company.example"
    # A new code still works then, and the secret is never sent back.
    page = v.post("/home/settings", **{**filled, "mail_secret": "nope-7", "device": "Hall", "make": "code"}).text
    second = shown.search(page).group(1)
    assert second != code and "nope-7" not in page and store.get("mail_secret") == ""
    for wrong in ({"band": ""}, {"band": "AB"}, {"place": "x"}, {"lang": "yo"}):
        assert "That was not done." in v.post("/home/settings", **{**filled, **wrong}).text

    # Once typed, the code goes and the device is on the list.
    device = events.pair(store, second.lower())
    page = v.get("/home/settings").text
    assert not shown.search(page) and "<strong>Hall</strong>" in page
    page = v.post("/home/settings", **{**filled, "remove": device["id"]}).text
    assert "Disconnected. The hours it saved are still in your record." in page and "<strong>Hall</strong>" not in page
    # Empty boxes take the address away again.
    v.post("/home/settings", **BLANK)
    assert store.one("select count(*) from contacts")[0] == 0
    v.cookies["code"] = "<b>AAAA</b>"
    assert "<b>AAAA" not in v.get("/home/settings").text
    store.close()


def test_a_phone_disconnects_itself(site, data):
    store = Store()
    v = site(door.make(Store))
    got = events.pair(store, events.new_code(store, "Phone"))
    raw = json.dumps({"device": got["id"], "leave": True}).encode()
    signed = {"X-Device": got["id"], "X-Sign": events.signature(got["secret"], raw)}
    assert v.ask("POST", "/leave", raw).status == 403 and v.ask("POST", "/leave", raw, **{**signed, "X-Sign": "0" * 64}).status == 403
    other = json.dumps({"device": got["id"], "seq": 1, "answer": "cut"}).encode()  # another signed message is not a goodbye
    assert v.ask("POST", "/leave", other, **{"X-Device": got["id"], "X-Sign": events.signature(got["secret"], other)}).status == 403
    assert store.one("select removed from devices")[0] is None
    assert v.ask("POST", "/leave", raw, **signed).status == 200 and store.one("select removed from devices")[0]
    assert v.ask("POST", "/leave", raw, **signed).status == 403
    store.close()


def test_today_after_the_phone_is_disconnected(site, data, spy):
    store = Store()
    p = short_week(store)
    now = int(time.time())
    p.say("off", now - 20, 0)
    events.answer(store, p.event(), "cut")
    v = site(whole.make(Store, unlocked=True))
    assert "The light is off." in v.get("/home").text
    events.remove_device(store, p.id)
    for code in words.LANGS:
        assert site(whole.make(Store, unlocked=True), code).get("/home").status == 200
    page = v.get("/home").text
    assert "No phone is connected." in page and "The light is off." not in page and "Phone sent its last report at" in page
    assert "Connect a device" in page and "Today so far" in page and "data-out" not in page
    got = events.pair(store, events.new_code(store, "Hall"))
    page = v.get("/home").text
    assert "Hall is connected but not watching yet." in page and "The light is off." not in page
    raw = json.dumps({"device": got["id"], "sent": now * 1000, "events": [
        {"seq": 1, "kind": "start", "power": 1, "at": (now - 60) * 1000}]}).encode()
    events.accept(store, got["id"], raw, events.signature(got["secret"], raw), now=now)
    assert "The light is on." in v.get("/home").text  # the newer report of the lost phone does not win
    assert not spy()
    store.close()


def test_a_phone_that_has_not_started_yet(site, data):
    store = Store()
    v = site(whole.make(Store, unlocked=True))
    assert "No phone is connected yet." in v.get("/home").text
    events.pair(store, events.new_code(store, "Hall"))
    page = v.get("/home").text
    assert "Hall is connected but not watching yet." in page and "No phone is connected" not in page
    store.close()


def test_the_choice_between_the_sample_and_the_real_test(site, data):
    v = site(whole.make(Store, unlocked=True))
    first, real = v.get("/").text, v.get("/live").text
    assert '<a href="/" aria-current=page>Sample house</a><a href="/live">Real test</a></div>' in first
    assert '<a href="/">Sample house</a><a href="/live" aria-current=page>Real test</a></div>' in real
    v.post("/pull")
    assert 'class="pick"' not in v.get("/").text and 'class="path"' in v.get("/").text  # the steps take its place


def test_the_footer_links_to_every_page(site, data):
    for unlocked, last in ((False, "Sign in"), (True, "My home")):
        v = site(whole.make(Store, unlocked=unlocked))
        for path in ("/", "/about", "/nothing-here", "/home", "/home/nothing-here"):
            page = v.get(path).text
            foot, names = page[page.index("<footer>"):], [name for _, name in showroom.NAV[:-1]] + [last]
            assert foot.count("<li>") == len(names) + 2 and all(f">{name}</a>" in foot for name in names)
            assert all(f">{name}</a>" in page[page.index("<nav"):page.index("</nav>")] for name in names)
            assert foot.count('rel="noreferrer"') == 2 and "Counts the hours your house has no electricity" in foot


def test_odd_requests_get_a_plain_answer(site, data):
    mine = judges = phone_door = site(whole.make(Store, unlocked=True))
    for path in ("/home/letters/99999999999999999999999", "/home/letters/0", "/home/letters/1/send", "/home/letters/x"):
        assert mine.get(path).status == 404, path
    assert mine.post("/home/answer", event="9" * 40, choice="cut").status == 400
    many = "&".join(f"a{i}=1" for i in range(90))
    for v in (mine,):
        assert v.get("/?" + many).status == 400
        with socket.create_connection(("127.0.0.1", v.port), 5) as raw:
            raw.sendall(b"GET http://[ HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
            assert b" 400 " in raw.recv(40)
    assert judges.ask("POST", "/pull", many.encode(), **{"Sec-Fetch-Site": "same-origin"}).status == 303
    store = Store()
    got = events.pair(store, events.new_code(store, "Phone"))
    assert phone_door.ask("POST", "/event", b"{}", **{"X-Device": got["id"], "X-Sign": "\u00e9"}).status == 403
    store.close()


def test_a_cookie_only_travels_over_https(site):
    v = site(showroom.make())
    r = v.ask("POST", "/pull", b"", **{"Sec-Fetch-Site": "same-origin"})
    assert "Secure" not in r.headers["Set-Cookie"] and "Strict-Transport-Security" not in r.headers
    for head in ({"X-Forwarded-Proto": "https"}, {"Host": "owedlight-showroom-abc.sprites.app"}):
        r = site(showroom.make()).ask("POST", "/pull", b"", **{"Sec-Fetch-Site": "same-origin", **head})
        assert r.headers["Set-Cookie"].endswith("; Secure") and r.headers["Strict-Transport-Security"]
        assert "microphone=()" in r.headers["Permissions-Policy"]


def test_the_page_of_a_letter_whose_days_changed(site, data, spy):
    store = Store()
    p = short_week(store)
    v = site(whole.make(Store, unlocked=True))
    v.post("/home/evening")
    assert "Send it to" in v.get("/home/letters/1").text or "Add the address" in v.get("/home/letters/1").text
    letters.set_contact(store, "company", "Eko", "care@company.example")
    for r in store.all("select id from events where kind = 'off'"):
        v.post("/home/answer", event=r["id"], choice="unplugged")
    page = v.get("/home/letters/1").text
    assert "Your record changed after this letter was written" in page and "Send it to" not in page
    v.post("/home/evening")
    assert v.get("/home/letters/1").status == 404
    store.db.execute("insert into claims (rule, period, facts, to_role, subject, body, record, original, worded_by, status, sent_at, created)"
                     " values ('ng-band', 'x', '{}', 'company', 'S', 'B', 'r', 'S', 'template', 'sending', ?, 1)", (int(time.time()),))
    n = store.one("select max(id) from claims")[0]
    assert "It is being sent" in v.get(f"/home/letters/{n}").text and "Was it sent?" not in v.get(f"/home/letters/{n}").text
    store.db.execute("update claims set sent_at = sent_at - 300 where id = ?", (n,))
    assert "Was it sent?" in v.get(f"/home/letters/{n}").text
    v.post(f"/home/letters/{n}/unclear", went="0")
    assert store.one("select status from claims where id = ?", n)[0] == "draft"
    store.close()


def test_a_code_stops_showing_when_it_ends(data):
    store = Store()
    code = events.new_code(store, "Phone", now=1000)
    assert events.waiting_code(store, code, now=1599)["name"] == "Phone"
    assert events.waiting_code(store, code, now=1601) is None and events.waiting_code(store, "", now=1000) is None
    store.close()


def test_settings_shows_the_address_for_the_phone(site, data):
    v = site(whole.make(Store, unlocked=True))
    assert f"<code>http://127.0.0.1:{v.port}/phone</code>" in v.get("/home/settings").text
    assert "<code>https://mine.sprites.app/phone</code>" in v.ask("GET", "/home/settings", Host="mine.sprites.app").text
    assert "<b>" not in v.ask("GET", "/home/settings", Host="<b>.sprites.app").text


def test_files_are_kept_by_the_browser_until_one_changes(site):
    v = site(showroom.make())
    page = v.get("/live").text
    for name in ("app.css", "app.js", "first.js", "live.js", "stage.js"):
        assert web.file(name) in page
        r = v.get(web.file(name))
        assert r.status == 200 and "immutable" in r.headers["Cache-Control"] and r.text == (web.STATIC / name).read_text(encoding="utf-8")
    old = v.get("/static/0123456789ab/app.js")  # a page that was open while the site was updated
    assert old.status == 200 and old.headers["Cache-Control"] == "no-cache"
    for bad in (f"/static/{web.BUILD}/../web.py", f"/static/{web.BUILD}/../../store.py", f"/static/{web.BUILD}/none.js", "/static/xyz/app.js", "/static/../web.py",
                f"/static/{web.BUILD}/{web.BUILD}/../web.py", "/static/"):
        assert v.get(bad).status == 404, bad
