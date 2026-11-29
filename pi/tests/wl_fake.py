"""Stand-ins for xara and Pat in the Winlink test (FT897_WL_FAKE): xara keys the radio over CAT for 1 s every 4 s, Pat serves a page."""
import os, socket, sys, time, http.server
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
if sys.argv[1] == "pat":
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(s):
            if s.path.split("?")[0] == "/ui":             # Pat's page: its Connect window and gateway list menus, as in Pat 1.0.1
                b = UI.encode(); s.send_response(200); s.send_header("Content-Type", "text/html; charset=utf-8"); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b); return
            s.send_response(200); s.end_headers(); s.wfile.write(b"fake Pat")
        def log_message(s, *a): pass
    print("fake pat listening", flush=True); http.server.HTTPServer(("127.0.0.1", int(sys.argv[2])), H).serve_forever()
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
