"""A small web server on Python's standard library: routes, forms, cookies and safe headers."""

import gzip
import hashlib
import html
import json
import mimetypes
import re
import threading
import traceback
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import words

STATIC = Path(__file__).parent / "static"
MAX_BODY = 200_000
FONTS = "https://fonts.googleapis.com", "https://fonts.gstatic.com"
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self' " + FONTS[0] + "; font-src " + FONTS[1] +
          "; img-src 'self' data:; media-src 'self' blob:; connect-src 'self' " + " ".join(FONTS) +
          "; manifest-src 'self'; worker-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")


def esc(value):
    return html.escape(str(value), quote=True)


class Request:
    def __init__(self, handler, method, body):
        parts = urlsplit(handler.path)
        self.method, self.path, self.body, self.headers = method, parts.path, body, handler.headers
        self.query = {k: v[-1] for k, v in parse_qs(parts.query, max_num_fields=30).items()}
        jar = SimpleCookie()
        try:
            jar.load(handler.headers.get("Cookie") or "")
        except Exception:  # a broken cookie is the same as no cookie
            jar = SimpleCookie()
        self.cookies = {k: m.value for k, m in jar.items()}
        self.set_cookies = []
        host = handler.headers.get("X-Forwarded-Host") or handler.headers.get("Host") or ""
        self.https = handler.headers.get("X-Forwarded-Proto") == "https" or host.endswith(".sprites.app")
        lang = self.cookies.get("lang")
        self.lang = lang if lang in words.LANGS else words.choose(handler.headers.get("Accept-Language"))
        self.theme = self.cookies.get("theme") if self.cookies.get("theme") in ("light", "dark") else ""
        self.mine = ""  # "signed in", or "open" on the owner's own computer

    def form(self):
        try:
            return {k: v[-1] for k, v in parse_qs(self.body.decode(), keep_blank_values=True, max_num_fields=60).items()}
        except ValueError:  # not text, or far more boxes than any page here has
            return {}

    def cookie(self, name, value, days=365, seconds=0):
        self.set_cookies.append(f"{name}={value}; Path=/; Max-Age={seconds or days * 86400}; HttpOnly; SameSite=Lax" + ("; Secure" if self.https else ""))

    def t(self, text, **values):
        """The text in the reader's language. The English sentence is the key."""
        return words.say(self.lang, text, **values)


class Reply:
    def __init__(self, body="", status=200, kind="text/html; charset=utf-8", headers=None):
        self.body = body.encode() if isinstance(body, str) else body
        self.status, self.kind, self.headers = status, kind, headers or {}


def as_json(value, status=200):
    return Reply(json.dumps(value), status, "application/json")


def go(path):
    return Reply("", 303, headers={"Location": path})


def back_to(path):
    """Only ever send people to a page on this site."""
    return path if re.fullmatch(r"/[a-z0-9/-]*", path or "") and not (path or "").startswith("//") else "/"


# One name for this exact set of files. A page asks for them under it, so a browser can keep them until one changes.
BUILD = hashlib.sha256(b"".join(f.name.encode() + f.read_bytes() for f in sorted(STATIC.iterdir()) if f.is_file())).hexdigest()[:12]


def file(name):
    return f"/static/{BUILD}/{name}"


def static(name, req=None):
    build, _, rest = name.rpartition("/")
    if build == BUILD:
        reply = static(rest)
        reply.headers = {"Cache-Control": "public, max-age=31536000, immutable"} if reply.status == 200 else reply.headers
        return reply
    if re.fullmatch("[0-9a-f]{12}", build):  # a page from before the last update
        name = rest
    file = (STATIC / name).resolve()
    if file.parent != STATIC.resolve() or not file.is_file():
        return Reply("Not found", 404, "text/plain")
    kind = {".js": "text/javascript", ".webmanifest": "application/manifest+json"}.get(
        file.suffix, mimetypes.guess_type(file.name)[0] or "application/octet-stream")
    data = file.read_bytes()
    tag = '"' + hashlib.sha256(data).hexdigest()[:20] + '"'
    head = {"Cache-Control": "no-cache", "ETag": tag}
    if req and tag in (req.headers.get("If-None-Match") or ""):
        return Reply("", 304, kind, head)
    return Reply(data, 200, kind, head)


def common(req):
    """Pages every site has: static files, and the language and theme switches."""
    if req.method in ("GET", "HEAD") and req.path.startswith("/static/"):
        return static(req.path[len("/static/"):], req)
    if req.method == "GET" and req.path == "/set":
        if req.query.get("lang") in words.LANGS:
            req.cookie("lang", req.query["lang"])
        if req.query.get("theme") in ("light", "dark"):
            req.cookie("theme", req.query["theme"])
        return go(back_to(req.query.get("back")))
    return None


def same_site(req):
    """A form can only be sent from this site's own pages. Browsers say where a request came from."""
    site = req.headers.get("Sec-Fetch-Site")
    if site:
        return site == "same-origin"
    origin = req.headers.get("Origin")
    return not origin or urlsplit(origin).netloc == (req.headers.get("X-Forwarded-Host") or req.headers.get("Host"))


def sender(req):
    """The address a request came from, as the nearest proxy saw it. Empty if there is no proxy."""
    return (req.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()


def serve(app, port, host="0.0.0.0"):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "Owedlight"
        sys_version = ""
        timeout = 30
        wbufsize = 1 << 16  # headers and page leave together

        def log_message(self, *a):
            pass

        def handle_any(self):
            try:
                size = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                size = -1
            if size < 0 or size > MAX_BODY or self.headers.get("Transfer-Encoding"):
                self.close_connection = True
                if 0 < size <= 10 * MAX_BODY:
                    self.rfile.read(size)  # let the sender finish, so it hears the answer
                return self.answer(Reply("Too large", 413, "text/plain"), [])
            body = self.rfile.read(size) if size else b""
            try:
                req = Request(self, self.command, body)
            except ValueError:
                return self.answer(Reply("This address cannot be read.", 400, "text/plain"), [])
            try:
                reply = common(req) or app(req) or Reply("Not found", 404, "text/plain")
            except Exception:
                traceback.print_exc()
                reply = Reply("Something went wrong. Nothing was changed.", 500, "text/plain")
            self.answer(reply, req.set_cookies, req.https)

        def answer(self, reply, cookies, https=False):
            if len(reply.body) > 1000 and reply.kind.startswith(("text/", "image/svg", "application/json")) \
                    and "gzip" in (self.headers.get("Accept-Encoding") or ""):
                reply = Reply(gzip.compress(reply.body, 5), reply.status, reply.kind,
                              {**reply.headers, "Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
            self.send_response(reply.status)
            head = {"Content-Type": reply.kind, "Content-Length": str(len(reply.body)),
                    "Content-Security-Policy": POLICY, "X-Content-Type-Options": "nosniff",
                    "Referrer-Policy": "same-origin", "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
                    **({"Strict-Transport-Security": "max-age=31536000"} if https else {}), "Cache-Control": "no-store", **reply.headers}
            for k, v in head.items():
                self.send_header(k, v)
            for c in cookies:
                self.send_header("Set-Cookie", c)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(reply.body)

        do_GET = do_POST = do_HEAD = handle_any

    class Server(ThreadingHTTPServer):
        daemon_threads = True

    server = Server((host, port), Handler)
    return server


def run(app, port, host="0.0.0.0", also=None):
    """`also` is a second (app, port) in the same program."""
    server = serve(app, port, host)
    if also:
        threading.Thread(target=serve(*also, host).serve_forever, daemon=True).start()
    print(f"Owedlight is on port {server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def in_background(app):
    """For tests: a running server on a free port."""
    server = serve(app, 0, "127.0.0.1")
    threading.Thread(target=server.serve_forever, daemon=True, kwargs={"poll_interval": 0.02}).start()
    return server
