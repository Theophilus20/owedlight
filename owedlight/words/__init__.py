"""Every language the pages speak. The English sentence is the key to all the others."""

import json
from pathlib import Path

LANGS = {"en": "English", "es": "Español", "fr": "Français", "pt": "Português", "sw": "Kiswahili"}
BOOK = {code: json.loads((Path(__file__).parent / f"{code}.json").read_text(encoding="utf-8"))
        for code in LANGS if (Path(__file__).parent / f"{code}.json").exists()}
COMMA = {"es", "fr", "pt"}  # 19,6 and not 19.6
MONTHS = {
    "en": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec",
    "es": "ene feb mar abr may jun jul ago sep oct nov dic",
    "fr": "janv. févr. mars avr. mai juin juil. août sept. oct. nov. déc.",
    "pt": "jan. fev. mar. abr. mai. jun. jul. ago. set. out. nov. dez.",
    "sw": "Jan Feb Mac Apr Mei Jun Jul Ago Sep Okt Nov Des",
}
# One hour, more hours, one minute, more minutes, the word between them, and no time at all.
TIME = {
    "en": ("{n} hour", "{n} hours", "{n} minute", "{n} minutes", " and ", "no time"),
    "es": ("{n} hora", "{n} horas", "{n} minuto", "{n} minutos", " y ", "nada"),
    "fr": ("{n} heure", "{n} heures", "{n} minute", "{n} minutes", " et ", "zéro minute"),
    "pt": ("{n} hora", "{n} horas", "{n} minuto", "{n} minutos", " e ", "zero minutos"),
    "sw": ("saa {n}", "saa {n}", "dakika {n}", "dakika {n}", " na ", "dakika 0"),
}


def say(lang, text, **values):
    text = BOOK[lang].get(text, text) if lang in BOOK else text
    return text.format(**values) if values else text


def choose(asked):
    """The first language a browser asks for that is here."""
    for part in (asked or "").lower().split(","):
        code = part.split(";")[0].strip().split("-")[0]
        if code in LANGS:
            return code
    return "en"


def number(lang, text):
    return text.replace(".", ",") if lang in COMMA else text


def length(lang, seconds):
    """14 hours and 20 minutes, said the way a person would."""
    h, m = divmod(round(seconds / 60), 60)
    one_h, more_h, one_m, more_m, between, none = TIME[lang]
    parts = [(one_h if h == 1 else more_h).format(n=h)] * bool(h) + [(one_m if m == 1 else more_m).format(n=m)] * bool(m)
    return between.join(parts) or none
