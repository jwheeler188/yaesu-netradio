"""W5PL FT-897D network radio - a small AGWPE client, for the packet terminal's connected-mode AX.25 through Dire Wolf.

Every AGWPE frame is a 36-byte header (radio port, kind, PID, from call, to call, data length) and the data. Kinds used:
  sent      X register a call (needed only to accept connections: the terminal doesn't), m monitor on/off,
            C connect, v connect via digipeaters, D connected data, d disconnect, y frames still queued
  sent      k raw frames on/off
  received  C connected, D data, d disconnected, U I S T monitored frames (text, as Dire Wolf prints them), y queue length,
            K a raw frame heard (a port byte, then the AX.25 frame): its digipeaters' "has been repeated" bits
"""
import socket, struct, threading

HDR = struct.Struct("<B3xcxBx10s10sI4x")


def call10(c): return (c or "").upper().encode()[:9].ljust(10, b"\0")


def frame(kind, frm="", to="", data=b"", port=0, pid=0xF0):
    if isinstance(data, str): data = data.encode("latin-1", "replace")
    return HDR.pack(port, kind.encode(), pid, call10(frm), call10(to), len(data)) + data


def via(calls):
    """The data of a 'v' (connect via) frame: how many digipeaters, then each call in 10 bytes."""
    calls = [c for c in calls if c][:7]
    return bytes([len(calls)]) + b"".join(call10(c) for c in calls)


def good_call(c):
    """A station's call with an optional SSID (W5PL, W5PL-10), as AX.25 allows (6 characters, SSID 0-15)."""
    import re
    m = re.fullmatch(r"([A-Z0-9]{1,6})(?:-(\d{1,2}))?", (c or "").upper())
    return bool(m) and (m.group(2) is None or int(m.group(2)) <= 15)


def addrs(frame):
    """(from, to, [(digipeater, repeated), ...]) of a raw AX.25 frame (no flags or FCS), or None if it is too short.
    'repeated' is the H bit: that digipeater has already passed the frame on."""
    def one(b):
        call = "".join(chr(x >> 1) for x in b[:6]).strip(); ssid = (b[6] >> 1) & 15
        return call + (f"-{ssid}" if ssid else ""), bool(b[6] & 0x80), bool(b[6] & 1)
    if len(frame) < 14: return None
    to = one(frame[0:7])[0]; frm, _, last = one(frame[7:14]); digis = []; i = 14
    while not last and i + 7 <= len(frame) and len(digis) < 8:
        c, h, last = one(frame[i:i + 7]); digis.append((c, h)); i += 7
    return frm, to, digis


class Client:
    """One AGW connection; on_frame(kind, frm, to, data) is called from its reader thread; on_close(why) when it ends."""
    def __init__(self, port, on_frame, on_close, host="127.0.0.1", timeout=5):
        self.s = socket.create_connection((host, port), timeout=timeout); self.s.settimeout(None)
        self.lock = threading.Lock(); self.on_frame = on_frame; self.on_close = on_close; self.alive = True
        threading.Thread(target=self._read, daemon=True).start()

    def send(self, kind, frm="", to="", data=b"", pid=0xF0):
        with self.lock: self.s.sendall(frame(kind, frm, to, data, pid=pid))

    def _rx(self, n):
        b = b""
        while len(b) < n:
            d = self.s.recv(n - len(b))
            if not d: raise OSError("Dire Wolf closed the AGW port")
            b += d
        return b

    def _read(self):
        why = ""
        try:
            while True:
                port, kind, pid, frm, to, n = HDR.unpack(self._rx(HDR.size))
                if n > 65536: raise OSError("bad AGW frame")
                data = self._rx(n) if n else b""
                self.on_frame(kind.decode("latin-1"), frm.split(b"\0")[0].decode("latin-1"), to.split(b"\0")[0].decode("latin-1"), data)
        except (OSError, struct.error) as e: why = str(e)
        self.alive = False
        try: self.s.close()
        except OSError: pass
        self.on_close(why)

    def close(self):
        self.alive = False
        try: self.s.shutdown(socket.SHUT_RDWR)
        except OSError: pass
        try: self.s.close()
        except OSError: pass
