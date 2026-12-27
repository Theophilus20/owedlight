"""The part of the site that phones and laptops talk to.

It serves the phone page, and takes in three things: a pairing code, messages signed by a
paired device, and mail signed by AgentMail. It shows nothing from the record.
"""

import json

from . import events, letters, services, web
from .store import data_dir

PAGES = {"/phone": "phone.html", "/worker.js": "worker.js", "/phone.webmanifest": "phone.webmanifest"}
CLIPS = {"gone-en.mp3", "gone-es.mp3", "back-en.mp3", "back-es.mp3"}

TAKES = {*PAGES, "/pair", "/event", "/answer", "/leave", "/mail"}


def takes(path):
    return path in TAKES or path.startswith("/clip/")


def make(store_of):
    def app(req):
        if req.method in ("GET", "HEAD"):
            if req.path in PAGES:
                return web.static(PAGES[req.path], req)
            clip = req.path.removeprefix("/clip/")
            if clip in CLIPS and clip != req.path:
                file = data_dir() / "audio" / clip
                if file.is_file():
                    return web.Reply(file.read_bytes(), 200, "audio/mpeg", {"Cache-Control": "max-age=86400"})
            return None
        store = store_of()
        try:
            if req.path == "/mail":
                if not services.mail_is_genuine(store.get("mail_secret"), req.headers, req.body):
                    return web.as_json({"error": "Not signed."}, 401)
                letters.receive(store, json.loads(req.body))
                return web.Reply("", 204)
            if req.path == "/pair":
                try:
                    code = json.loads(req.body).get("code", "")
                except (ValueError, AttributeError, RecursionError):
                    raise events.Refused("Type the code from the Settings page.") from None
                return web.as_json(events.pair(store, code, address=web.sender(req)))
            device, sign = req.headers.get("X-Device") or "", req.headers.get("X-Sign") or ""
            if req.path == "/event":
                return web.as_json(events.accept(store, device, req.body, sign))
            if req.path == "/answer":
                events.signed_answer(store, device, req.body, sign)
                return web.as_json({"saved": 1})
            if req.path == "/leave":
                events.leave(store, device, req.body, sign)
                return web.as_json({"left": 1})
        except events.Refused as e:
            return web.as_json({"error": req.t(str(e))}, e.status)
        finally:
            store.close()
        return None
    return app
