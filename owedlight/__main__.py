"""Commands: home, door, showroom, evening, doctor."""

import argparse
import sys
from zoneinfo import ZoneInfo

from . import door, evening, services, showroom, web
from .gateway import WANTED, Gateway, Unavailable
from .store import Store, data_dir


def doctor(store):
    print("Python:", sys.version.split()[0])
    print("Time zone:", ZoneInfo(store.get("tz")))
    print("Data folder:", data_dir())
    print("Database:", "ok" if store.one("pragma quick_check")[0] == "ok" else "DAMAGED")
    gw = Gateway(store)
    try:
        found = gw.found()
    except (Unavailable, ValueError) as e:
        return print("Connectors: cannot be read.", e)
    for name in WANTED:
        if name not in found:
            print(f"{name}: not switched on for this Sprite")
            continue
        try:
            services.speak(gw, "Ready.") if name == "deepgram" else gw.prefix(name)
            print(f"{name}: working")
        except Unavailable as e:
            print(f"{name}: {e}")


def main():
    ask = argparse.ArgumentParser(prog="owedlight")
    ask.add_argument("what", choices=["home", "door", "showroom", "evening", "doctor"])
    ask.add_argument("--port", type=int, default=8080)
    args = ask.parse_args()
    if args.what == "showroom":
        web.run(showroom.make(), args.port, "Showroom")
    elif args.what == "door":
        web.run(door.make(Store), args.port, "Door")
    elif args.what == "home":
        from . import home
        web.run(home.make(Store), args.port, "Home")
    elif args.what == "evening":
        evening.run(Store())
    else:
        doctor(Store())


main()
