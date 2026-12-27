"""The whole site: the sample house, the real test, the phone page and the owner's own pages."""

from . import door, home, showroom, signin
from .gateway import Gateway


def make(store_of, gateway_of=Gateway, owner="", unlocked=False):
    """`owner` is the private address that does the sign-in. `unlocked` is for a copy on your own computer."""
    public, phone, pages = showroom.make(), door.make(store_of), home.make(store_of, gateway_of)
    private = signin.guard(store_of, pages, lambda req: showroom.locked(req, owner))

    def app(req):
        if unlocked:
            req.mine = "open"
        elif req.cookies.get(signin.COOKIE):
            req.mine = "signed in"  # only changes a word in the menu; the pages themselves check
        if req.path == "/home" or req.path.startswith("/home/"):
            if unlocked:
                return pages(req)
            req.mine = ""
            return private(req)
        return phone(req) if door.takes(req.path) else public(req)
    return app
