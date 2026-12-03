"""Broadcast radio for the receive mode: FM and AM stations near you (the FCC's public station databases, US only) and the
shortwave broadcasters on the air now (the EiBi schedule, worldwide, updated each season).

Where "near you" is comes from a grid square typed in, or else from the operator's call sign: callook.info gives the
licence's latitude and longitude (the FCC's address for it). Nothing is looked up until asked: a lookup sends the call
sign to callook.info, and the position (rounded to about 1 km) to the FCC.

get(url) -> bytes is passed in (the bridge's own, or a test's); base URLs can be changed for tests."""
import datetime, math, re, time

CALLOOK = "https://callook.info"
FCC = "https://transition.fcc.gov"
EIBI = "http://www.eibispace.de"
UA = "yaesu-netradio"

# shortwave broadcast bands (kHz): the EiBi list also has utility stations, time signals and the like outside them
SW_BANDS = [(2300, 2495), (3200, 3400), (3900, 4000), (4750, 5060), (5730, 6295), (7200, 7600), (9250, 9990), (11500, 12160),
            (13570, 13870), (15000, 15850), (17480, 17900), (18900, 19020), (21450, 21850), (25670, 26100)]
LANGS = {"E": "English", "S": "Spanish", "F": "French", "P": "Portuguese", "A": "Arabic", "R": "Russian", "C": "Chinese",
         "M": "Mandarin", "D": "German", "J": "Japanese", "K": "Korean", "I": "Italian", "Fa": "Farsi", "T": "Thai",
         "Vn": "Vietnamese", "In": "Indonesian", "Hi": "Hindi", "Ur": "Urdu", "Tu": "Turkish", "Sw": "Swahili", "Ha": "Hausa",
         "Am": "Amharic", "Be": "Bengali", "Ta": "Tamil", "Uk": "Ukrainian", "B": "Burmese", "Pas": "Pashto", "Dar": "Dari",
         "-CW": "Morse", "-TS": "time signal", "-MX": "music", "Om": "Oromo", "So": "Somali", "Ti": "Tigrinya"}


def grid_ok(g): return bool(re.fullmatch(r"[A-Ra-r]{2}\d{2}([A-Xa-x]{2})?", g or ""))


def grid_latlon(g):
    """A 4- or 6-character Maidenhead grid square -> (lat, lon) of its centre."""
    if not grid_ok(g): raise ValueError(f"{g or 'nothing'}: give a grid square such as FN31 or FN31pr")
    g = g[:2].upper() + g[2:4] + g[4:6].lower()
    lon = (ord(g[0]) - 65) * 20 - 180 + int(g[2]) * 2; lat = (ord(g[1]) - 65) * 10 - 90 + int(g[3])
    if len(g) == 6: lon += (ord(g[4]) - 97) * 5 / 60 + 2.5 / 60; lat += (ord(g[5]) - 97) * 2.5 / 60 + 1.25 / 60
    else: lon += 1; lat += 0.5
    return round(lat, 4), round(lon, 4)


def latlon_grid(lat, lon):
    lon += 180; lat += 90
    return (chr(65 + int(lon // 20)) + chr(65 + int(lat // 10)) + str(int(lon % 20 // 2)) + str(int(lat % 10))
            + chr(97 + int(lon % 2 * 12)) + chr(97 + int(lat % 1 * 24)))


def lookup_call(call, get, base=CALLOOK):
    """-> {"lat", "lon", "grid", "where"} from the call sign's licence (callook.info), or ValueError(why)."""
    call = (call or "").strip().upper().split("-")[0]
    if not re.fullmatch(r"[A-Z0-9]{3,7}", call): raise ValueError("no call sign to look up: enter one (or a grid square)")
    import json
    try: j = json.loads(get(f"{base}/{call}/json"))
    except ValueError: raise ValueError("callook.info gave an answer that could not be read")
    if j.get("status") != "VALID": raise ValueError(f"{call}: callook.info has no licence for it (US calls only)")
    loc = j.get("location") or {}
    try: lat, lon = float(loc["latitude"]), float(loc["longitude"])
    except (KeyError, TypeError, ValueError): raise ValueError(f"{call}: the licence has no location")
    a = j.get("address") or {}
    return {"lat": lat, "lon": lon, "grid": loc.get("gridsquare") or latlon_grid(lat, lon), "where": str(a.get("line2") or "").strip()[:60]}


def _dms(v):
    v = abs(v); d = int(v); m = int((v - d) * 60); s = round(((v - d) * 60 - m) * 60, 1)
    return d, m, s


def fcc_url(kind, lat, lon, km, base=FCC):
    """The FCC FM or AM Query for licensed stations within km of a point, as pipe-separated text."""
    (la, lm, ls), (oa, om, os_) = _dms(lat), _dms(lon)
    where = (f"&dist={int(km)}&dlat2={la}&mlat2={lm}&slat2={ls:g}&NS={'N' if lat >= 0 else 'S'}"
             f"&dlon2={oa}&mlon2={om}&slon2={os_:g}&EW={'W' if lon < 0 else 'E'}&size=9&list=4")
    if kind == "FM": return f"{base}/fcc-bin/fmq?freq=0.0&fre2=107.9&serv=FM&status=LIC{where}"
    return f"{base}/fcc-bin/amq?freq=530&fre2=1700&type=0{where}"


def fcc_parse(text, kind):
    """The FCC's pipe-separated answer -> [{"band", "khz", "call", "city", "km", "power", "night"}], nearest first; an AM
    station's day and night records become one ("night": its night power). Fields: 1 call, 2 frequency, 5 (AM) DAY / NIG,
    9 status, 10 city, 11 state, 14 power; the distance is the "... km" field."""
    out = {}
    for ln in text.splitlines():
        f = [x.strip() for x in ln.split("|")]
        if len(f) < 16 or not f[1]: continue
        m = re.search(r"\|\s*([\d.]+) km\s*\|", ln)
        try: fr = float(f[2].split()[0])
        except (ValueError, IndexError): continue
        if not m or f[9] not in ("LIC", "STA"): continue
        khz = round(fr * 1000) if kind == "FM" else fr
        call = f[1]; pw = re.sub(r"\.?\s+", " ", f[14]).strip()
        r = out.setdefault((call, khz), {"band": kind, "khz": khz, "call": call, "city": f"{f[10].title()}, {f[11]}",
                                         "km": round(float(m.group(1))), "power": "", "night": None})
        if kind == "AM" and f[5] == "NIG": r["night"] = pw
        elif not r["power"]: r["power"] = pw
    L = list(out.values())
    for r in L:
        if r["band"] == "AM" and r["night"] is None: r["night"] = r["power"]       # (no separate night record: the same)
    L.sort(key=lambda r: (r["km"], r["khz"]))
    return L


def season(now):
    """EiBi's season file for a date: A (late March to late October) or B, with the year it starts."""
    d = now.date() if isinstance(now, datetime.datetime) else now
    def last_sunday(y, m):
        x = datetime.date(y, m + 1, 1) - datetime.timedelta(days=1)
        return x - datetime.timedelta(days=(x.weekday() + 1) % 7)
    a0, b0 = last_sunday(d.year, 3), last_sunday(d.year, 10)
    if a0 <= d < b0: return f"a{d.year % 100:02d}"
    return f"b{(d.year if d >= b0 else d.year - 1) % 100:02d}"


def eibi_parse(text):
    """EiBi's CSV -> [{"khz", "on": (minute from, minute to), "days", "station", "lang", "target"}] in the broadcast bands."""
    out = []
    for ln in text.splitlines()[1:]:
        f = ln.split(";")
        if len(f) < 7: continue
        try: khz = float(f[0])
        except ValueError: continue
        if not any(lo <= khz <= hi for lo, hi in SW_BANDS): continue
        m = re.fullmatch(r"(\d{2})(\d{2})-(\d{2})(\d{2})", f[1].strip())
        if not m: continue
        a, b = int(m.group(1)) * 60 + int(m.group(2)), int(m.group(3)) * 60 + int(m.group(4))
        out.append({"khz": khz, "on": (a, b), "days": f[2].strip(), "station": f[4].strip()[:40], "lang": f[5].strip(),
                    "target": f[6].strip()})
    return out


DAYN = {"Mo": 1, "Tu": 2, "We": 3, "Th": 4, "Fr": 5, "Sa": 6, "Su": 7}
def _day_ok(days, wd):
    """EiBi's days: "" every day, digits 1 (Monday) to 7, or "Mo-Fr", "Sa,Su" and the like; anything else counts as on."""
    d = days.strip()
    if not d: return True
    if re.fullmatch(r"[1-7]+", d): return str(wd) in d
    m = re.fullmatch(r"(Mo|Tu|We|Th|Fr|Sa|Su)-(Mo|Tu|We|Th|Fr|Sa|Su)", d)
    if m:
        a, b = DAYN[m.group(1)], DAYN[m.group(2)]
        return a <= wd <= b if a <= b else wd >= a or wd <= b
    parts = re.findall(r"Mo|Tu|We|Th|Fr|Sa|Su", d)
    if parts and re.fullmatch(r"((Mo|Tu|We|Th|Fr|Sa|Su)[,/ ]?)+", d): return wd in [DAYN[p] for p in parts]
    return True


def on_air(L, now, lang=""):
    """The shortwave stations on the air at this UTC time (and in this language, if given), by frequency, one line per
    frequency and station."""
    t = now.hour * 60 + now.minute; wd = now.isoweekday(); seen = set(); out = []
    for r in L:
        a, b = r["on"]
        live = (a <= t < b) if a < b else (t >= a or t < b) if a != b else True
        if not live or not _day_ok(r["days"], wd): continue
        if lang and r["lang"] != lang: continue
        k = (r["khz"], r["station"])
        if k in seen: continue
        seen.add(k)
        out.append({"band": "SW", "khz": r["khz"], "call": r["station"], "lang": LANGS.get(r["lang"], r["lang"]), "target": r["target"],
                    "until": f"{b // 60 % 24:02d}{b % 60:02d}"})
    out.sort(key=lambda r: r["khz"])
    return out
