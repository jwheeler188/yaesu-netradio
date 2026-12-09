"""W5PL FT-897D network radio - the mode scheduler's timetable (no radio here: the bridge does the switching).

Entries run every day (or on chosen weekdays) from a UTC time for some minutes. At any moment the entry whose window covers
now and started most recently is the one that should run, so a long entry (APRS all day) is interrupted by a short one inside
it (a weather chart at 06:05) and comes back afterwards. Receive mode that is only listening is taken over at any time;
anything else the operator is doing is taken over only after the panels warned 10 and 5 minutes ahead and nobody skipped
the run, and only what can be put back afterwards (transmitting, Winlink, packet and outside apps are left alone: the slot
is skipped after a grace time).
"""
import datetime, os, re

KINDS = {"fax": "Weather fax", "navtex": "NAVTEX", "clock": "Radio clock (WWV)", "wspr": "WSPR", "aprs": "APRS"}
TRANSMITS = {"aprs"}                          # kinds that transmit: they need a frequency where automatic control is allowed
GRACE_S = 300                                 # a slot waits this long for a busy radio, then it is skipped
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# "auto" for a fax station: the lower frequency at night, the higher by day (UTC hours of daylight on the US Gulf coast)
FAX_AUTO = {"New Orleans NMG": (8503.9, 4317.9), "Point Reyes NMC": (12786.0, 8682.0), "Boston NMF": (9110.0, 6340.5),
            "Kodiak NOJ": (8459.0, 4298.0), "Honolulu KVM70": (11090.0, 9982.5),
            "Northwood GYA": (8040.0, 4610.0), "Hamburg DDK": (13882.5, 7880.0), "Tokyo JMH": (13988.5, 7795.0),
            "Valparaiso CBV": (17146.4, 8677.0), "Punta Arenas CBM": (8696.0, 4322.0), "Seoul HLL2": (9165.0, 5857.5),
            "Charleville VMC": (13920.0, 11030.0), "Wiluna VMW": (15615.0, 10555.0)}
# frequencies a station uses only part of the day (UTC, from NOAA's schedules); the others are on at every broadcast
FAX_ON = {("Boston NMF", 4235.0): ("02:30", "10:39"), ("Boston NMF", 12750.0): ("14:00", "22:39"),
          ("New Orleans NMG", 17146.4): ("12:00", "20:45"), ("Point Reyes NMC", 4346.0): ("01:40", "16:08"),
          ("Point Reyes NMC", 22527.0): ("18:40", "23:56"), ("Honolulu KVM70", 9982.5): ("05:19", "15:56"),
          ("Honolulu KVM70", 16135.0): ("17:19", "03:56"),
          ("Northwood GYA", 2618.5): ("22:00", "05:00"), ("Northwood GYA", 11086.5): ("06:00", "20:00"),
          ("Seoul HLL2", 3585.0): ("12:00", "23:59"), ("Seoul HLL2", 13570.0): ("00:00", "12:00"),
          ("Charleville VMC", 2628.0): ("09:00", "19:00"), ("Charleville VMC", 20469.0): ("19:00", "09:00"),
          ("Wiluna VMW", 5755.0): ("11:00", "21:00"), ("Wiluna VMW", 18060.0): ("21:00", "11:00")}
def on_air(station, khz, now):
    w = FAX_ON.get((station, float(khz)))
    if not w: return True
    t = now.strftime("%H:%M"); a, b = w
    return a <= t <= b if a <= b else (t >= a or t <= b)
def daytime(hour): return 13 <= hour < 23
LEARN_TRIES, LEARN_GOOD = 5, 30          # a frequency's record counts after 5 tries; a mean clean % of 30 or more is "works"
def fax_khz(e, now, rel=None, known=None):
    """The frequency for an entry: its own, or for "auto": the one that has worked best at this hour (known: {kHz: (mean
    clean %, tries)} from the reception log), else the best predicted one on the air now (rel: {kHz: 0..1} from VOACAP)
    among those not known to fail, else the station's lower frequency at night and the higher one by day."""
    return fax_pick(e, now, rel, known)[0]
def fax_pick(e, now, rel=None, known=None):
    """-> (kHz, why: "" / "learned" / "predicted" / "day/night")"""
    if e.get("khz") != "auto": return float(e["khz"]), ""
    st = e.get("station")
    K = {k: v for k, v in (known or {}).items() if v[1] >= LEARN_TRIES and on_air(st, k, now)}
    works = {k: v[0] for k, v in K.items() if v[0] >= LEARN_GOOD}
    if works: return max(works, key=works.get), "learned"
    fails = set(K)                                       # tried enough and never worked here at this hour: try the others first
    if rel:
        on = {k: v for k, v in rel.items() if on_air(st, k, now) and k not in fails}
        if on and max(on.values()) > 0: return max(on, key=on.get), "predicted"
    r = fax_dn(st, now)
    if r in fails:
        other = [k for k in (rel or {}) if on_air(st, k, now) and k not in fails]
        if other: return other[0], "day/night"
    return r, "day/night"
def fax_dn(st, now):
    """The station's lower frequency at night, the higher one by day (whichever is on the air)."""
    d, n = FAX_AUTO.get(st, (8503.9, 4317.9))
    k = d if daytime(now.hour) else n
    return k if on_air(st, k, now) else (n if k == d else d)

# FCC 97.221(b): automatically controlled digital stations below 6 m only in these segments (MHz). Elsewhere below 50 MHz
# 97.221(c) allows it only when answering a station under local or remote control, at most 500 Hz wide: a timetable
# doesn't answer anyone, so a scheduled transmitting entry must be in one of these, or on 6 m and up.
AUTO_HF = ((3.585, 3.600), (7.100, 7.105), (10.140, 10.150), (14.0950, 14.0995), (14.1005, 14.112), (18.105, 18.110),
           (21.090, 21.100), (24.925, 24.930), (28.120, 28.189))
def rule_check(kind, hz):
    """-> "" if the entry may run unattended, else why not."""
    if kind not in TRANSMITS: return ""
    if not hz: return "the transmit frequency is not known"
    mhz = hz / 1e6
    if mhz >= 50 or any(lo <= mhz <= hi for lo, hi in AUTO_HF): return ""
    return (f"{mhz:.4f} MHz is outside the FCC 97.221(b) automatic-control segments (below 6 m only e.g. 7.100-7.105, "
            "14.0950-14.0995 MHz): choose Remote control, or tick Proceed (operator override)")
CONTROLS = ("auto", "remote")
def control_check(e, hz):
    """A transmitting entry's control: -> (why it may not run or "", how it runs: "", "remote control" or "operator override").
    Remote: the control operator monitors the station, so no segment check. Automatic: the 97.221(b) segments, unless the
    control operator ticked Proceed (override)."""
    if e.get("what") not in TRANSMITS: return "", ""
    if not hz: return "the transmit frequency is not known", ""
    if e.get("control") == "remote": return "", "remote control"
    why = rule_check(e["what"], hz)
    if why and e.get("override"): return "", "operator override"
    return why, ""
def needs_ack(e, hz):
    """True if the control operator must confirm this entry (Remote, or an override that is actually used)."""
    return e.get("what") in TRANSMITS and (e.get("control") == "remote" or control_check(e, hz)[1] == "operator override")

def new_id(): return os.urandom(4).hex()
# New Orleans (the default: the Gulf), surface analyses and the forecast blocks; Point Reyes off until chosen.
# Times from NOAA's hfgulf.txt / hfreyes.txt (dated 2024 / 2023): editable. The New Orleans analyses start 2 minutes before the
# test pattern NOAA sends at 00:00, 06:00, 12:00 and 18:00 (5 minutes before each analysis): a slot that hears no test pattern
# shows quickly whether the station is on the air at all. (Until 2026-11-30 they started at the analysis itself, xx:05.)
OLD_UTC = {("New Orleans NMG", "00:05"): "23:58", ("New Orleans NMG", "06:05"): "05:58", ("New Orleans NMG", "12:05"): "11:58",
           ("New Orleans NMG", "18:05"): "17:58"}
DEFAULTS = [
    {"name": "New Orleans surface analyses", "what": "fax", "station": "New Orleans NMG", "khz": "auto", "utc": "23:58", "minutes": 37},
    {"name": "New Orleans surface analyses", "what": "fax", "station": "New Orleans NMG", "khz": "auto", "utc": "05:58", "minutes": 37},
    {"name": "New Orleans forecasts", "what": "fax", "station": "New Orleans NMG", "khz": "auto", "utc": "06:55", "minutes": 95},
    {"name": "New Orleans surface analyses", "what": "fax", "station": "New Orleans NMG", "khz": "auto", "utc": "11:58", "minutes": 37},
    {"name": "New Orleans surface analyses", "what": "fax", "station": "New Orleans NMG", "khz": "auto", "utc": "17:58", "minutes": 37},
    {"name": "New Orleans forecasts", "what": "fax", "station": "New Orleans NMG", "khz": "auto", "utc": "18:55", "minutes": 95},
    {"name": "Point Reyes analyses", "what": "fax", "station": "Point Reyes NMC", "khz": "auto", "utc": "03:05", "minutes": 65, "on": False},
    {"name": "Point Reyes analyses", "what": "fax", "station": "Point Reyes NMC", "khz": "auto", "utc": "15:05", "minutes": 65, "on": False},
]
def default_key(e):
    """(what, station, utc) as the defaults list knows it: an entry still at an old default time counts as that default."""
    st = e.get("station"); return e["what"], st, OLD_UTC.get((st, e["utc"]), e["utc"])
def defaults():
    return [dict({"id": new_id(), "on": True, "days": list(range(7)), "only_idle": True}, **d) for d in DEFAULTS]

def clean(x, fax_stations, freqs):
    """One entry from the panel -> the entry, or ValueError(why). fax_stations: names; freqs: {kind: [kHz, ...]} allowed."""
    if not isinstance(x, dict): raise ValueError("bad entry")
    what = x.get("what")
    if what not in KINDS: raise ValueError("choose what to run")
    t = str(x.get("utc") or "")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t): raise ValueError(f"{t or 'no time'}: give the start as HH:MM UTC")
    m = x.get("minutes")
    if not isinstance(m, (int, float)) or isinstance(m, bool) or not 1 <= m <= 1440: raise ValueError("the length is 1 to 1440 minutes")
    days = x.get("days", list(range(7)))
    if not isinstance(days, list) or not days or any(d not in range(7) for d in days): raise ValueError("choose at least one day")
    e = {"id": re.sub(r"[^0-9a-z]", "", str(x.get("id") or ""))[:12] or new_id(), "on": x.get("on") is not False, "what": what,
         "name": str(x.get("name") or KINDS[what]).strip()[:60] or KINDS[what], "utc": t, "minutes": int(m), "days": sorted(set(days)),
         "only_idle": True}
    if what == "fax":
        if x.get("station") not in fax_stations: raise ValueError("choose a fax station")
        e["station"] = x["station"]
        k = x.get("khz", "auto")
        if k != "auto" and not (isinstance(k, (int, float)) and any(abs(k - f) < 0.05 for f in freqs.get(x["station"], ()))):
            raise ValueError(f"{k} kHz is not one of {x['station']}'s frequencies")
        e["khz"] = k if k == "auto" else float(k)
        e["scan"] = x.get("scan") is not False          # at the test pattern: try the station's frequencies, keep the best
    elif what in ("navtex", "clock", "wspr"):
        k = x.get("khz")
        if not isinstance(k, (int, float)) or not any(abs(k - f) < 0.05 for f in freqs.get(what, ())): raise ValueError("choose a frequency")
        e["khz"] = float(k)
    if what in TRANSMITS:
        e["control"] = x.get("control") if x.get("control") in CONTROLS else "auto"
        e["override"] = e["control"] == "auto" and x.get("override") is True
        a = x.get("ack")                         # (kept from schedule.json; the bridge sets it, never the panel)
        if isinstance(a, dict) and isinstance(a.get("call"), str): e["ack"] = {k: str(a.get(k) or "")[:40] for k in ("call", "date", "by")}
    return e

def _starts(e, now):
    """The starts of e's windows that may cover now or come within a day: yesterday, today, tomorrow (UTC)."""
    h, mi = map(int, e["utc"].split(":"))
    base = now.replace(hour=h, minute=mi, second=0, microsecond=0)
    for d in (-1, 0, 1):
        s = base + datetime.timedelta(days=d)
        if s.weekday() in e["days"]: yield s
def key(e, start): return f"{e['id']}@{start:%Y-%m-%dT%H:%M}"
def end_of(e, start): return start + datetime.timedelta(minutes=e["minutes"])

def target(entries, now, status):
    """-> (entry, start) that should run now, or None. Windows already finished with (skipped, taken over, done) don't count."""
    best = None
    for i, e in enumerate(entries):
        if not e["on"]: continue
        for s in _starts(e, now):
            if s <= now < end_of(e, s) and status.get(key(e, s), {}).get("state") not in ("skipped", "taken", "done", "refused"):
                if best is None or (s, i) >= (best[1], best[2]): best = (e, s, i)
    return (best[0], best[1]) if best else None

def tp_due(start):
    """The top of the hour a fax window starting 1-3 minutes before it would hear a test pattern at (New Orleans sends one
    at 00, 06, 12 and 18 UTC, five minutes before each analysis), or None. (Not 5 minutes before: the forecast blocks
    start at :55 and their charts can begin on the hour, with no test pattern to scan.)"""
    h = start.replace(minute=0, second=0, microsecond=0) + datetime.timedelta(hours=1)
    return h if 0 < (h - start).total_seconds() <= 180 else None

def scan_pick(res, ok_db=6.0):
    """The test pattern scan's scores {kHz: dB or None} -> the frequency to stay on, or None if nothing stands out from
    the noise: the best at ok_db or more, or 3 dB or more and 3 dB above the worst (band noise reads about 0 dB)."""
    sc = {k: v for k, v in res.items() if v is not None}
    if not sc: return None
    best = max(sc, key=sc.get); lo = min(sc.values())
    return best if sc[best] >= ok_db or (sc[best] >= 3.0 and (len(sc) == 1 or sc[best] - lo >= 3.0)) else None

WARN_S = 600                                  # the panels warn 10 and 5 minutes before a start
def upcoming(entries, now, status, within=WARN_S):
    """-> (entry, start) of the next window that starts within `within` seconds and isn't skipped already, or None."""
    best = None
    for e in entries:
        if not e["on"]: continue
        for s in _starts(e, now):
            if 0 < (s - now).total_seconds() <= within and status.get(key(e, s), {}).get("state") not in ("skipped", "taken", "done", "refused"):
                if best is None or s < best[1]: best = (e, s)
    return best

def timeline(entries, now, status, hours=24):
    """Every window that ends after now and starts within `hours`, in order, with what happened or will."""
    out = []
    for e in entries:
        if not e["on"]: continue
        for s in _starts(e, now):
            if end_of(e, s) > now and s < now + datetime.timedelta(hours=hours):
                k = key(e, s); st_ = status.get(k, {})
                out.append({"key": k, "id": e["id"], "name": e["name"], "what": e["what"], "start": s.strftime("%Y-%m-%dT%H:%MZ"),
                            "end": end_of(e, s).strftime("%Y-%m-%dT%H:%MZ"), "state": st_.get("state", "now" if s <= now else "later"),
                            "note": st_.get("note", "")})
    return sorted(out, key=lambda r: r["start"])
