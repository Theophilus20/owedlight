"""python -m owedlight          the whole site
python -m owedlight --mine   the same on your own computer, without a sign-in
python -m owedlight evening  the 9 pm count
python -m owedlight doctor   says what works"""

import argparse
import os
import sys
from zoneinfo import ZoneInfo

from . import evening, services, signin, site, web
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
    ask.add_argument("what", nargs="?", default="site", choices=["site", "evening", "doctor"])
    ask.add_argument("--port", type=int, default=8080)
    ask.add_argument("--owner-port", type=int, help="the private address, which only does the sign-in")
    ask.add_argument("--mine", action="store_true", help="for your own computer: no sign-in, and no other computer can open it")
    args = ask.parse_args()
    if args.what == "evening":
        evening.run(Store())
    elif args.what == "doctor":
        doctor(Store())
    elif args.mine:
        web.run(site.make(Store, unlocked=True), args.port, "127.0.0.1")
    else:
        here, owner = os.environ.get("OWEDLIGHT_SITE", ""), os.environ.get("OWEDLIGHT_OWNER", "")
        web.run(site.make(Store, owner=owner), args.port,
                also=(signin.front(Store, here), args.owner_port) if args.owner_port and here else None)


main()
