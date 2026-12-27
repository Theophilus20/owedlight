"""Five languages: nothing missing, nothing left over, and every number in its place."""

import ast
import json
import re
from pathlib import Path

import pytest

from owedlight import evening, words

HOME = Path(words.__file__).parent.parent
OTHERS = [code for code in words.LANGS if code != "en"]


def marks(text):
    return sorted(re.findall(r"\{\w+\}", text))


@pytest.mark.parametrize("code", OTHERS)
def test_a_language_is_whole(code):
    book = words.BOOK[code]
    assert set(book) == set(words.BOOK["es"]) and all(book.values())
    for english, said in book.items():
        assert marks(english) == marks(said), english
        assert "<" not in said and "&" not in said, said
    assert len(words.MONTHS[code].split()) == 12


def test_no_sentence_is_left_over():
    used = set()
    for file in HOME.rglob("*.py"):
        used |= {n.value for n in ast.walk(ast.parse(file.read_text(encoding="utf-8"))) if isinstance(n, ast.Constant)}

    def look(x):
        for y in x.values() if isinstance(x, dict) else x if isinstance(x, list) else ():
            look(y)
        if isinstance(x, str):
            used.add(x)
    for file in HOME.glob("rules/*.json"):
        look(json.loads(file.read_text(encoding="utf-8")))
    assert not set(words.BOOK["es"]) - used


def test_the_phone_page_has_every_language():
    text = (HOME / "static" / "phone-words.js").read_text(encoding="utf-8")
    found = {code: dict(re.findall(r'(\w+): "([^"]*)"', part)) for code, part in re.findall(r"^  (\w\w): \{(.*?)^  \},", text, re.S | re.M)}
    assert set(found) == set(words.LANGS)
    for code, said in found.items():
        assert said["name"] == words.LANGS[code] and set(said) == set(found["en"])
        assert all(marks(said[k]) == marks(found["en"][k]) for k in said), code


def test_a_length_of_time():
    assert words.length("en", 3600) == "1 hour" and words.length("en", 7260) == "2 hours and 1 minute"
    assert words.length("en", 0) == "no time" and words.length("fr", 5400) == "1 heure et 30 minutes"
    assert words.length("sw", 5400) == "saa 1 na dakika 30"


def test_the_language_a_browser_asks_for():
    assert words.choose("yo-NG,yo;q=0.9,en;q=0.8") == "en" and words.choose("de-DE,pt-BR;q=0.7") == "pt"
    for odd in (None, "", "xx", ";;,,", "zh-CN"):
        assert words.choose(odd) == "en"


@pytest.mark.parametrize("code", OTHERS)
def test_the_evening_count_is_said_in_full(code, store, phone):
    off = phone.at("2026-12-26 06:00")
    phone.make("start", off - 86400, 1), phone.make("off", off, 0), phone.make("on", off + 4 * 3600, 1)
    now = phone.at("2026-12-26 21:00")
    phone.make("beat", now, 1)
    phone.send(now)
    said, plain = evening.summary(store, now, code), evening.summary(store, now)
    assert said != plain and "{" not in said and "4" in said and "20" in said
