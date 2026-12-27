"""Outside services, reached only through the Sprites gateway.

The gateway adds each key on its own side. Nothing in this project reads, stores or
prints a key, and there is no setting to put one in.
"""

import http.client
import json
import os
import urllib.error
import urllib.request
import uuid

LIST = "http://sprite.internal/v1/gateway/list"
WANTED = ("box", "agentmail", "deepgram", "openrouter", "pinecone")
# Where each service keeps its API, and a harmless request that proves the path is right.
PROBES = {
    "agentmail": (["v0/", ""], "inboxes?limit=1"),
    "openrouter": (["api/v1/", "v1/", ""], "models"),
    "pinecone": (["", "v1/"], "indexes"),
    "box": (["2.0/"], "folders/0?limit=1"),
}
FIXED = {"deepgram": "v1/"}  # this connector forwards speech requests and nothing else, so there is nothing free to ask it


class Unavailable(Exception):
    """The service could not be used. The message is safe to show."""


def _open(req, timeout):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(20_000_000), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(200_000), dict(e.headers)
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise Unavailable(f"No answer ({type(e).__name__}).") from None


class Gateway:
    def __init__(self, store, listing=None, timeout=25):
        self.store, self.timeout = store, timeout
        self.listing = listing or os.environ.get("OWEDLIGHT_GATEWAY") or LIST
        self._found = None

    def found(self):
        """{service: base address} for every connector this Sprite may use."""
        if self._found is None:
            status, body, _ = _open(urllib.request.Request(self.listing), 6)
            if status != 200:
                raise Unavailable(f"The connector list answered {status}.")
            try:
                items = [x for x in json.loads(body).get("connections") or [] if isinstance(x, dict)]
            except (ValueError, AttributeError, TypeError):
                raise Unavailable("The connector list could not be read.") from None
            found = {}
            for item in items:
                base = item.get("gateway_base_url")
                words = " ".join(str(item.get(k, "")) for k in ("provider", "provider_id", "slug", "name", "id")).lower()
                for name in WANTED:
                    if base and name not in found and (name in words or f"/gateway/{name}/" in base):
                        found[name] = base.rstrip("/")
            self._found = found
        return self._found

    def has(self, name):
        try:
            return name in self.found()
        except (Unavailable, ValueError):
            return False

    def raw(self, name, method, path, body=None, kind="application/json"):
        base = self.found().get(name)
        if not base:
            raise Unavailable(f"The {name} connector is not switched on for this Sprite.")
        data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
        req = urllib.request.Request(f"{base}/{path}", data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", kind)
        return _open(req, self.timeout)

    def prefix(self, name):
        """The part of the path before the service's own, found once and remembered."""
        if name in FIXED:
            return FIXED[name]
        key = f"prefix.{name}"
        known = self.store.get(key, "")
        if known:
            return known[1:]
        choices, probe = PROBES[name]
        seen = []
        for choice in choices:
            status, _, _ = self.raw(name, "GET", choice + probe)
            seen.append(status)
            if status == 200:
                self.store.set(key, "=" + choice)
                return choice
        raise Unavailable(f"The {name} connector answered {', '.join(map(str, seen))}.")

    def call(self, name, method, path, body=None, kind="application/json"):
        return self.raw(name, method, self.prefix(name) + path, body, kind)


def multipart(fields, file_name, file_kind, data):
    """Box needs the attributes before the file, so the order here matters."""
    edge = uuid.uuid4().hex
    out = b""
    for name, value in fields:
        out += f'--{edge}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
    out += (f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{file_name}"\r\n'
            f"Content-Type: {file_kind}\r\n\r\n").encode() + data + f"\r\n--{edge}--\r\n".encode()
    return out, f"multipart/form-data; boundary={edge}"
