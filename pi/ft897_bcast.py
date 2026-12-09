"""Broadcast radio for the receive mode: FM and AM stations near you (Wikidata, with the frequency, city and power from each
station's Wikipedia article) and the shortwave broadcasters on the air now (the EiBi schedule, worldwide, updated each season).
A scan of the band with the radio's own S-meter adds what is actually heard here. (The FCC's own station queries refuse
programs since late 2026.)

Where "near you" is comes from a grid square typed in, or else from the operator's call sign: callook.info gives the
licence's latitude and longitude (the FCC's address for it). Nothing is looked up until asked: a lookup sends the call
sign to callook.info, and the position (rounded to about 1 km) to Wikidata.

get(url) -> bytes is passed in (the bridge's own, or a test's); base URLs can be changed for tests."""
import datetime, math, re, time

CALLOOK = "https://callook.info"
WIKIDATA = "https://query.wikidata.org"
WIKIPEDIA = "https://en.wikipedia.org"
EIBI = "http://www.eibispace.de"
UA = "yaesu-netradio/1.0 (amateur radio receiver panel; https://github.com/jwheeler188/yaesu-netradio)"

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


FM_KHZ, AM_KHZ = (87500, 108000), (520, 1710)

def band_of(amount, unit=""):
    """A frequency as Wikidata or Wikipedia gives it -> ("FM", kHz) or ("AM", kHz), or None (not a broadcast band). The unit
    is often wrong (AM stations "in MHz"), so the number decides where it is plain: 87.5-108 is FM MHz, 520-1710 AM kHz."""
    try: v = float(amount)
    except (TypeError, ValueError): return None
    u = (unit or "").lower()
    if 87.5 <= v <= 108: return "FM", round(v * 1000)
    if 520 <= v <= 1710 and "giga" not in u: return "AM", round(v)
    if 87500 <= v <= 108000 and "k" in u: return "FM", round(v)
    if 0.52 <= v <= 1.71 and u.startswith("m"): return "AM", round(v * 1000)
    return None


def wd_url(lat, lon, km, base=WIKIDATA):
    """A Wikidata query: radio stations within km of a point, with their call sign, frequency, place and English
    Wikipedia article."""
    import urllib.parse
    q = f"""SELECT ?s ?sLabel ?call ?amt ?unit ?dist ?placeLabel ?title WHERE {{
 SERVICE wikibase:around {{ ?s wdt:P625 ?loc . bd:serviceParam wikibase:center "Point({lon:.2f} {lat:.2f})"^^geo:wktLiteral .
   bd:serviceParam wikibase:radius "{int(km)}" . bd:serviceParam wikibase:distance ?dist . }}
 ?s wdt:P31/wdt:P279* wd:Q14350 .
 OPTIONAL {{ ?s wdt:P2317 ?call }}
 OPTIONAL {{ ?s p:P2144/psv:P2144 [ wikibase:quantityAmount ?amt ; wikibase:quantityUnit ?unit ] }}
 OPTIONAL {{ ?s wdt:P131 ?place }}
 OPTIONAL {{ ?art schema:about ?s ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?title }}
 SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en" }} }}"""
    return f"{base}/sparql?format=json&query=" + urllib.parse.quote(q)


def _call_of(label):
    m = re.match(r"\s*([KWC][A-Z0-9]{2,3}(?:-(?:FM|AM|LP|LD|HD\d))?)\b", label or "")
    return m.group(1) if m else (label or "").strip()[:20]


def wd_parse(j):
    """Wikidata's answer -> {item: {"call", "title", "km", "place", "band", "khz"}}: one per station, its nearest point,
    the first frequency in a broadcast band (khz None when Wikidata has none)."""
    out = {}
    for b in (j.get("results") or {}).get("bindings", []):
        v = lambda k: (b.get(k) or {}).get("value")
        s = v("s")
        if not s: continue
        try: km = float(v("dist"))
        except (TypeError, ValueError): continue
        r = out.setdefault(s, {"call": "", "title": "", "km": km, "place": "", "band": None, "khz": None})
        r["km"] = min(r["km"], km)
        r["call"] = r["call"] or (v("call") or "").strip() or _call_of(v("sLabel"))
        r["title"] = r["title"] or v("title") or ""
        pl = v("placeLabel") or ""
        if pl and not re.fullmatch(r"Q\d+", pl) and not r["place"]: r["place"] = pl
        if r["khz"] is None and v("amt"):
            f = band_of(v("amt"), "kilo" if (v("unit") or "").endswith("Q3194304") else "mega" if (v("unit") or "").endswith("Q732707") else "")
            if f: r["band"], r["khz"] = f
    return out


def wp_url(titles, base=WIKIPEDIA):
    """Wikipedia: the top section (the infobox) of up to 50 articles."""
    import urllib.parse
    return f"{base}/w/api.php?" + urllib.parse.urlencode({"action": "query", "prop": "revisions", "rvprop": "content", "rvsection": 0,
        "rvslots": "main", "format": "json", "formatversion": 2, "redirects": 1, "titles": "|".join(titles[:50])})


def _plain(t):
    """Wiki markup -> plain text: links, templates such as {{val|50000|u=watts}} and {{ubl|a|b}}, tags and references."""
    t = re.sub(r"<ref[^>]*/>|<ref.*?</ref>|<!--.*?-->", "", t, flags=re.S)
    t = re.sub(r"<br\s*/?>", "; ", t); t = re.sub(r"<[^>]+>", "", t)
    for _ in range(3):
        t = re.sub(r"\{\{\s*val\s*\|\s*([\d.,]+)[^{}]*?u\s*=\s*([a-zA-Z]+)[^{}]*\}\}", r"\1 \2", t, flags=re.I)
        t = re.sub(r"\{\{\s*(?:ubl|unbulleted list|plainlist|hlist|nowrap)\s*\|([^{}]*)\}\}", lambda m: "; ".join(x.strip() for x in m.group(1).split("|") if "=" not in x), t, flags=re.I)
        t = re.sub(r"\{\{\s*(?:frequency|convert)\s*\|([^{}|]*)\|([^{}|]*)[^{}]*\}\}", r"\1 \2", t, flags=re.I)
        t = re.sub(r"\{\{[^{}]*\}\}", "", t)
    t = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", t); t = re.sub(r"'{2,}", "", t)
    return re.sub(r"\s+", " ", t).strip(" ;,")


def _field(text, *names):
    for n in names:
        m = re.search(r"^\s*\|\s*" + n + r"\s*=(.*)$", text, re.M | re.I)
        if m and m.group(1).strip(): return m.group(1)
    return ""


def _watts(t):
    """'50,000 watts' -> '50 kW', '300 watts' -> '300 W' (the rest of the text dropped)."""
    m = re.search(r"([\d.,]+)\s*(k?w(?:atts?)?)\b", t, re.I)
    if not m: return t[:30]
    try: w = float(m.group(1).replace(",", "")) * (1000 if m.group(2).lower().startswith("k") else 1)
    except ValueError: return t[:30]
    return f"{w / 1000:g} kW" if w >= 1000 else f"{w:g} W"


def wp_parse(j):
    """Wikipedia's answer -> {title asked for: {"band", "khz", "city", "power", "night"}} from each article's infobox."""
    q = j.get("query") or {}; back = {}
    for k in ("normalized", "redirects"):
        for x in q.get(k, []): back[x["to"]] = back.get(x["from"], x["from"])
    out = {}
    for p in q.get("pages", []):
        rv = (p.get("revisions") or [{}])[0]; t = ((rv.get("slots") or {}).get("main") or {}).get("content") or rv.get("content") or ""
        if not t: continue
        fq = _plain(_field(t, "frequency"))
        m = re.search(r"([\d.]+)\s*(khz|mhz|kilohertz|megahertz)?", fq, re.I)
        f = band_of(m.group(1), (m.group(2) or "").lower().replace("kilohertz", "khz").replace("megahertz", "mhz").replace("khz", "kilo").replace("mhz", "mega")) if m else None
        city = _plain(_field(t, "city", "city_of_license", "licensing_authority_city", "area"))[:40]
        pw = _plain(_field(t, "erp", "power"))
        day = re.search(r"([\d.,]+\s*k?w\w*)\s*\(?\s*(?:day|daytime)", pw, re.I); night = re.search(r"([\d.,]+\s*k?w\w*)\s*\(?\s*(?:night|nighttime)", pw, re.I)
        title = p.get("title", "")
        out[back.get(title, title)] = {"band": f[0] if f else None, "khz": f[1] if f else None, "city": city,
                                       "power": _watts(day.group(1) if day else pw) if pw else "", "night": _watts(night.group(1)) if night else None}
    return out


def merge(wd, wp, km_fm=100, km_am=160):
    """Wikidata's stations with what their articles add -> the FM and AM lists as before: [{"band", "khz", "call", "city",
    "km", "power", "night"}], nearest first; stations with no frequency in either are left out."""
    fm, am = [], []; seen = set()
    for r in wd.values():
        a = wp.get(r["title"]) or {}
        band, khz = (r["band"], r["khz"]) if r["khz"] else (a.get("band"), a.get("khz"))
        if not khz or (band, khz, r["call"]) in seen or r["km"] > (km_fm if band == "FM" else km_am): continue
        seen.add((band, khz, r["call"]))
        x = {"band": band, "khz": khz, "call": r["call"], "city": a.get("city") or r["place"], "km": round(r["km"]),
             "power": a.get("power") or "", "night": a.get("night") if band == "AM" else None}
        if band == "AM" and x["night"] is None: x["night"] = x["power"]
        (fm if band == "FM" else am).append(x)
    for L in (fm, am): L.sort(key=lambda x: (x["km"], x["khz"]))
    return fm, am


# ---- the band scan: the radio's S-meter at each channel
SCAN = {"FM": (88100, 107900, 200), "AM": (530, 1700, 10)}        # kHz: first, last, step (US channels)

def scan_steps(band):
    a, b, s = SCAN[band]; return list(range(a, b + 1, s))


def scan_mark(L, levels, band):
    """The S-meter readings of a scan (kHz -> raw 0-15) on a station list: each listed station gets "heard" (the reading,
    or None if it was not above the band's noise), and strong channels that aren't listed are added with no call sign."""
    if not levels: return L
    vals = sorted(levels.values()); floor = vals[len(vals) // 2]; need = floor + 2
    out = []
    for r in L:
        v = levels.get(int(r["khz"])); out.append(dict(r, heard=v if v is not None and v >= need else None))
    listed = {int(r["khz"]) for r in L}
    for k, v in levels.items():
        if v >= need and k not in listed:
            out.append({"band": band, "khz": k, "call": "", "city": "not in the list", "km": None, "power": "", "night": None, "heard": v})
    out.sort(key=lambda r: (r["heard"] is None, -(r["heard"] or 0), r["km"] if r["km"] is not None else 9e9))
    return out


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
