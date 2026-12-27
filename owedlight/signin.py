"""How the owner gets to the pages under /home.

Fly.io does the sign-in. One address of the Sprite is private, and all it does is hand the owner a pass that
works once, for one minute. The site swaps the pass for a cookie. Only fingerprints of both are kept.
"""

import hashlib
import secrets
import time

from . import web

PASS, VISIT = 60, 30 * 86400
COOKIE = "home"


def _print(value):
    return hashlib.sha256(value.encode()).hexdigest()


def give(store, kind, seconds, now=None):
    now, value = int(now or time.time()), secrets.token_urlsafe(32)
    with store.write() as db:
        db.execute("delete from passes where expires <= ?", (now,))
        db.execute("insert into passes values (?, ?, ?)", (_print(value), kind, now + seconds))
    return value


def use(store, value, now=None):
    """A pass opens the door once."""
    return store.db.execute("delete from passes where hash = ? and kind = 'pass' and expires > ?",
                            (_print(value), int(now or time.time()))).rowcount == 1


def known(store, value, now=None):
    return bool(value) and store.one("select 1 from passes where hash = ? and kind = 'visit' and expires > ?",
                                     _print(value), int(now or time.time())) is not None


def forget(req):
    req.cookie(COOKIE, "", seconds=-1)


def front(store_of, site):
    """The private address. Whoever gets this far has signed in to Fly.io as the owner."""
    def app(req):
        if req.method != "GET":
            return None
        store = store_of()
        try:
            return web.go(f"{site.rstrip('/')}/home/in?pass={give(store, 'pass', PASS)}")
        finally:
            store.close()
    return app


def guard(store_of, pages, locked):
    """The owner's pages for a browser that has signed in, and `locked` for everyone else."""
    def app(req):
        store, value = store_of(), req.cookies.get(COOKIE, "")
        try:
            if req.path == "/home/in":
                if req.method == "GET" and use(store, req.query.get("pass", "")):
                    req.cookie(COOKIE, give(store, "visit", VISIT), seconds=VISIT)
                return web.go("/home")
            if not known(store, value):
                if value:
                    forget(req)
                return locked(req)
            if req.path == "/home/out" and req.method == "POST" and web.same_site(req):
                store.db.execute("delete from passes where hash = ?", (_print(value),))
                forget(req)
                return web.go("/home")
        finally:
            store.close()
        req.mine = "signed in"
        return pages(req)
    return app
