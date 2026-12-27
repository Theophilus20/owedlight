"""A stand-in for the Sprites gateway and the five services behind it.

It checks the same things the real ones are known to check, so a wrong path, a wrong
order of parts or an Authorization header sent by mistake fails here first.
"""

import base64
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Fake:
    def __init__(self, only=("box", "agentmail", "deepgram", "openrouter", "pinecone")):
        self.files, self.mail, self.spoken, self.calls, self.meanings = {}, [], [], [], None
        self.reply = lambda letter: letter
        self.mail_status = 200
        self.only = only
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def out(self, status, body, kind="application/json"):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                fake.calls.append((self.command, self.path))
                assert "Authorization" not in self.headers
                if self.path == "/v1/gateway/list":
                    return self.out(200, {"connections": [
                        {"provider": p, "gateway_base_url": f"{fake.base}/v1/gateway/{p}/conn_1"} for p in fake.only],
                        "restricted": [], "available": []})
                _, _, _, name, _, path = self.path.split("/", 5)
                getattr(self, name)(path, raw)

            do_GET = do_POST = do

            def box(self, path, raw):
                if path == "2.0/folders":
                    if "folder" in fake.files:
                        return self.out(409, {"context_info": {"conflicts": [{"id": "77"}]}})
                    fake.files["folder"] = True
                    return self.out(201, {"id": "77"})
                if path == "upload/files/content":
                    first, second = raw.split(b'name="file"', 1)
                    assert b'name="attributes"' in first, "attributes must come before the file"
                    attributes = json.loads(first.split(b"\r\n\r\n", 1)[1].split(b"\r\n--")[0])
                    assert attributes["parent"] == {"id": "77"}
                    data = second.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n--", 1)[0]
                    sha1 = hashlib.sha1(data).hexdigest()
                    if attributes["name"] in fake.files:
                        i, old = fake.files[attributes["name"]]
                        return self.out(409, {"context_info": {"conflicts": {"id": i, "sha1": hashlib.sha1(old).hexdigest()}}})
                    i = str(100 + len(fake.files))
                    fake.files[attributes["name"]] = (i, data)
                    return self.out(201, {"entries": [{"id": i, "sha1": sha1, "created_at": "2026-12-28T12:00:00-08:00"}]})
                if path.startswith("2.0/files/"):
                    i = path.split("/")[2].split("?")[0]
                    data = next(v[1] for v in fake.files.values() if v is not True and v[0] == i)
                    return self.out(200, {"id": i, "sha1": hashlib.sha1(data).hexdigest(), "created_at": "2026-12-28T12:00:00-08:00"})
                self.out(403, {"error": "endpoint is not supported by the Box connector"})

            def agentmail(self, path, raw):
                if path == "v0/inboxes?limit=1":
                    return self.out(200, {"inboxes": [{"inbox_id": "home@agentmail.to"}]})
                if path == "v0/inboxes/home%40agentmail.to/messages/send":
                    if fake.mail_status == 200:
                        body = json.loads(raw)
                        body["table"] = base64.b64decode(body["attachments"][0]["content"]).decode()
                        fake.mail.append(body)
                        return self.out(200, {"message_id": f"m{len(fake.mail)}", "thread_id": "t1"})
                    return self.out(fake.mail_status, {})
                self.out(404, {})

            def deepgram(self, path, raw):
                if path.startswith("v1/speak?model=aura-2-"):
                    fake.spoken.append(json.loads(raw)["text"])
                    return self.out(200, b"ID3" + b"\0" * 900, "audio/mpeg")
                self.out(403, {"error": "this connector only forwards listen and speak"})

            def pinecone(self, path, raw):
                body = json.loads(raw) if raw else {}
                if (self.command, path) == ("GET", "indexes"):
                    return self.out(200, {"indexes": []})
                if (self.command, path) == ("POST", "indexes"):
                    assert body["dimension"] == 1024 and body["spec"]["serverless"]["region"]
                    if fake.meanings is not None:
                        return self.out(409, {})
                    fake.meanings = {}
                    return self.out(201, {})
                if path == "embed":
                    assert body["parameters"]["input_type"] in ("passage", "query")
                    fake.embedded = [x["text"] for x in body["inputs"]]
                    # Money in any language points one way, everything else the other
                    return self.out(200, {"data": [{"values": [1.0 if any(w in x.lower() for w in ("naira", "fidia")) else 0.0]
                                                    + [0.1] * 1023} for x in fake.embedded]})
                if path == "indexes/owedlight-letters/vectors/upsert":
                    fake.meanings.update({v["id"]: v["values"][0] for v in body["vectors"]})
                    assert all(set(v) == {"id", "values"} for v in body["vectors"]), "the text itself must stay at home"
                    return self.out(200, {"upsertedCount": len(body["vectors"])})
                if path == "indexes/owedlight-letters/query":
                    best = sorted(fake.meanings, key=lambda i: abs(fake.meanings[i] - body["vector"][0]))[:body["topK"]]
                    return self.out(200, {"matches": [{"id": i, "score": 0.8} for i in best]})
                self.out(404, {})

            def openrouter(self, path, raw):
                if path == "api/v1/models":
                    return self.out(200, {"data": []})
                if path == "api/v1/chat/completions":
                    text = fake.reply(json.loads(raw)["messages"][-1]["content"])
                    return self.out(200, {"choices": [{"message": {"content": text}}]})
                self.out(404, {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.listing = self.base + "/v1/gateway/list"
        threading.Thread(target=self.server.serve_forever, daemon=True, kwargs={"poll_interval": 0.02}).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
