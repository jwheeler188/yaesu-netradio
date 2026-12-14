"""Stand-ins for xara and Pat in the Winlink test (FT897_WL_FAKE): xara keys the radio over CAT for 1 s every 4 s, Pat serves a page."""
import json, os, socket, sys, time, http.server
UI = """<html><body>
<select class="selectpicker form-control" data-width="100%" id="transportSelect">
  <option value="ardop">ARDOP</option>
  <option value="ax25">AX.25</option>
  <option value="pactor">PACTOR</option>
  <option value="telnet">Telnet</option>
  <option value="varafm">VARA FM</option>
  <option value="varahf">VARA HF</option>
  <optgroup label="advanced">
    <option value="ax25+agwpe">AX.25+agwpe</option>
    <option value="ax25+linux">AX.25+linux</option>
    <option value="ax25+serial-tnc">AX.25+serial-tnc</option>
  </optgroup>
</select>
<select class="selectpicker form-control" data-width="100%" id="modeSearchSelect">
  <optgroup label="mode">
    <option value="">(any mode)</option>
    <option value="ardop" selected>ARDOP</option>
    <option value="packet">Packet</option>
    <option value="pactor">Pactor</option>
    <option value="varafm">VARA FM</option>
    <option value="varahf">VARA HF</option>
  </optgroup>
</select>
<select id="bandSearchSelect"><option value="">(any band)</option><option value="40m">40m</option></select>
</body></html>"""
MBOX = "fake-mbox.json"                             # the mailbox, kept across restarts (as Pat's own folder is)
def mb_load():
    try: return json.load(open(MBOX))
    except (OSError, ValueError):
        a = lambda x: {"Proto": "SMTP" if "@" in x else "", "Addr": x}
        m = lambda mid, d, f, to, subj, body, files=(), unread=False: {"MID": mid, "Date": d, "From": a(f), "To": [a(t) for t in to], "Cc": None, "Subject": subj,
            "Body": body, "Files": [{"Name": n, "Size": len(c), "_data": c} for n, c in files], "P2POnly": False, "Unread": unread}
        return {"in": [m("AAAA11112222", "2026-11-29T10:00:00Z", "N0AAA", ["N0CALL"], "Net reminder", "Check in tonight.\r\n"),
                       m("BBBB33334444", "2026-11-30T09:30:00Z", "x@example.org", ["N0CALL"], "With a form <b>bold?</b>", "See the form.\r\n",
                         [("RMS_Express_Form_ICS213.xml", "<xml>form</xml>"), ("notes.txt", "hello")], True)],
                "out": [], "sent": [m("CCCC55556666", "2026-11-28T08:00:00Z", "N0CALL", ["N0BBB"], "Sent one", "Hi.\r\n")], "archive": []}
def mb_save(d): json.dump(d, open(MBOX + ".tmp", "w")); os.replace(MBOX + ".tmp", MBOX)
def pub(m, body=True): return {k: v for k, v in {**m, "Files": [{"Name": f["Name"], "Size": f["Size"]} for f in m["Files"]]}.items() if body or k != "Body"}
if sys.argv[1] == "pat":
    import json, email, email.policy, urllib.parse
    class H(http.server.BaseHTTPRequestHandler):
        def j(s, code, obj):
            b = obj if isinstance(obj, bytes) else json.dumps(obj).encode(); s.send_response(code); s.send_header("Content-Type", "application/json"); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
        def find(s, d, box, mid):
            for m in d.get(box) or []:
                if m["MID"] == mid: return m
        def parts(s):
            u = urllib.parse.urlsplit(s.path); return [urllib.parse.unquote(x) for x in u.path.split("/")[1:]], urllib.parse.parse_qs(u.query)
        def do_GET(s):
            if s.path.split("?")[0] == "/ui":             # Pat's page: its Connect window and gateway list menus, as in Pat 1.0.1
                b = UI.encode(); s.send_response(200); s.send_header("Content-Type", "text/html; charset=utf-8"); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b); return
            p, q = s.parts(); d = mb_load()
            if p == ["api", "status"]: return s.j(200, {"active_listeners": [], "connected": False, "dialing": False, "remote_addr": "", "http_clients": [], "config_hash": "x"})
            if p[:2] == ["api", "mailbox"] and len(p) >= 3:
                if p[2] not in d: return s.j(404, b"404 page not found")
                if len(p) == 3: return s.j(200, [pub(m) for m in d[p[2]]])
                m = s.find(d, p[2], p[3])
                if not m: return s.j(500, b"Unable to open file (/home/x/mbox/" + p[3].encode() + b".b2f): open: no such file or directory")
                if len(p) == 4: return s.j(200, pub(m))
                f = next((f for f in m["Files"] if f["Name"] == p[4]), None)
                if not f: return s.j(404, b"Not found")
                return s.j(200, ("<html><script>alert(1)</script><p>rendered " + f["Name"] + "</p></html>").encode() if "rendertohtml" in q else f["_data"].encode())
            if p[:2] == ["api", "connect"] and "hold" in s.path: time.sleep(6)   # a call that takes a while (Pat answers when it's over)
            s.send_response(200); s.end_headers(); s.wfile.write(b"fake Pat")
        def do_POST(s):
            p, q = s.parts(); d = mb_load(); n = int(s.headers.get("Content-Length") or 0); body = s.rfile.read(n)
            if len(p) == 5 and p[4] == "read":
                m = s.find(d, p[2], p[3])
                if not m: return s.j(500, b"no such file or directory")
                m["Unread"] = not json.loads(body)["read"]; mb_save(d); return s.j(200, b"")
            if p == ["api", "mailbox", "out"] and not s.headers.get("X-Pat-SourcePath"):
                msg = email.message_from_bytes(b"Content-Type: " + s.headers["Content-Type"].encode() + b"\r\n\r\n" + body, policy=email.policy.default)
                f = {}; files = []
                for part in msg.iter_parts():
                    nm = part.get_param("name", header="content-disposition")
                    if nm == "files": files.append((part.get_filename(), part.get_payload(decode=True).decode("latin-1")))
                    else: f[nm] = part.get_payload(decode=True).decode()
                if not f.get("date"): return s.j(400, b"missing date")
                a = lambda x: {"Proto": "SMTP" if "@" in x else "", "Addr": x}
                m = {"MID": "OUT%09d" % (len(d["out"]) + len(d["sent"])), "Date": f["date"], "From": a("N0CALL"), "To": [a(x.strip()) for x in f["to"].split(",") if x.strip()],
                     "Cc": [a(x.strip()) for x in f.get("cc", "").split(",") if x.strip()] or None, "Subject": f["subject"], "Body": f["body"],
                     "Files": [{"Name": nm, "Size": len(c), "_data": c} for nm, c in files], "P2POnly": f.get("p2ponly") == "true", "Unread": False}
                d["out"].append(m); mb_save(d); return s.j(201, b"Message posted")
            src = s.headers.get("X-Pat-SourcePath")
            if len(p) == 3 and src:
                _, _, _, sb, smid = src.split("/"); m = s.find(d, sb, smid)
                if not m: return s.j(500, b"no such file or directory")
                d[sb].remove(m); d[p[2]].append(m); mb_save(d); return s.j(200, b"")
            s.j(404, b"404 page not found")
        def do_DELETE(s):
            p, q = s.parts(); d = mb_load(); m = s.find(d, p[2], p[3]) if len(p) == 4 and p[2] in d else None
            if not m: return s.j(500, b"no such file or directory")
            d[p[2]].remove(m); mb_save(d); s.j(200, b"")
        def log_message(s, *a): pass
    print("fake pat listening", flush=True); http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2])), H).serve_forever()
elif sys.argv[1] == "direwolf":                     # listens on every network, as Dire Wolf 1.7 does: localonly.so must narrow it
    l = socket.socket(socket.AF_INET6); l.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); l.bind(("::", int(sys.argv[2]))); l.listen(1)
    print(f"fake direwolf, AGW on {l.getsockname()[0]} port {sys.argv[2]}", flush=True)
    while True: time.sleep(1)
else:
    port = int(os.environ.get("FT897_WL_CAT", "4533")); print(f"fake xara, CAT {port}", flush=True)
    s = socket.create_connection(("127.0.0.1", port), 5); s.settimeout(3)
    def c(l):
        t0 = time.time(); s.sendall(l.encode() + b"\n"); r = s.recv(999).decode().strip(); print(f"{l} -> {r} in {time.time() - t0:.2f} s", flush=True); return r
    while True:
        time.sleep(3); c("T 1"); time.sleep(1); c("T 0")
