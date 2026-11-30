"""Packet directory for the FT-897D bridge's packet terminal: Winlink's packet gateways near here (from Pat's copy of the
Winlink gateway list, rmslist.json) and the packet stations heard on the air (from Dire Wolf's monitor).

    gateways(load(path)[0], (lat, lon), heard) -> [{"call", "grid", "km", "az", "freq", "baud", "hours", "heard"}, ...] nearest first
    h = Heard(); h.frame(frm, to, monitor_text, freq, now); h.list() -> [{"call", "freq", "last", "n", "kind", "dest", "text"}]
"""
import json, math, re

BANDS = ((144e6, 148e6), (222e6, 225e6), (420e6, 450e6))        # what the packet terminal tunes: 2 m, 1.25 m, 70 cm
NODE_DEST = {"ID", "NODES", "BEACON", "MAIL", "BBS", "CQ", "QST"}
NODE_WORDS = re.compile(r"\b(BBS|BPQ|NODE|NODES|JNOS|FBB|KANODE|NET/ROM|NETROM|RMS|WL2K|MAILBOX|PBBS)\b", re.I)


def dist_az(a, b):
    """Great-circle km and bearing (degrees from north) from a to b, both (lat, lon)."""
    la1, lo1, la2, lo2 = (math.radians(v) for v in (a[0], a[1], b[0], b[1]))
    d = 2 * math.asin(min(1.0, math.sqrt(math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2)))
    y = math.sin(lo2 - lo1) * math.cos(la2); x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return 6371.0 * d, (math.degrees(math.atan2(y, x)) + 360) % 360


def load(path):
    """Pat's gateway list -> (data, None) or (None, why)."""
    try:
        with open(path) as f: return json.load(f), None
    except OSError: return None, "Pat has no gateway list yet: press Refresh (Pat downloads it from winlink.org)"
    except ValueError: return None, "Pat's gateway list could not be read: press Refresh"


def gateways(d, here, heard=(), limit=25, max_km=300):
    """Winlink's 1200 baud packet gateways on the packet terminal's bands, nearest first (d: Pat's list, from load). heard:
    call signs heard on the air. -> (list, None) or ([], why)"""
    if not here: return [], "no position: set the APRS position or the Winlink grid"
    heard = {c.upper() for c in heard}; out = []
    for g in d.get("Gateways") or []:
        try: lat, lon = float(g["Latitude"]), float(g["Longitude"])
        except (KeyError, TypeError, ValueError): continue
        call = str(g.get("Callsign") or "").upper()
        if not call: continue
        km, az = dist_az(here, (lat, lon))
        if km > max_km: continue
        for c in g.get("GatewayChannels") or []:
            modes = str(c.get("SupportedModes") or ""); fr = c.get("Frequency") or 0
            if not modes.lower().startswith("packet") or str(c.get("Baud")) not in ("1200", ""): continue
            if not any(lo <= fr <= hi for lo, hi in BANDS): continue
            out.append({"call": call, "grid": str(c.get("Gridsquare") or "")[:6], "km": round(km), "az": round(az), "freq": int(fr),
                        "baud": 1200, "hours": str(c.get("OperatingHours") or ""), "seen_h": g.get("HoursSinceStatus"),
                        "heard": call in heard or call.split("-")[0] in {h.split("-")[0] for h in heard}})
    out.sort(key=lambda x: (x["km"], x["freq"]))
    return out[:limit], None


def list_age(path):
    """Seconds since Pat's gateway list was downloaded, or None."""
    import os, time
    try: return time.time() - os.path.getmtime(path)
    except OSError: return None


class Heard:
    """Packet stations heard (not us), newest first. kind: "node" (sends a node / BBS ID, beacon or names one), "connected"
    (connected-mode traffic: someone is using it), else "station"."""
    KEEP = 200
    def __init__(self, items=None):
        self.s = {}
        for x in items or []:
            if isinstance(x, dict) and x.get("call"): self.s[(x["call"], x.get("freq", 0))] = x
    def frame(self, frm, to, text, freq, now, mine=()):
        frm = (frm or "").upper().strip(); to = (to or "").upper().strip()
        if not frm or frm in mine: return None
        m = re.search(r"<\s*([A-Z]+)", text or ""); ftype = m.group(1) if m else ""
        body = (text or "").split("]", 1)[-1].strip("\0 \r\n").replace("\r", " ")
        e = self.s.get((frm, freq)) or {"call": frm, "freq": freq, "n": 0, "kind": "station", "dest": "", "text": "", "first": now}
        e["n"] += 1; e["last"] = now; e["dest"] = to
        if ftype in ("I", "RR", "RNR", "REJ", "SABM", "SABME", "UA", "DISC", "DM"): e["kind"] = "node" if e["kind"] == "node" else "connected"
        if to in NODE_DEST or NODE_WORDS.search(body) or NODE_WORDS.search(to): e["kind"] = "node"
        if body and ftype in ("UI", "I"): e["text"] = body[:120]
        self.s[(frm, freq)] = e
        if len(self.s) > self.KEEP:
            for k in sorted(self.s, key=lambda k: self.s[k]["last"])[:len(self.s) - self.KEEP]: del self.s[k]
        return e
    def calls(self): return {k[0] for k in self.s}
    def list(self, limit=60):
        return sorted(self.s.values(), key=lambda e: -e["last"])[:limit]
    def dump(self): return list(self.s.values())
