"""W5PL FT-897D network radio - a read-only view of VarAC's database (used by ft897-netbridge.py).

VarAC keeps its traffic in an SQLite file, VarAC.db, in its own folder. Its author publishes the table layout for
developers ("VarAC Sqlite database structure (for developers)", varac-hamradio.com) and calls the database the
supported way for other programs to work with VarAC. This module only reads that file, opened read-only by SQLite
itself, so it can't change VarAC's data, and it never controls VarAC: VarAC is still operated in its own window.

Only the tables and columns in the published notes are read, and only those that exist in the file (VarAC adds columns
over time), so an older or newer VarAC still works. VarAC is not part of this project: install it from its own site.
"""
import os, sqlite3, threading, time

# table -> (columns we show, newest-first order, how many rows)
TABLES = {
    "datastream": (["id", "guid", "datastream_entry_type_id", "qso_guid", "callsign", "entry", "chat_id", "reply_on_chat_id",
                    "creation_time", "is_deleted", "reaction_id"], "id", 300),
    "qso": (["id", "guid", "vara_modem_type", "submode", "starttime", "endtime", "frequency", "band", "bandwidth", "callsign",
             "my_callsign", "digipeater", "snr_received", "snr_sent", "name", "qth", "comments", "is_deleted"], "id", 200),
    "cqframe": (["id", "cqframe_time", "cqframe_type_id", "frequency", "band", "bandwidth", "from_callsign", "snr", "slot", "data",
                 "locator", "is_emcomm"], "id", 300),
    "broadcast": (["id", "broadcast_time", "frequency", "band", "from_callsign", "to_callsign", "via_callsign",
                   "broadcast_message", "snr"], "id", 200),
    "alert": (["id", "source_id", "from_callsign", "to_callsign", "alert_tag", "source_text", "alert_time", "read_status",
               "folder_id", "frequency", "is_deleted"], "id", 100),
    "vmail": (["id", "guid", "creation_time", "sent_time", "received_time", "folder_id", "vmail_to", "vmail_from", "vmail_via",
               "delivery_band", "delivery_snr", "subject", "msg", "read_status", "is_deleted", "frequency", "has_attachment",
               "urgent"], "id", 200),
    "vmail_relay_notification": (["id", "relay_notification_time", "frequency", "from_callsign", "is_deleted", "urgent"], "id", 50),
    "cluster_connected_stations": (["id", "instance_id", "callsign", "connection_time", "frequency", "band", "bandwidth", "snr",
                                    "mode", "submode"], "id", 50),
    "instance": (["id", "name", "busy", "busy_last_time", "last_keepalive_time", "frequency", "band", "mode", "is_deleted"], "id", 20),
}
# the published lookup tables: their ids are fixed, so the names are kept here as well, in case a table is missing
LOOKUPS = {
    "datastream_entry_type": ({1: "Incoming message", 2: "Outgoing message", 3: "System message"},
                              "datastream_entry_type_id", "datastream_entry_type"),
    "cqframe_type": ({1: "CQ", 2: "Beacon"}, "cqframe_type_id", "cqframe_type"),
    "vmail_folder": ({}, "folder_id", "folder"),
    "alert_source": ({1: "Beacon", 2: "CQ", 3: "Broadcast", 4: "Datastream"}, "source_id", "source"),
    "alert_folder": ({}, "folder_id", "folder"),
}
DELETED = {"datastream", "qso", "alert", "vmail", "vmail_relay_notification", "instance"}     # tables with is_deleted


class Reader:
    """Reads VarAC.db on request, at most every `every` seconds; read() returns the last view, never raises."""
    def __init__(self, path, every=3.0):
        self.path = os.path.expanduser(path or "")
        self.every = every
        self.lock = threading.Lock()
        self.last = 0.0
        self.view = {"ok": False, "error": "not read yet"}

    def read(self):
        with self.lock:
            now = time.time()
            if now - self.last >= self.every:
                self.last = now
                try: self.view = self._read()
                except Exception as e: self.view = {"ok": False, "error": f"can't read VarAC.db: {e}"}
                self.view.update(path=self.path, now=now)
            return self.view

    def _read(self):
        if not self.path: return {"ok": False, "error": "no VarAC.db set (the bridge's --varac-db option)"}
        if not os.path.isfile(self.path): return {"ok": False, "error": "VarAC.db not found: install and run VarAC first"}
        st = os.stat(self.path)
        # mode=ro: SQLite itself refuses every write; a busy timeout lets VarAC finish its own writes first
        db = sqlite3.connect(f"file:{_quote(self.path)}?mode=ro", uri=True, timeout=2.0)
        try:
            db.row_factory = sqlite3.Row
            have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            out = {"ok": True, "modified": st.st_mtime, "tables": {}, "lookups": {}}
            for t, (default, key, name) in LOOKUPS.items():
                m = {str(k): v for k, v in default.items()}
                if t in have:
                    cols = _cols(db, t)
                    if key in cols and name in cols:
                        for r in db.execute(f'SELECT "{key}", "{name}" FROM "{t}"'): m[str(r[0])] = r[1]
                out["lookups"][t] = m
            for t, (want, order, n) in TABLES.items():
                if t not in have: continue
                cols = _cols(db, t)
                use = [c for c in want if c in cols]
                if not use: continue
                where = ' WHERE COALESCE("is_deleted", 0) = 0' if t in DELETED and "is_deleted" in cols else ""
                o = f' ORDER BY "{order}" DESC' if order in cols else ""
                q = f'SELECT {", ".join(chr(34) + c + chr(34) for c in use)} FROM "{t}"{where}{o} LIMIT {int(n)}'
                out["tables"][t] = [dict(r) for r in db.execute(q)]
            p = "parameter" in have and _cols(db, "parameter") >= {"parameter_name", "parameter_value"}
            out["db_version"] = next((r[0] for r in db.execute(
                "SELECT parameter_value FROM parameter WHERE parameter_name LIKE '%version%' LIMIT 1")), None) if p else None
            return out
        finally:
            db.close()


def _cols(db, t): return {r[1] for r in db.execute(f'PRAGMA table_info("{t}")')}


def _quote(p):
    from urllib.parse import quote
    return quote(os.path.abspath(p))
