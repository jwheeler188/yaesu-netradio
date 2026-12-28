#!/usr/bin/env python3
"""A pretend FT-897D on a pseudo-terminal, for tests without a radio: 5-byte CAT, two VFOs, split, and lost answers.
While it transmits it refuses a new frequency, as the radio does.
  sim_ft897.py LINK LOG FAULTS   LINK = serial device to offer, LOG = what changed the radio, FAULTS = JSON file, read live:
  {"dead": true}                        answers nothing and does nothing
  {"id": "x", "op": 3, "n": 1}          does the command (last byte op) but does not answer it, the first n times for this id
  {"locked": true}                      locked (menu 054 on ALL): refuses every mode, the one it is in too; the dial still tunes by CAT
  {"id": "x", "op": 187, "addr": 104}   the same for one memory address"""
import json, os, sys, time
link, logf, faults = sys.argv[1:4]
if link.startswith("tcp:"):                 # LINK = tcp:PORT: the same over TCP, for Windows, which has no pseudo-terminals
    import socket
    srv = socket.create_server(("127.0.0.1", int(link[4:]))); conn = [None]
    def get():
        while True:
            if conn[0] is None: conn[0] = srv.accept()[0]
            try: d = conn[0].recv(64)
            except OSError: d = b""
            if d: return d
            conn[0].close(); conn[0] = None
    def put(d):
        try: conn[0].sendall(d)
        except OSError: pass
else:
    import pty, tty
    m, s = pty.openpty(); tty.setraw(m); tty.setraw(s)
    try: os.unlink(link)
    except OSError: pass
    os.symlink(os.ttyname(s), link)
    def get(): return os.read(m, 64)
    def put(d): os.write(m, d)
f = [7102750, 7292500]; md = [0x0A, 0x0A]; vfo = split = tx = 0; lost = {}
def F():
    try:
        with open(faults) as x: return json.load(x)
    except (OSError, ValueError): return {}
def log(x):
    with open(logf, "a") as o: o.write(x + "\n")
buf = b""
while True:
    was = time.monotonic(); d = get()
    if buf and time.monotonic() - was > 0.25: buf = b""          # half a command is forgotten after a pause, as in the radio
    buf += d
    while len(buf) >= 5:
        c, buf = buf[:5], buf[5:]; op = c[4]; fl = F(); r = b"\0"
        if fl.get("dead"): continue
        if op == 0x03: r = bytes.fromhex(f"{f[vfo] // 10:08d}") + bytes([md[vfo]])
        elif op == 0xBB: r = {0x68: bytes([vfo, 0]), 0x78: b"\x60\0", 0x8C: bytes([0, 0x80 * split])}.get(c[0] << 8 | c[1], b"\0\0")
        elif op == 0xE7: r = b"\x05"
        elif op == 0xF7: r = bytes([0x07 if tx else 0x87])
        elif op == 0xBD: r = b"\x51\x11"
        elif op == 0x81: vfo ^= 1; log("SWAP " + "AB"[vfo])
        elif op == 0x01 and tx: r = b"\xf0"; log("REFUSED FREQ")
        elif op == 0x01: f[vfo] = int(c[:4].hex()) * 10; log(f"FREQ {'AB'[vfo]} {f[vfo]}")
        elif op == 0x07 and fl.get("locked"): r = b"\xf0"; log("REFUSED MODE")
        elif op == 0x07: md[vfo] = c[0]; log(f"MODE {'AB'[vfo]} {c[0]:02x}")
        elif op in (0x02, 0x82): split = int(op == 2); log(f"SPLIT {split}")
        elif op in (0x08, 0x88): tx = int(op == 8); log(f"TX {tx} {'AB'[vfo ^ split]}")
        else: log("CMD " + c.hex())
        if fl.get("op") == op and fl.get("addr", c[1]) == c[1]:
            k = fl["id"]; lost[k] = lost.get(k, 0) + 1
            if lost[k] <= fl.get("n", 1): log("UNANSWERED " + c.hex()); continue
        put(r)
