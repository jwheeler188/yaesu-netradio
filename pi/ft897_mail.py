"""The panel's Mail tab: Winlink mail through Pat's own web API (Pat listens on 127.0.0.1 only; the bridge asks it for the
panel). Pat keeps the mailbox and does the Winlink side; this only reads, writes, moves and deletes messages through it.

    p = Pat(port)
    p.list("in") -> (200, [{"mid", "date", "from", "to", "cc", "subject", "files", "p2p", "unread"}, ...])
    p.get("in", mid) -> (200, {... "body"}) ; p.file("in", mid, name, html=False) -> (200, bytes, content type)
    p.read("in", mid, True) ; p.move("in", mid, "archive") ; p.delete("in", mid) ; p.send({...}) -> (status, None or error)
"""
import base64, http.client, json, re, secrets, time, urllib.parse

BOXES = ("in", "out", "sent", "archive")
BOX_NAME = {"in": "Inbox", "out": "Outbox", "sent": "Sent", "archive": "Archive"}
MID = re.compile(r"[A-Za-z0-9]{1,16}")
CALL = re.compile(r"[A-Za-z0-9]{1,3}[0-9][A-Za-z]{1,4}(-[0-9]{1,2})?")
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9-]{1,63}(\.[A-Za-z0-9-]{1,63})+")
MAX_TO, MAX_SUBJ, MAX_BODY, MAX_FILES, MAX_BYTES = 50, 128, 200_000, 10, 4_000_000


def ok_box(b): return b in BOXES
def ok_mid(m): return bool(MID.fullmatch(m or ""))
def ok_file(n): return bool(n) and len(n) <= 255 and not re.search(r"[\x00-\x1f/\\]", n) and n not in (".", "..")


def addrs(s):
    """'w5pl, n0aaa-10; x@y.org' -> (["W5PL", "N0AAA-10", "x@y.org"], None) or (None, why)"""
    out = []
    for x in re.split(r"[,;\s]+", str(s or "").strip()):
        if not x: continue
        if EMAIL.fullmatch(x): out.append(x)
        elif CALL.fullmatch(x): out.append(x.upper())
        else: return None, f"{x[:60]} is not a call sign or an e-mail address"
    if len(out) > MAX_TO: return None, f"at most {MAX_TO} addresses"
    return out, None


def _addr(a):
    if isinstance(a, dict): return str(a.get("Addr") or "")
    return str(a or "")


def summary(m, body=False):
    """Pat's message (JSON) -> what the panel shows."""
    r = {"mid": str(m.get("MID") or ""), "date": str(m.get("Date") or ""), "from": _addr(m.get("From")),
         "to": [_addr(a) for a in m.get("To") or []], "cc": [_addr(a) for a in m.get("Cc") or []],
         "subject": str(m.get("Subject") or ""), "p2p": bool(m.get("P2POnly")), "unread": bool(m.get("Unread")),
         "files": [{"name": str(f.get("Name") or ""), "size": int(f.get("Size") or 0)} for f in m.get("Files") or [] if isinstance(f, dict)]}
    if body: r["body"] = str(m.get("Body") or "")
    return r


class Pat:
    def __init__(self, port, timeout=15): self.port, self.timeout = port, timeout

    def req(self, method, path, body=None, headers=None):
        """-> (status, bytes, content type); status 0 when Pat doesn't answer"""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.timeout)
        try:
            c.request(method, path, body=body, headers=headers or {})
            r = c.getresponse(); d = r.read(20_000_000)
            return r.status, d, r.getheader("Content-Type") or ""
        except (OSError, http.client.HTTPException): return 0, b"", ""
        finally: c.close()

    @staticmethod
    def _q(*parts): return "/".join(urllib.parse.quote(p, safe="") for p in parts)

    def _err(self, s, d):
        if s == 0: return "Pat is not answering"
        try: e = json.loads(d).get("error")
        except (ValueError, AttributeError): e = None
        e = e or d.decode("utf-8", "replace").strip() or f"error {s}"
        if "no such file" in e: return "that message is no longer there (moved or deleted?)"
        return "Pat: " + re.sub(r"\(?/[^\s)]+\)?:?", "", e)[:200]

    def status(self):
        s, d, _ = self.req("GET", "/api/status")
        try: return json.loads(d) if s == 200 else None
        except ValueError: return None

    def list(self, box):
        s, d, _ = self.req("GET", "/api/mailbox/" + box)
        if s != 200: return s or 503, self._err(s, d)
        try: j = json.loads(d) or []
        except ValueError: return 502, "Pat's answer could not be read"
        out = [summary(m) for m in j if isinstance(m, dict)]
        out.sort(key=lambda m: m["date"], reverse=True)
        return 200, out

    def get(self, box, mid):
        s, d, _ = self.req("GET", "/api/mailbox/" + self._q(box, mid))
        if s != 200: return s or 503, self._err(s, d)
        try: return 200, summary(json.loads(d), body=True)
        except (ValueError, AttributeError): return 502, "Pat's answer could not be read"

    def file(self, box, mid, name, html=False):
        """An attachment; html=True asks Pat to show a Winlink form as a page. -> (status, bytes, content type)"""
        s, d, ct = self.req("GET", "/api/mailbox/" + self._q(box, mid, name) + ("?rendertohtml=true" if html else ""))
        return (s, d, ct) if s == 200 else (s or 503, self._err(s, d).encode(), "text/plain")

    def read(self, box, mid, flag=True):
        s, d, _ = self.req("POST", "/api/mailbox/" + self._q(box, mid, "read"), json.dumps({"read": bool(flag)}).encode(), {"Content-Type": "application/json"})
        return (200, None) if s in (200, 204) else (s or 503, self._err(s, d))

    def move(self, box, mid, to):
        s, d, _ = self.req("POST", "/api/mailbox/" + to, b"", {"X-Pat-SourcePath": "/api/mailbox/" + self._q(box, mid)})
        return (200, None) if s in (200, 201, 204) else (s or 503, self._err(s, d))

    def delete(self, box, mid):
        s, d, _ = self.req("DELETE", "/api/mailbox/" + self._q(box, mid))
        return (200, None) if s in (200, 204) else (s or 503, self._err(s, d))

    def send(self, to, cc, subject, body, p2p=False, files=()):
        """Puts a message in the Outbox (Pat sends it at the next connect). files: [(name, bytes)]"""
        b = "----ft897" + secrets.token_hex(12); parts = []
        def field(k, v): parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n'.encode() + v.encode() + b"\r\n")
        field("to", ", ".join(to)); field("cc", ", ".join(cc)); field("subject", subject); field("body", body)
        field("date", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        if p2p: field("p2ponly", "true")
        for n, data in files:
            q = n.replace('"', "'")
            parts.append(f'--{b}\r\nContent-Disposition: form-data; name="files"; filename="{q}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + data + b"\r\n")
        payload = b"".join(parts) + f"--{b}--\r\n".encode()
        s, d, _ = self.req("POST", "/api/mailbox/out", payload, {"Content-Type": "multipart/form-data; boundary=" + b})
        return (200, None) if s in (200, 201) else (s or 503, self._err(s, d))


def compose(j):
    """The panel's new message (JSON) -> ((to, cc, subject, body, p2p, files), None) or (None, why)"""
    to, e = addrs(j.get("to"))
    if e: return None, e
    cc, e = addrs(j.get("cc"))
    if e: return None, e
    if not to and not cc: return None, "enter who it goes to"
    subj = str(j.get("subject") or "").strip()
    if not subj: return None, "enter a subject"
    if len(subj) > MAX_SUBJ or re.search(r"[\x00-\x1f]", subj): return None, f"the subject: at most {MAX_SUBJ} characters on one line"
    body = str(j.get("body") or "").replace("\r\n", "\n")
    if len(body) > MAX_BODY: return None, "the message is too long"
    files, total = [], 0
    for f in j.get("files") or []:
        if not isinstance(f, dict): return None, "bad attachment"
        n = str(f.get("name") or "").strip()
        if not ok_file(n): return None, f"bad file name: {n[:60]}"
        try: d = base64.b64decode(str(f.get("data") or ""), validate=True)
        except ValueError: return None, f"{n}: could not be read"
        total += len(d); files.append((n, d))
    if len(files) > MAX_FILES: return None, f"at most {MAX_FILES} attachments"
    if total > MAX_BYTES: return None, f"attachments over {MAX_BYTES // 1_000_000} MB: Winlink is slow, keep them small"
    return (to, cc, subj, body.replace("\n", "\r\n"), j.get("p2p") is True, files), None
