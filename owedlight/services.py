"""The five services: Box keeps copies, AgentMail carries letters, Deepgram speaks,
OpenRouter words a letter from facts it is given, and Pinecone finds an old letter by what it means."""

import base64
import binascii
import hashlib
import hmac
import json
import re
import time
from urllib.parse import quote

from .gateway import Unavailable, multipart

VOICE = "aura-2-thalia-en"
VOICE_ES = "aura-2-celeste-es"
FOLDER = "Owedlight record"


def _json(raw):
    try:
        got = json.loads(raw)
    except (ValueError, RecursionError):
        return {}
    return got if isinstance(got, dict) else {}


# Box ---------------------------------------------------------------------------------

def _folder(gw):
    known = gw.store.get("box.folder", "")
    if known:
        return known
    status, raw, _ = gw.raw("box", "POST", "2.0/folders", {"name": FOLDER, "parent": {"id": "0"}})
    got = _json(raw)
    if status in (200, 201):
        folder = got.get("id")
    elif status == 409:  # made earlier
        clash = (got.get("context_info") or {}).get("conflicts") or {}
        folder = (clash[0] if isinstance(clash, list) and clash else clash or {}).get("id")
    else:
        raise Unavailable(f"Box answered {status} when asked for a folder.")
    if not folder:
        raise Unavailable("Box did not say which folder to use.")
    gw.store.set("box.folder", folder)
    return folder


def page_file(row):
    """A day exactly as it is locked in the ledger, so anybody can check the fingerprint."""
    text = json.dumps({"page": row["n"], "date": row["date"], "body": row["body"], "created": row["created"],
                       "previous": row["prev"], "fingerprint": row["hash"]}, indent=1, ensure_ascii=False)
    return f"{row['date']}-page-{row['n']}.json", text.encode()


def file_pages(gw, limit=40):
    """Copy every page Box does not have yet. Returns how many were filed."""
    rows = gw.store.all("select l.* from ledger l left join filed f on f.n = l.n where f.n is null order by l.n limit ?",
                        limit)
    if not rows:
        return 0
    folder, done = _folder(gw), 0
    for row in rows:
        name, data = page_file(row)
        sha1 = hashlib.sha1(data).hexdigest()
        body, kind = multipart([("attributes", json.dumps({"name": name, "parent": {"id": folder}}))],
                               name, "application/json", data)
        status, raw, _ = gw.raw("box", "POST", "upload/files/content", body, kind)
        got = _json(raw)
        if status == 201:
            entry = got["entries"][0]
        elif status == 409:
            clash = (got.get("context_info") or {}).get("conflicts") or {}
            clash = clash[0] if isinstance(clash, list) and clash else clash
            if clash.get("sha1") != sha1:
                raise Unavailable(f"Box already holds a different file called {name}.")
            status, raw, _ = gw.raw("box", "GET", f"2.0/files/{clash['id']}?fields=id,sha1,created_at")
            entry = _json(raw)
        else:
            raise Unavailable(f"Box answered {status} when filing {name}.")
        if entry.get("sha1") != sha1:
            raise Unavailable(f"Box saved {name}, but its copy is different.")
        gw.store.db.execute("insert or replace into filed values (?, ?, ?, ?, ?)",
                            (row["n"], str(entry["id"]), name, sha1, entry.get("created_at") or ""))
        done += 1
    return done


# AgentMail ---------------------------------------------------------------------------

def inbox(gw):
    """The address letters are sent from. Uses the first inbox, or makes one."""
    known = gw.store.get("inbox")
    if known:
        return known
    status, raw, _ = gw.call("agentmail", "GET", "inboxes?limit=1")
    boxes = _json(raw).get("inboxes") or []
    if status == 200 and not boxes:
        status, raw, _ = gw.call("agentmail", "POST", "inboxes", {"display_name": "Owedlight"})
        boxes = [_json(raw)]
    address = boxes[0].get("inbox_id") if boxes else None
    if status not in (200, 201) or not address:
        raise Unavailable(f"AgentMail answered {status} when asked for an inbox.")
    gw.store.set("inbox", address)
    return address


def send_mail(gw, to, subject, text, record_csv):
    status, raw, _ = gw.call(
        "agentmail", "POST", f"inboxes/{quote(inbox(gw), safe='')}/messages/send",
        {"to": [to], "subject": subject, "text": text, "attachments": [{
            "filename": "supply-record.csv", "content_type": "text/csv",
            "content": base64.b64encode(record_csv.encode()).decode()}]})
    got = _json(raw)
    if status not in (200, 201) or not got.get("message_id"):
        raise Unavailable(f"AgentMail answered {status}.")
    return got["message_id"], got.get("thread_id") or ""


def mail_is_genuine(secret, headers, raw, now=None):
    """AgentMail signs what it delivers (Svix). Anything unsigned or old is dropped."""
    now = int(now or time.time())
    try:
        key = base64.b64decode(secret.removeprefix("whsec_"), validate=True)
        stamp = int(headers.get("svix-timestamp") or 0)
    except (ValueError, binascii.Error):
        return False
    if not secret or not key or abs(now - stamp) > 300:
        return False
    signed = f"{headers.get('svix-id') or ''}.{stamp}.".encode() + raw
    good = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    given = [s.partition(",")[2] for s in (headers.get("svix-signature") or "").split() if s.startswith("v1,")]
    return any(hmac.compare_digest(good.encode(), s.encode()) for s in given)


# Deepgram ----------------------------------------------------------------------------

def speak(gw, text, lang="en"):
    status, raw, _ = gw.call("deepgram", "POST", f"speak?model={VOICE_ES if lang == 'es' else VOICE}",
                             {"text": text[:1900]})
    if status != 200 or len(raw) < 500:
        raise Unavailable(f"Deepgram answered {status}.")
    return raw


# Pinecone ----------------------------------------------------------------------------

INDEX, MODEL, SIZE = "owedlight-letters", "multilingual-e5-large", 1024  # this model reads all five languages of the pages


def _numbers(gw, texts, kind):
    status, raw, _ = gw.call("pinecone", "POST", "embed", {
        "model": MODEL, "parameters": {"input_type": kind, "truncate": "END"}, "inputs": [{"text": x} for x in texts]})
    rows = [d.get("values") for d in _json(raw).get("data") or [] if isinstance(d, dict)]
    if status != 200 or len(rows) != len(texts) or not all(isinstance(r, list) and len(r) == SIZE for r in rows):
        raise Unavailable(f"Pinecone answered {status}.")
    return rows


def learn(gw, letters, limit=40):
    """Give Pinecone the meaning of every letter it does not have yet, as numbers. The text itself is not stored there."""
    known = gw.store.get_json("pinecone.known", {})
    new = [(i, text) for i, text in letters.items() if known.get(i) != hashlib.sha1(text.encode()).hexdigest()][:limit]
    if not new:
        return 0
    if not gw.store.get("pinecone.ready", ""):
        status, _, _ = gw.call("pinecone", "POST", "indexes", {
            "name": INDEX, "dimension": SIZE, "metric": "cosine", "spec": {"serverless": {"cloud": "aws", "region": "us-east-1"}}})
        if status not in (200, 201, 409):  # 409: made earlier
            raise Unavailable(f"Pinecone answered {status} when asked for an index.")
        gw.store.set("pinecone.ready", "1")
    rows = _numbers(gw, [text for _, text in new], "passage")
    status, _, _ = gw.call("pinecone", "POST", f"indexes/{INDEX}/vectors/upsert",
                           {"vectors": [{"id": i, "values": v} for (i, _), v in zip(new, rows)]})
    if status != 200:  # a new index needs a minute before it takes anything
        raise Unavailable(f"Pinecone answered {status} when saving.")
    gw.store.set("pinecone.known", json.dumps({**known, **{i: hashlib.sha1(text.encode()).hexdigest() for i, text in new}}))
    return len(new)


def nearest(gw, question, many=5):
    """The letters closest in meaning to a question, best first."""
    status, raw, _ = gw.call("pinecone", "POST", f"indexes/{INDEX}/query",
                             {"vector": _numbers(gw, [question], "query")[0], "topK": many, "includeMetadata": False})
    if status != 200:
        raise Unavailable(f"Pinecone answered {status}.")
    return [str(m["id"]) for m in _json(raw).get("matches") or [] if isinstance(m, dict) and m.get("id")]


# OpenRouter --------------------------------------------------------------------------

# A model may still sign off by itself.
CLOSING = re.compile(r"\n\s*(thank you|thanks|kind regards|best regards|regards|sincerely|yours \w+)\b[^\n]{0,20}(\n[^\n]{0,60})?\s*$", re.I)


def reword(gw, letter, model=None):
    """Ask for a plainer version of a finished letter. The caller checks the result."""
    model = model or gw.store.get("model", "") or "google/gemini-3.1-flash-lite"
    status, raw, _ = gw.call("openrouter", "POST", "chat/completions", {
        "model": model, "temperature": 0.3, "max_tokens": 700,
        "messages": [
            {"role": "system", "content":
                "You edit letters from a customer to an electricity company. Make the letter clear, polite and firm, "
                "in short plain sentences. Keep every number, date, time and name exactly as written. Add no fact, "
                "law, amount, threat or deadline. Keep every request. Write numbers as digits. Do not use markdown. "
                "The closing words and the name are added later, so leave them out. "
                "Reply with the letter's text only."},
            {"role": "user", "content": letter}]})
    if status != 200:
        raise Unavailable(f"OpenRouter answered {status}.")
    try:
        text = _json(raw)["choices"][0]["message"]["content"].strip()
        return CLOSING.sub("", text).strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        raise Unavailable("OpenRouter sent no letter.") from None
