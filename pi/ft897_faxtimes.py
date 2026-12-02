"""Which chart a weather fax is: each station's broadcast timetable (NOAA's radiofax schedule files), and the chart
on the air at a given time. The timetables are built in, and refreshed from NOAA about once a week (kept in a cache
file; a download that doesn't read as a timetable is ignored, so the last good one stays)."""
import json, os, re, threading, time, urllib.request

URL = "https://tgftp.nws.noaa.gov/fax/"
FILES = {"Boston NMF": "hfmarsh.txt", "New Orleans NMG": "hfgulf.txt", "Point Reyes NMC": "hfreyes.txt",
         "Kodiak NOJ": "hfak.txt", "Honolulu KVM70": "hfhi.txt"}
EVERY = 7 * 86400                                   # refresh about once a week
RETRY = 6 * 3600                                    # after a failed download

def parse(text):
    """A NOAA schedule file -> [(minute of the UTC day, chart name)], sorted. Lines look like
    "0325/1525  SURFACE ANALYSIS (PART 1 NE ATLANTIC)    120/576 ..." ("----" for a time not used)."""
    T = {}
    for ln in text.splitlines():
        m = re.match(r"^\s*((?:\d{4}|-{4})(?:\s*/\s*(?:\d{4}|-{4}))*)\s+(.+?)\s+\d{2,3}/\d{3}\b", ln)
        if not m: continue
        title = re.sub(r"\s+", " ", m.group(2)).replace("*", "").strip()
        for t in re.split(r"\s*/\s*", m.group(1)):
            if t.isdigit() and int(t[:2]) < 24 and int(t[2:]) < 60: T[int(t[:2]) * 60 + int(t[2:])] = title
    for k, v in list(T.items()):                    # "(REBROADCAST OF 0325/1525 NE ATLANTIC)": named after the chart it repeats
        r = re.match(r"\(?REBROADCAST OF ([\d/ ]+)", v)
        if r:
            base = next((T[x] for x in (int(y[:2]) * 60 + int(y[2:]) for y in re.findall(r"\d{4}", r.group(1)))
                         if x in T and "REBROADCAST" not in T[x]), None)
            if base: T[k] = base + " (rebroadcast)"
    return sorted(T.items())

BUILTIN = {                                         # from NOAA's files as of November 2026
    "Boston NMF": [
        (150, "TEST PATTERN"), (153, "PRELIMINARY SURFACE ANALYSIS"), (163, "BROADCAST SCHEDULE (PART 1)"),
        (174, "BROADCAST SCHEDULE (PART 2)"), (185, "REQUEST FOR COMMENTS"), (195, "WIND/WAVE ANALYSIS"),
        (205, "SURFACE ANALYSIS (PART 1 NE ATLANTIC)"), (218, "SURFACE ANALYSIS (PART 2 NW ATLANTIC)"),
        (231, "SATELLITE IMAGE"), (242, "SURFACE ANALYSIS (PART 1 NE ATLANTIC) (rebroadcast)"),
        (255, "SURFACE ANALYSIS (PART 2 NW ATLANTIC) (rebroadcast)"), (268, "500MB ANALYSIS"),
        (278, "ICE CHART (REBROADCAST)"), (292, "CYCLONE DANGER AREA or HIGH WIND/WAVES"), (465, "TEST PATTERN"),
        (475, "PRELIMINARY SURFACE ANALYSIS"), (485, "24HR SURFACE FORECAST"), (495, "24HR WIND/WAVE FORECAST"),
        (505, "24HR 500MB FORECAST"), (515, "36HR 500MB FORECAST"), (525, "48HR SURFACE FORECAST"),
        (535, "48HR WIND/WAVE FORECAST"), (545, "48HR 500MB FORECAST"), (555, "48HR WAVE PERIOD FORECAST"),
        (565, "SURFACE ANALYSIS (PART 1 NE ATLANTIC)"), (578, "SURFACE ANALYSIS (PART 2 NW ATLANTIC)"),
        (591, "SATELLITE IMAGE"), (602, "SURFACE ANALYSIS (PART 1 NE ATLANTIC) (rebroadcast)"),
        (615, "SURFACE ANALYSIS (PART 2 NW ATLANTIC) (rebroadcast)"), (628, "CYCLONE DANGER AREA or HIGH WIND/WAVES"),
        (639, "REBROADCAST/N American Ice Service Chart"), (840, "TEST PATTERN"), (845, "BROADCAST SCHEDULE (PART 1)"),
        (860, "BROADCAST SCHEDULE (PART 2)"), (873, "REQUEST FOR COMMENTS"), (883, "PRODUCT NOTICE BULLETIN"),
        (893, "PRELIMINARY SURFACE ANALYSIS"), (903, "SATELLITE IMAGE"), (915, "WIND/WAVE ANALYSIS"),
        (925, "SURFACE ANALYSIS (PART 1 NE ATLANTIC)"), (938, "SURFACE ANALYSIS (PART 2 NW ATLANTIC)"),
        (960, "ICE CHART (REBROADCAST)"), (1040, "TEST PATTERN"),
        (1043, "SURFACE ANALYSIS (PART 1 NE ATLANTIC) (rebroadcast)"),
        (1056, "SURFACE ANALYSIS (PART 2 NW ATLANTIC) (rebroadcast)"), (1069, "500MB ANALYSIS"),
        (1079, "SEA STATE ANALYSIS"), (1090, "24HR SURFACE FORECAST"),
        (1104, "CYCLONE DANGER AREA or HIGH WIND/WAVES"), (1115, "24HR WIND/WAVE FORECAST"),
        (1135, "24HR 500MB FORECAST"), (1145, "36HR 500MB FORECAST"), (1155, "96HR SURFACE FORECAST"),
        (1165, "96HR WIND/WAVE FORECAST"), (1175, "96HR 500MB FORECAST"), (1185, "96HR WAVE PERIOD FORECAST"),
        (1195, "48HR SURFACE FORECAST"), (1205, "48HR WIND/WAVE FORECAST"), (1215, "48HR 500MB FORECAST"),
        (1225, "48HR WAVE PERIOD FORECAST"), (1235, "PRELIMINARY SURFACE ANALYSIS"), (1245, "72HR SURFACE FORECAST"),
        (1255, "72HR WIND/WAVE FORECAST"), (1265, "72HR 500MB FORECAST"), (1275, "72HR WAVE PERIOD FORECAST"),
        (1285, "SURFACE ANALYSIS (PART 1 NE ATLANTIC)"), (1298, "SURFACE ANALYSIS (PART 2 NW ATLANTIC)"),
        (1311, "SATELLITE IMAGE"), (1322, "SURFACE ANALYSIS (PART 1 NE ATLANTIC) (rebroadcast)"),
        (1335, "SURFACE ANALYSIS (PART 2 NW ATLANTIC) (rebroadcast)"),
        (1348, "CYCLONE DANGER AREA or HIGH WIND/WAVES"), (1359, "REBROADCAST/N American Ice Service Chart"),
    ],
    "New Orleans NMG": [
        (0, "TEST PATTERN"), (5, "U.S./TROPICAL SURFACE ANALYSIS (W HALF)"),
        (20, "TROPICAL SURFACE ANALYSIS (E HALF)"), (35, "24 HR WIND/WAVE FORECAST (rebroadcast)"),
        (45, "48 HR WIND/WAVE FORECAST (rebroadcast)"), (55, "72 HR WIND/WAVE FORECAST (rebroadcast)"),
        (65, "24 HR SURFACE FORECAST (rebroadcast)"), (75, "48 HR SURFACE FORECAST (rebroadcast)"),
        (85, "72 HR SURFACE FORECAST (rebroadcast)"), (95, "CYCLONE DANGER AREA or HIGH WIND/WAVES"),
        (110, "72 HR WAVE PERIOD/SWELL DIRECTION (rebroadcast)"), (120, "GOES IR TROPICAL SATELLITE IMAGE"),
        (135, "SEA STATE ANALYSIS"), (145, "REQUEST FOR COMMENTS/PRODUCT NOTICE"),
        (165, "HIGH SEAS FORECAST (IN ENGLISH)"), (360, "TEST PATTERN"),
        (365, "U.S./TROPICAL SURFACE ANALYSIS (W HALF)"), (380, "TROPICAL SURFACE ANALYSIS (E HALF)"),
        (395, "48 HR WAVE PERIOD/SWELL DIRECTION"), (405, "SEA STATE ANALYSIS (rebroadcast)"),
        (415, "24 HR SURFACE FORECAST"), (425, "48 HR SURFACE FORECAST"), (435, "72 HR SURFACE FORECAST"),
        (445, "24 HR WIND/WAVE FORECAST"), (455, "CYCLONE DANGER AREA or HIGH WIND/WAVES"),
        (470, "48 HR WIND/WAVE FORECAST"), (480, "GOES IR TROPICAL SATELLITE IMAGE"),
        (495, "72 HR WIND/WAVE FORECAST"), (505, "72 HR WAVE PERIOD/SWELL DIRECTION"),
        (515, "SEA STATE ANALYSIS (rebroadcast)"), (525, "HIGH SEAS FORECAST (IN ENGLISH)"), (720, "TEST PATTERN"),
        (725, "U.S./TROPICAL SURFACE ANALYSIS (W HALF)"), (740, "TROPICAL SURFACE ANALYSIS (E HALF)"),
        (755, "24 HR WIND/WAVE FORECAST (rebroadcast)"), (765, "48 HR WIND/WAVE FORECAST (rebroadcast)"),
        (775, "72 HR WIND/WAVE FORECAST (rebroadcast)"), (785, "24 HR SURFACE FORECAST (rebroadcast)"),
        (795, "48 HR SURFACE FORECAST (rebroadcast)"), (805, "72 HR SURFACE FORECAST (rebroadcast)"),
        (815, "CYCLONE DANGER AREA or HIGH WIND/WAVES"), (830, "36 HR WIND/WAVE FORECAST"),
        (840, "GOES IR TROPICAL SATELLITE IMAGE"), (855, "SEA STATE ANALYSIS"),
        (865, "REQUEST FOR COMMENTS/PRODUCT NOTICE"), (885, "HIGH SEAS FORECAST (IN ENGLISH)"), (1080, "TEST PATTERN"),
        (1085, "U.S./TROPICAL SURFACE ANALYSIS (W HALF)"), (1100, "TROPICAL SURFACE ANALYSIS (E HALF)"),
        (1115, "48 HR WAVE PERIOD/SWELL DIRECTION"), (1125, "SEA STATE ANALYSIS (rebroadcast)"),
        (1135, "24 HR SURFACE FORECAST"), (1145, "48 HR SURFACE FORECAST"), (1155, "72 HR SURFACE FORECAST"),
        (1165, "24 HR WIND/WAVE FORECAST"), (1175, "CYCLONE DANGER AREA or HIGH WIND/WAVES"),
        (1190, "48 HR WIND/WAVE FORECAST"), (1200, "GOES IR TROPICAL SATELLITE IMAGE"),
        (1215, "72 HR WIND/WAVE FORECAST"), (1225, "BROADCAST SCHEDULE"), (1245, "HIGH SEAS FORECAST (IN ENGLISH)"),
    ],
    "Point Reyes NMC": [
        (100, "TEST PATTERN"), (103, "NE PACIFIC GOES IR SATELLITE IMAGE"), (114, "PACIFIC GOES IR SATELLITE IMAGE"),
        (125, "TROPICAL SEA STATE ANALYSIS"), (135, "TROPICAL 48HR SURFACE FORECAST"),
        (145, "TROPICAL 48HR WIND/WAVE FORECAST"), (155, "TROPICAL 72HR WIND/WAVE FORECAST"), (165, "500MB ANALYSIS"),
        (175, "SEA STATE ANALYSIS, WIND/WAVE ANALYSIS"), (185, "PRELIM SURFACE ANALYSIS(PART 1 NE PAC)"),
        (198, "PRELIM SURFACE ANALYSIS(PART 2 NW PAC)"), (211, "FINAL SURFACE ANALYSIS(PART 1 NE PAC)"),
        (224, "FINAL SURFACE ANALYSIS(PART 2 NW PAC)"), (237, "CYCLONE DANGER AREA or HIGH WIND/WAVES"),
        (248, "TROPICAL SURFACE ANALYSIS"), (417, "2033Z REBROADCAST (96HR 500MB)"),
        (427, "2043Z REBROADCAST (96HR SURFACE)"), (437, "2053Z REBROADCAST (96HR WIND/WAVE)"),
        (447, "2103Z REBROADCAST (96HR WAVE PERIOD)"), (457, "TROPICAL GOES IR SATELLITE IMAGE"),
        (468, "WIND/WAVE ANALYSIS"), (478, "24HR SURFACE FORECAST"), (488, "24HR WIND/WAVE FORECAST"),
        (498, "24HR 500MB FORECAST"), (508, "48HR SURFACE FORECAST"), (518, "48HR WIND/WAVE FORECAST"),
        (528, "48HR 500MB FORECAST"), (538, "48HR WAVE PERIOD/SWELL DIRECTION"),
        (548, "PACIFIC GOES IR SATELLITE IMAGE"), (559, "SURFACE ANALYSIS (PART 1 NE PACIFIC)"),
        (572, "SURFACE ANALYSIS (PART 2 NW PACIFIC)"), (585, "TROPICAL SURFACE ANALYSIS"),
        (599, "TROPICAL 24HR WIND/WAVE FORECAST"), (609, "CYCLONE DANGER AREA or HIGH WIND/WAVES"),
        (680, "TEST PATTERN"), (684, "BROADCAST SCHEDULE (PART 1)"), (695, "BROADCAST SCHEDULE (PART 2)"),
        (706, "REQUEST FOR COMMENTS"), (717, "PRODUCT NOTICE BULLETIN"), (728, "TROPICAL 48HR WIND/WAVE FORECAST"),
        (738, "TROPICAL 72HR WIND/WAVE FORECAST"), (748, "TROPICAL 48HR WAVE PERIOD/SWELL DIR"), (840, "TEST PATTERN"),
        (843, "NE PACIFIC GOES IR SATELLITE IMAGE"), (854, "PACIFIC GOES IR SATELLITE IMAGE"),
        (865, "TROPICAL SEA STATE ANALYSIS"), (875, "TROPICAL 48HR SURFACE FORECAST"), (885, "500MB ANALYSIS"),
        (895, "SEA STATE ANALYSIS, WIND/WAVE ANALYSIS"), (905, "PRELIM SURFACE ANALYSIS(PART 1 NE PAC)"),
        (918, "PRELIM SURFACE ANALYSIS(PART 2 NW PAC)"), (931, "FINAL SURFACE ANALYSIS(PART 1 NE PAC)"),
        (944, "FINAL SURFACE ANALYSIS(PART 2 NW PAC)"), (957, "CYCLONE DANGER AREA or HIGH WIND/WAVES"),
        (968, "TROPICAL SURFACE ANALYSIS"), (1102, "24HR SURFACE FORECAST"), (1112, "24HR WIND/WAVE FORECAST"),
        (1122, "24HR 500MB FORECAST"), (1132, "SST ANALYSIS"), (1142, "SST ANALYSIS"),
        (1153, "TROPICAL GOES IR SATELLITE IMAGE"), (1163, "WIND/WAVE ANALYSIS"), (1173, "96HR SURFACE FORECAST"),
        (1183, "96HR WIND/WAVE FORECAST"), (1193, "96HR 500MB FORECAST"), (1203, "96HR WAVE PERIOD/SWELL DIRECTION"),
        (1213, "48HR SURFACE FORECAST"), (1223, "48HR WIND/WAVE FORECAST"), (1233, "48HR 500MB FORECAST"),
        (1243, "48HR WAVE PERIOD/SWELL DIRECTION"), (1253, "72HR SURFACE FORECAST"), (1263, "72HR WIND/WAVE FORECAST"),
        (1273, "PACIFIC GOES IR SATELLITE IMAGE"), (1284, "SURFACE ANALYSIS (PART 1 NE PACIFIC)"),
        (1297, "SURFACE ANALYSIS (PART 2 NW PACIFIC)"), (1310, "TROPICAL SURFACE ANALYSIS"),
        (1324, "TROPICAL 24HR WIND/WAVE FORECAST"), (1334, "CYCLONE DANGER AREA or HIGH WIND/WAVES"),
        (1400, "TEST PATTERN"), (1404, "BROADCAST SCHEDULE (PART 1)"), (1415, "BROADCAST SCHEDULE (PART 2)"),
        (1426, "TROPICAL 48HR WAVE PERIOD/SWELL DIR"), (1436, "TROPICAL 72HR WAVE PERIOD/SWELL DIR"),
    ],
    "Kodiak NOJ": [
        (8, "96HR WAVE PERIOD, SWELL DIRECTION"), (18, "96HR 500 MB FORECAST"), (220, "TEST PATTERN"),
        (223, "SEA ICE ANALYSIS/REBROADCAST 1057"), (243, "SURFACE ANALYSIS"),
        (267, "REBROADCAST 24HR SURFACE F'CAST 2227/1027"), (277, "REBROADCAST 48HR SURFACE F'CAST 2237/1037"),
        (287, "REBROADCAST 96HR SURFACE F'CAST 2348"), (296, "SEA STATE ANALYSIS/REBROADCAST"),
        (306, "GOES IR SATELLITE IMAGE"), (317, "500 MB ANALYSIS"), (327, "SYMBOLS AND CONTRACTIONS/SCHEDULE"),
        (348, "REQUEST FOR COMMENTS/PRODUCT NOTICE"), (358, "24HR 500 MB FORECAST"), (590, "TEST PATTERN"),
        (593, "SURFACE ANALYSIS"), (617, "24HR SURFACE FORECAST"), (627, "24HR WIND/WAVE FORECAST"),
        (637, "48HR SURFACE FORECAST"), (647, "48HR WIND/WAVE FORECAST"),
        (657, "5-DAY SEA ICE FORECAST/REBROADCAST 0343"), (677, "GOES IR SATELLITE IMAGE"),
        (688, "48HR WAVE PERIOD, SWELL DIRECTION"), (698, "48HR 500 MB FORECAST"),
        (708, "SEA SURFACE TEMPERATURE ANALYSIS"), (719, "COOK INLET SEA ICE FORECAST"), (940, "TEST PATTERN"),
        (943, "SEA ICE ANALYSIS/REBROADCAST 1057"), (963, "SURFACE ANALYSIS"),
        (987, "REBROADCAST 24HR SURFACE F'CAST 2227/1027"), (997, "REBROADCAST 48HR SURFACE F'CAST 2237/1037"),
        (1007, "REBROADCAST 96HR SURFACE F'CAST 2348"), (1016, "SEA STATE ANALYSIS/REBROADCAST"),
        (1026, "GOES IR SATELLITE IMAGE"), (1037, "500 MB ANALYSIS"), (1047, "SYMBOLS AND CONTRACTIONS/SCHEDULE"),
        (1068, "REQUEST FOR COMMENTS/PRODUCT NOTICE"), (1078, "24HR 500 MB FORECAST"), (1088, "48HR 500 MB FORECAST"),
        (1310, "TEST PATTERN"), (1313, "SURFACE ANALYSIS"), (1323, "24HR SURFACE FORECAST"),
        (1337, "24HR WIND/WAVE FORECAST"), (1347, "48HR SURFACE FORECAST"), (1357, "48HR WIND/WAVE FORECAST"),
        (1367, "48HR WAVE PERIOD, SWELL DIRECTION"), (1377, "5-DAY SEA ICE FORECAST/REBROADCAST 0343"),
        (1387, "GOES IR SATELLITE IMAGE"), (1397, "72HR SURFACE FORECAST"), (1408, "72HR WIND/WAVE FORECAST"),
        (1418, "72HR WAVE PERIOD, SWELL DIRECTION"), (1428, "96HR SURFACE FORECAST"),
        (1438, "96HR WIND/WAVE FORECAST"),
    ],
    "Honolulu KVM70": [
        (14, "SURFACE ANALYSIS"), (34, "EAST PACIFIC GOES IR SATELLITE IMAGE"),
        (48, "SW PACIFIC GOES IR SATELLITE IMAGE"), (60, "SCHEDULE PART I"), (80, "SCHEDULE PART II"),
        (100, "SYMBOLS OR PRODUCT NOTICE BULLETIN"), (120, "24HR TROPICAL SURFACE FORECAST"),
        (130, "48HR TROPICAL SURFACE FORECAST"), (140, "72HR TROPICAL SURFACE FORECAST"),
        (150, "48/72HR TROPICAL WAVE PERIOD,SWELL DIR"), (160, "TROPICAL SEA STATE ANALYSIS"),
        (170, "rebroadcast 24HR WIND/WAVE FORECASTS"), (180, "48HR TROPICAL WIND/WAVE FORECAST"),
        (190, "72HR TROPICAL WIND/WAVE FORECAST"), (200, "rebroadcast/SEA STATE ANALYSIS"),
        (210, "SURFACE ANALYSIS(PART 1 NE PAC)"), (223, "SURFACE ANALYSIS(PART 2 NW PAC)"),
        (236, "TROPICAL SURFACE ANALYSIS"), (319, "TEST PATTERN"), (335, "CYCLONE DANGER AREA"),
        (355, "STREAMLINE ANALYSIS"), (375, "SURFACE ANALYSIS"), (395, "EAST PACIFIC GOES IR SATELLITE IMAGE"),
        (409, "SW PACIFIC GOES IR SATELLITE IMAGE"), (421, "24HR SURFACE FORECAST"), (434, "48HR SURFACE FORECAST"),
        (447, "72HR SURFACE FORECAST"), (460, "WIND/WAVE ANALYSIS"), (473, "24HR WIND/WAVE FORECAST"),
        (486, "24HR WIND/WAVE FORECAST"), (496, "48HR SURFACE FORECAST"), (506, "48HR WIND/WAVE FORECAST"),
        (516, "48/96HR WAVE PERIOD,SWELL DIRECTION"), (526, "rebroadcast/ 96HR SURFACE FORECAST"),
        (536, "rebroadcast/ 96HR WIND/WAVE FORECAST"), (546, "PACIFIC GOES IR SATELLITE IMAGE"),
        (557, "SURFACE ANALYSIS (PART 1 NE PACIFIC)"), (570, "SURFACE ANALYSIS (PART 2 NW PACIFIC)"),
        (583, "TROPICAL GOES IR SATELLITE IMAGE"), (594, "TROPICAL SURFACE ANALYSIS"),
        (608, "24HR TROPICAL WIND/WAVE FORECAST"), (642, "CYCLONE DANGER AREA"), (662, "48HR WIND/WAVE FORECAST"),
        (675, "72HR WIND/WAVE FORECAST"), (688, "SEA SURFACE TEMPS"), (701, "rebroadcast 24HR WIND/WAVE FORECASTS"),
        (714, "STREAMLINE ANALYSIS"), (734, "SURFACE ANALYSIS"), (754, "EAST PACIFIC GOES IR SATELLITE IMAGE"),
        (768, "SW PACIFIC GOES IR SATELLITE IMAGE"), (780, "SCHEDULE PART I"), (800, "SCHEDULE PART II"),
        (820, "SYMBOLS OR PRODUCT NOTICE BULLETIN"), (840, "24HR TROPICAL SURFACE FORECAST"),
        (850, "48HR TROPICAL SURFACE FORECAST"), (860, "72HR TROPICAL SURFACE FORECAST"),
        (870, "48/72HR TROPICAL WAVE PERIOD,SWELL DIR"), (880, "TROPICAL SEA STATE ANALYSIS"),
        (890, "rebroadcast 24HR WIND/WAVE FORECASTS"), (900, "48HR TROPICAL WIND/WAVE FORECAST"),
        (910, "72HR TROPICAL WIND/WAVE FORECAST"), (920, "rebroadcast/SEA STATE ANALYSIS"),
        (930, "SURFACE ANALYSIS(PART 1 NE PAC)"), (943, "SURFACE ANALYSIS(PART 2 NW PAC)"),
        (956, "TROPICAL SURFACE ANALYSIS"), (1039, "TEST PATTERN"), (1055, "CYCLONE DANGER AREA"),
        (1075, "STREAMLINE ANALYSIS"), (1095, "SURFACE ANALYSIS"), (1115, "EAST PACIFIC GOES IR SATELLITE IMAGE"),
        (1129, "SW PACIFIC GOES IR SATELLITE IMAGE"), (1141, "24HR SURFACE FORECAST"), (1154, "48HR SURFACE FORECAST"),
        (1167, "72HR SURFACE FORECAST"), (1180, "WIND/WAVE ANALYSIS"), (1193, "24HR WIND/WAVE FORECAST"),
        (1206, "24HR WIND/WAVE FORECAST"), (1216, "48HR SURFACE FORECAST"), (1226, "48HR WIND/WAVE FORECAST"),
        (1236, "48/96HR WAVE PERIOD,SWELL DIRECTION"), (1246, "rebroadcast/ 96HR SURFACE FORECAST"),
        (1256, "rebroadcast/ 96HR WIND/WAVE FORECAST"), (1266, "PACIFIC GOES IR SATELLITE IMAGE"),
        (1277, "SURFACE ANALYSIS (PART 1 NE PACIFIC)"), (1290, "SURFACE ANALYSIS (PART 2 NW PACIFIC)"),
        (1303, "TROPICAL GOES IR SATELLITE IMAGE"), (1314, "TROPICAL SURFACE ANALYSIS"),
        (1328, "24HR TROPICAL WIND/WAVE FORECAST"), (1362, "CYCLONE DANGER AREA"), (1382, "48HR WIND/WAVE FORECAST"),
        (1395, "72HR WIND/WAVE FORECAST"), (1408, "SEA SURFACE TEMPS"), (1421, "rebroadcast 24HR WIND/WAVE FORECASTS"),
        (1434, "STREAMLINE ANALYSIS"),
    ],}

class FaxTimes:
    def __init__(self, cache):
        self.cache = cache; self.l = threading.Lock(); self.t = {k: list(v) for k, v in BUILTIN.items()}
        self.at = {}; self.err = ""; self.next = 0.0
        try:
            with open(cache) as f: c = json.load(f)
            for st, x in c.get("stations", {}).items():
                if st in FILES and len(x.get("times", [])) >= 10:
                    self.t[st] = [(int(a), str(b)) for a, b in x["times"]]; self.at[st] = x.get("at", 0)
        except (OSError, ValueError, TypeError): pass
    def due(self, now=None):
        now = now or time.time()
        return now >= self.next and any(now - self.at.get(st, 0) >= EVERY for st in FILES)
    def refresh(self, get=None):
        """Download each station's timetable (get(url) -> text, for tests). -> how many came in."""
        get = get or (lambda u: urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "yaesu-netradio"}), timeout=30).read().decode("latin-1"))
        n = 0; errs = []
        for st, fn in FILES.items():
            try:
                L = parse(get(URL + fn))
                if len(L) < 10: raise ValueError("doesn't read as a timetable")
                with self.l: self.t[st] = L; self.at[st] = time.time()
                n += 1
            except Exception as e: errs.append(f"{st}: {e}")
        with self.l:
            self.err = "; ".join(errs); self.next = time.time() + (RETRY if errs else 0)
            try:
                with open(self.cache + ".tmp", "w") as f:
                    json.dump({"stations": {st: {"at": self.at.get(st, 0), "times": self.t[st]} for st in self.at}}, f)
                os.replace(self.cache + ".tmp", self.cache)
            except OSError as e: self.err = (self.err + "; " if self.err else "") + f"not saved: {e}"
        return n
    def chart(self, station, t0, lined_up):
        """The chart that started at t0 (epoch). lined_up: it began on its start tone or phasing (t0 is within a minute
        or so of its time in the timetable); else it was joined partway through (the latest chart before t0)."""
        with self.l: L = self.t.get(station) or []
        if not L: return ""
        g = time.gmtime(t0); m = g.tm_hour * 60 + g.tm_min + g.tm_sec / 60
        def d(k): return (m - k + 720) % 1440 - 720             # minutes since that chart's time
        if lined_up:
            k, v = min(L, key=lambda x: abs(d(x[0])))
            return v if abs(d(k)) <= 4 else ""
        C = [(d(k), v) for k, v in L if -2 <= d(k) <= 14]
        return min(C)[1] if C else ""
