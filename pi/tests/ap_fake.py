#!/usr/bin/env python3
"""A stand-in for xara's KISS port in the APRS over VARA HF test: ap_fake.py <xara's options>, or "ap_fake.py audio" for the audio link.
Frames from the bridge are written to ap_sent.txt (one TNC2 line each); lines put in ap_hear.txt are sent to it as heard on the air
("RAW <hex>": a raw data frame, KISS type 2, as Reticulum's frames are)."""
import json, os, select, socket, sys, time
os.chdir(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.getcwd()); import ft897_aprs as aprs
if sys.argv[1] == "audio":
    while True: time.sleep(1)
o = sys.argv[1:]; json.dump(o, open("ap_args.json", "w"))
time.sleep(1)                                        # (the real one takes a moment before it listens)
l = socket.socket(); l.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
l.bind((o[o.index("--addr") + 1], int(o[o.index("--kiss-port") + 1]))); l.listen(5); print("KISS", l.getsockname(), flush=True)
C = {}
while True:
    for s in select.select([l, *C], [], [], 0.2)[0]:
        if s is l: C[l.accept()[0]] = aprs.KissReader(); continue
        try: d = s.recv(4096)
        except OSError: d = b""
        if not d: C.pop(s).feed(b""); s.close(); continue
        with open("ap_sent.txt", "a") as f:
            for x in C[s].feed(d): f.write(aprs.tnc2(aprs.ax25_decode(x)) + "\n")
    if os.path.exists("ap_hear.txt") and C:
        os.replace("ap_hear.txt", "ap_hear.now")
        for ln in open("ap_hear.now"):
            if ln.startswith("RAW "):
                for s in C: s.sendall(aprs.kiss_wrap(bytes.fromhex(ln[4:].strip()), 0).replace(b"\xc0\x00", b"\xc0\x02", 1))
                continue
            p = aprs.parse_tnc2(ln.strip())
            for s in C: s.sendall(aprs.kiss_wrap(aprs.ax25_encode(p["src"], p["dst"], [x.rstrip("*") for x in p["path"]], p["info"])))
