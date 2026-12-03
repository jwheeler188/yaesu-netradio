"""The weather fax reception log: one line (JSON) for every chart saved and every scheduled fax run, so that after a
few weeks it shows which frequency works best for each station at each time of day.

  chart: {"k": "chart", "t": start (UTC seconds), "station", "khz", "chart": name or "", "lines", "cut": noise lines
          cut off, "how": "tone" / "phasing" / "hand", "why": what ended it, "clean": % of lines that aren't noise,
          "s": median S-meter reading while it came in (or None), "run": the scheduled run's name or ""}
  run:   {"k": "run", "t": start, "end", "station", "khz", "name", "charts": how many saved, "tone": strongest
          start-tone reading 0-1}
summary() groups them by station, frequency and UTC hour."""
import json, os, statistics, threading, time

KEEP = 5000                                     # lines kept (about 100 days of a busy schedule)

class FaxLog:
    def __init__(self, path):
        self.path = path; self.l = threading.Lock()
    def add(self, e):
        """Append one entry. -> "" or why it couldn't be written."""
        with self.l:
            try:
                with open(self.path, "a") as f: f.write(json.dumps(e, separators=(",", ":")) + "\n")
                if os.path.getsize(self.path) > 400 * KEEP:                  # trimmed now and then to the newest KEEP
                    L = self._lines()[-KEEP:]
                    with open(self.path + ".tmp", "w") as f: f.writelines(json.dumps(x, separators=(",", ":")) + "\n" for x in L)
                    os.replace(self.path + ".tmp", self.path)
                return ""
            except OSError as err: return str(err)
    def _lines(self):
        out = []
        try:
            with open(self.path) as f:
                for s in f:
                    try:
                        x = json.loads(s)
                        if isinstance(x, dict) and x.get("k") in ("chart", "run"): out.append(x)
                    except ValueError: pass                                 # (a line cut short by a power cut)
        except OSError: pass
        return out
    def entries(self, days=None, now=None):
        with self.l: L = self._lines()
        if days: lim = (now or time.time()) - days * 86400; L = [x for x in L if x.get("t", 0) >= lim]
        return L
    def record(self, station, hour, days=30, now=None):
        """How each of a station's frequencies has done round this UTC hour (an hour either side) lately:
        {kHz: (score, tries)}. Each chart saved is a try scoring its clean %; each scheduled run that saved nothing is a try
        scoring 0 (for every hour it covered)."""
        near = lambda h: min((h - hour) % 24, (hour - h) % 24) <= 1
        g = {}
        for x in self.entries(days, now):
            if x.get("station") != station: continue
            try: k = float(x["khz"]); t = float(x["t"])
            except (KeyError, TypeError, ValueError): continue
            if x["k"] == "chart":
                if near(time.gmtime(t).tm_hour): g.setdefault(k, []).append(float(x.get("clean") or 0))
            elif not x.get("charts"):
                end = float(x.get("end") or t); hs = {time.gmtime(u).tm_hour for u in range(int(t), int(end) + 1, 1800)} | {time.gmtime(end).tm_hour}
                g.setdefault(k, []).extend(0.0 for h in hs if near(h))
        return {k: (round(statistics.mean(v)), len(v)) for k, v in g.items() if v}
    def summary(self, days=30, now=None):
        """-> rows, best first within each station: {"station", "khz", "hour" (UTC), "charts", "good" (charts at
        least 70 % clean), "clean" (mean %), "best", "s" (median S), "runs", "empty" (runs with no chart)}"""
        g = {}
        for x in self.entries(days, now):
            try: key = (str(x["station"]), float(x["khz"]), time.gmtime(x["t"]).tm_hour)
            except (KeyError, TypeError, ValueError): continue
            r = g.setdefault(key, {"clean": [], "s": [], "runs": 0, "empty": 0})
            if x["k"] == "chart":
                r["clean"].append(float(x.get("clean") or 0))
                if isinstance(x.get("s"), (int, float)): r["s"].append(x["s"])
            else:
                r["runs"] += 1; r["empty"] += not x.get("charts")
        rows = [{"station": k[0], "khz": k[1], "hour": k[2], "charts": len(r["clean"]), "good": sum(c >= 70 for c in r["clean"]),
                 "clean": round(statistics.mean(r["clean"])) if r["clean"] else 0, "best": round(max(r["clean"])) if r["clean"] else 0,
                 "s": statistics.median(r["s"]) if r["s"] else None, "runs": r["runs"], "empty": r["empty"]} for k, r in g.items()]
        rows.sort(key=lambda r: (r["station"], -r["good"], -r["clean"], r["hour"]))
        return rows
