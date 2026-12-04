"""SQLite storage: listings (+ FTS5 index), saved searches, runs and seen-sets."""
import json
import sqlite3
import threading
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
  id INTEGER PRIMARY KEY,
  canonical_url TEXT UNIQUE NOT NULL,
  url TEXT NOT NULL, title TEXT, company TEXT, source TEXT, source_host TEXT, source_type TEXT,
  text TEXT, snippet TEXT, facts TEXT, eval TEXT, status TEXT,
  pay_monthly_inr INTEGER, deadline TEXT, location_summary TEXT, is_demo INTEGER DEFAULT 0,
  first_seen TEXT, last_seen TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS listings_fts USING fts5(
  title, company, text, content='listings', content_rowid='id', tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS listings_ai AFTER INSERT ON listings BEGIN
  INSERT INTO listings_fts(rowid, title, company, text) VALUES (new.id, new.title, new.company, new.text);
END;
CREATE TRIGGER IF NOT EXISTS listings_au AFTER UPDATE ON listings BEGIN
  INSERT INTO listings_fts(listings_fts, rowid, title, company, text) VALUES ('delete', old.id, old.title, old.company, old.text);
  INSERT INTO listings_fts(rowid, title, company, text) VALUES (new.id, new.title, new.company, new.text);
END;
CREATE TABLE IF NOT EXISTS saved_searches (
  id INTEGER PRIMARY KEY, name TEXT, query TEXT, keywords TEXT, filters TEXT,
  schedule_time TEXT DEFAULT '14:00', enabled INTEGER DEFAULT 1,
  last_run_at TEXT, last_status TEXT, last_error TEXT, last_new INTEGER, last_matches INTEGER,
  last_verify INTEGER, last_scheduled_date TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY, search_id INTEGER, trigger TEXT, started_at TEXT, status TEXT, error TEXT,
  candidates INTEGER, matches INTEGER, verify INTEGER, rejected INTEGER, new_ids TEXT
);
CREATE TABLE IF NOT EXISTS overrides (canonical_url TEXT, rule TEXT, value TEXT, at TEXT, PRIMARY KEY (canonical_url, rule));
CREATE TABLE IF NOT EXISTS flags (id INTEGER PRIMARY KEY, canonical_url TEXT, url TEXT, title TEXT, rule TEXT,
  shown_result TEXT, shown_detail TEXT, evidence TEXT, note TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS seen (
  search_id INTEGER, listing_id INTEGER, first_run_id INTEGER, PRIMARY KEY (search_id, listing_id)
);
CREATE TABLE IF NOT EXISTS applications (
  id INTEGER PRIMARY KEY,
  listing_id INTEGER REFERENCES listings(id),
  company TEXT NOT NULL, role TEXT NOT NULL, url TEXT,
  applied_on TEXT, status TEXT NOT NULL, next_step TEXT, next_date TEXT, contact_channel TEXT, notes TEXT,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS applications_listing ON applications(listing_id) WHERE listing_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS applications_status ON applications(status);
CREATE INDEX IF NOT EXISTS applications_updated ON applications(updated_at);
CREATE INDEX IF NOT EXISTS listings_first_seen ON listings(first_seen);
CREATE INDEX IF NOT EXISTS listings_status ON listings(status);
CREATE INDEX IF NOT EXISTS listings_source ON listings(source);
CREATE INDEX IF NOT EXISTS runs_search ON runs(search_id, id);
CREATE INDEX IF NOT EXISTS runs_started ON runs(started_at);
CREATE TABLE IF NOT EXISTS companies (
  key TEXT PRIMARY KEY, name TEXT, data TEXT, fetched_at TEXT
);
"""
APP_FIELDS = ("listing_id", "company", "role", "url", "applied_on", "status", "next_step", "next_date",
              "contact_channel", "notes")


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        if path != ":memory:":
            # WAL: readers never wait for the writer, and a crash can't leave a half-written page.
            # NORMAL sync is safe with WAL (at worst the last commit is lost on power failure, never corruption).
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.execute("PRAGMA busy_timeout=5000")
        with self.lock:
            self.db.executescript(SCHEMA)
            self._migrate()
            self.db.commit()

    def _migrate(self):
        """Columns added after the first release. CREATE TABLE IF NOT EXISTS can't add them to an existing database."""
        cols = {r["name"] for r in self.db.execute("PRAGMA table_info(runs)")}
        for col in ("agent", "ext_run_id", "checked_at"):   # ingest runs: who sent it, its run id, when it checked
            if col not in cols:
                self.db.execute(f"ALTER TABLE runs ADD COLUMN {col} TEXT")
        if "gone_at" not in {r["name"] for r in self.db.execute("PRAGMA table_info(listings)")}:
            # set when a board's current list no longer has the posting (taken down, filled, expired)
            self.db.execute("ALTER TABLE listings ADD COLUMN gone_at TEXT")
        self.db.execute("CREATE INDEX IF NOT EXISTS runs_ext ON runs(agent, ext_run_id)")

    def ping(self) -> bool:
        """Cheap read-only liveness probe for /healthz."""
        try:
            with self.lock:
                return self.db.execute("SELECT 1").fetchone()[0] == 1
        except sqlite3.Error:
            return False

    # --- settings (small JSON values: demo toggle, employer boards)
    def get_setting(self, key, default=None):
        with self.lock:
            row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_setting(self, key, value):
        with self.lock:
            self.db.execute("INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                            (key, json.dumps(value)))
            self.db.commit()

    # --- your answers and misread reports
    def overrides(self, canonical_url: str) -> dict:
        with self.lock:
            rows = self.db.execute("SELECT rule, value FROM overrides WHERE canonical_url=?", (canonical_url,)).fetchall()
        return {r["rule"]: json.loads(r["value"]) for r in rows}

    def set_override(self, canonical_url: str, rule: str, value: dict | None):
        with self.lock:
            if value is None:
                self.db.execute("DELETE FROM overrides WHERE canonical_url=? AND rule=?", (canonical_url, rule))
            else:
                self.db.execute("INSERT INTO overrides VALUES(?,?,?,?) ON CONFLICT(canonical_url, rule) DO UPDATE "
                                "SET value=excluded.value, at=excluded.at", (canonical_url, rule, json.dumps(value), now_iso()))
            self.db.commit()

    def add_flag(self, **kw):
        with self.lock:
            self.db.execute("INSERT INTO flags(canonical_url,url,title,rule,shown_result,shown_detail,evidence,note,at) "
                            "VALUES(:canonical_url,:url,:title,:rule,:shown_result,:shown_detail,:evidence,:note,:at)",
                            kw | {"at": now_iso()})
            self.db.commit()

    def flags(self):
        with self.lock:
            return [dict(r) for r in self.db.execute("SELECT * FROM flags ORDER BY id DESC")]

    def update_eval(self, lid: int, ev: dict, pay_monthly_inr, location_summary: str, facts: dict | None = None):
        with self.lock:
            self.db.execute("UPDATE listings SET eval=?, status=?, pay_monthly_inr=?, location_summary=? WHERE id=?",
                            (json.dumps(ev), ev["status"], pay_monthly_inr, location_summary, lid))
            if facts is not None:
                self.db.execute("UPDATE listings SET facts=? WHERE id=?", (json.dumps(facts), lid))
            self.db.commit()

    def listing_ids(self) -> list[int]:
        with self.lock:
            return [r[0] for r in self.db.execute("SELECT id FROM listings ORDER BY id")]

    # --- listings
    def upsert_listing(self, d: dict) -> int:
        with self.lock:
            cur = self.db.execute("SELECT id, source FROM listings WHERE canonical_url=?", (d["canonical_url"],))
            row = cur.fetchone()
            if row and " board: " in (row["source"] or "") and d["source"] == "SearXNG":
                return row["id"]  # keep employer-board text and takedown tracking
            cols = ["url", "title", "company", "source", "source_host", "source_type", "text", "snippet", "facts",
                    "eval", "status", "pay_monthly_inr", "deadline", "location_summary", "is_demo"]
            vals = [d[c] if not isinstance(d[c], (dict, list)) else json.dumps(d[c]) for c in cols]
            if row:
                self.db.execute(f"UPDATE listings SET {', '.join(c + '=?' for c in cols)}, last_seen=? WHERE id=?",
                                vals + [now_iso(), row["id"]])
                lid = row["id"]
            else:
                cur = self.db.execute(
                    f"INSERT INTO listings (canonical_url, {', '.join(cols)}, first_seen, last_seen) "
                    f"VALUES (?, {', '.join('?' * len(cols))}, ?, ?)", [d["canonical_url"]] + vals + [now_iso(), now_iso()])
                lid = cur.lastrowid
            self.db.commit()
            return lid

    def existing_urls(self, canonical_urls: list[str]) -> set[str]:
        if not canonical_urls:
            return set()
        out = set()
        with self.lock:
            for i in range(0, len(canonical_urls), 500):   # stay under SQLite's bound-parameter limit
                chunk = canonical_urls[i:i + 500]
                q = f"SELECT canonical_url FROM listings WHERE canonical_url IN ({','.join('?' * len(chunk))})"
                out |= {r["canonical_url"] for r in self.db.execute(q, chunk)}
        return out

    def sync_board(self, source: str, present_canonical: set[str]) -> dict:
        """A board just returned its full current list. Stored postings from that board that are not on it are
        marked removed; any that came back are un-marked. Returns how many changed each way."""
        now = now_iso()
        with self.lock:
            rows = self.db.execute("SELECT id, canonical_url, gone_at FROM listings WHERE source=?", (source,)).fetchall()
            gone = [r["id"] for r in rows if r["canonical_url"] not in present_canonical and not r["gone_at"]]
            back = [r["id"] for r in rows if r["canonical_url"] in present_canonical and r["gone_at"]]
            self.db.executemany("UPDATE listings SET gone_at=? WHERE id=?", [(now, i) for i in gone])
            self.db.executemany("UPDATE listings SET gone_at=NULL WHERE id=?", [(i,) for i in back])
            self.db.commit()
        return {"removed": len(gone), "back": len(back)}

    def touch_urls(self, canonical_urls) -> None:
        with self.lock:
            self.db.executemany("UPDATE listings SET last_seen=? WHERE canonical_url=?",
                                [(now_iso(), u) for u in canonical_urls])
            self.db.commit()

    def ingest_run_seen(self, agent: str, ext_run_id: str) -> bool:
        with self.lock:
            return self.db.execute("SELECT 1 FROM runs WHERE agent=? AND ext_run_id=? LIMIT 1",
                                   (agent, ext_run_id)).fetchone() is not None

    def listings_page(self, source_prefix: str | None = None, status: str | None = None,
                      limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
        """Stored listings, newest first, without running a search (the Inbox)."""
        where, args = ["is_demo = 0"], []
        if source_prefix:
            where.append("source LIKE ? ESCAPE '\\'")
            args.append(source_prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        if status:
            where.append("status = ?")
            args.append(status)
        w = " AND ".join(where)
        with self.lock:
            total = self.db.execute(f"SELECT COUNT(*) FROM listings WHERE {w}", args).fetchone()[0]
            rows = self.db.execute(f"SELECT * FROM listings WHERE {w} ORDER BY first_seen DESC, id DESC LIMIT ? OFFSET ?",
                                   args + [limit, offset]).fetchall()
        return [_row(r) for r in rows], total

    def changes_since(self, since: str) -> dict:
        """Cheap counts for the UI's poll (all on indexed columns)."""
        with self.lock:
            q = lambda sql: self.db.execute(sql, (since,)).fetchone()[0]
            return {"new_listings": q("SELECT COUNT(*) FROM listings WHERE first_seen > ? AND is_demo = 0"),
                    "applications_changed": q("SELECT COUNT(*) FROM applications WHERE updated_at > ?"),
                    "ingest_runs": q("SELECT COUNT(*) FROM runs WHERE trigger = 'ingest' AND started_at > ?")}

    # --- company profiles (cached background checks)
    def company(self, key: str) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT data, fetched_at FROM companies WHERE key=?", (key,)).fetchone()
        return json.loads(r["data"]) | {"fetched_at": r["fetched_at"]} if r else None

    def set_company(self, key: str, name: str, data: dict):
        with self.lock:
            self.db.execute("INSERT INTO companies(key, name, data, fetched_at) VALUES(?,?,?,?) ON CONFLICT(key) DO "
                            "UPDATE SET name=excluded.name, data=excluded.data, fetched_at=excluded.fetched_at",
                            (key, name, json.dumps(data), now_iso()))
            self.db.commit()

    # --- applications (the tracker; SQLite is the source of truth, the .xlsx is an export)
    def applications(self) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(
                "SELECT * FROM applications ORDER BY COALESCE(applied_on, updated_at) DESC, id DESC")]

    def application(self, aid: int) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM applications WHERE id=?", (aid,)).fetchone()
        return dict(r) if r else None

    def applied_listing_ids(self) -> set[int]:
        with self.lock:
            return {r[0] for r in self.db.execute("SELECT listing_id FROM applications WHERE listing_id IS NOT NULL")}

    def application_for_listing(self, lid: int) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM applications WHERE listing_id=?", (lid,)).fetchone()
        return dict(r) if r else None

    def add_application(self, d: dict) -> int:
        cols = [c for c in APP_FIELDS if c in d]
        with self.lock:
            cur = self.db.execute(f"INSERT INTO applications ({', '.join(cols)}, updated_at) VALUES "
                                  f"({', '.join('?' * len(cols))}, ?)", [d[c] for c in cols] + [now_iso()])
            self.db.commit()
            return cur.lastrowid

    def update_application(self, aid: int, d: dict) -> bool:
        cols = [c for c in APP_FIELDS if c in d and c != "listing_id"]
        with self.lock:
            cur = self.db.execute(f"UPDATE applications SET {''.join(c + '=?, ' for c in cols)}updated_at=? WHERE id=?",
                                  [d[c] for c in cols] + [now_iso(), aid])
            self.db.commit()
            return cur.rowcount == 1

    def delete_application(self, aid: int) -> bool:
        with self.lock:
            cur = self.db.execute("DELETE FROM applications WHERE id=?", (aid,))
            self.db.commit()
            return cur.rowcount == 1

    def listing(self, lid: int) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM listings WHERE id=?", (lid,)).fetchone()
        return _row(r)

    def bm25(self, ids: list[int], fts: str) -> dict[int, float]:
        if not ids or not fts:
            return {}
        q = f"SELECT rowid, bm25(listings_fts, 5.0, 2.0, 1.0) AS s FROM listings_fts WHERE listings_fts MATCH ? AND rowid IN ({','.join('?' * len(ids))})"
        with self.lock:
            return {r["rowid"]: r["s"] for r in self.db.execute(q, [fts] + ids)}

    # --- saved searches
    def saved(self, sid=None):
        with self.lock:
            if sid is None:
                return [_row(r) for r in self.db.execute("SELECT * FROM saved_searches ORDER BY id")]
            return _row(self.db.execute("SELECT * FROM saved_searches WHERE id=?", (sid,)).fetchone())

    def add_saved(self, name, query, keywords, filters, schedule_time):
        with self.lock:
            cur = self.db.execute("INSERT INTO saved_searches (name, query, keywords, filters, schedule_time, created_at) VALUES (?,?,?,?,?,?)",
                                  (name, query, json.dumps(keywords), json.dumps(filters), schedule_time, now_iso()))
            self.db.commit()
            return cur.lastrowid

    def update_saved(self, sid, **kw):
        if not kw:
            return
        with self.lock:
            self.db.execute(f"UPDATE saved_searches SET {', '.join(k + '=?' for k in kw)} WHERE id=?",
                            [json.dumps(v) if isinstance(v, (list, dict)) else v for v in kw.values()] + [sid])
            self.db.commit()

    def delete_saved(self, sid):
        with self.lock:
            self.db.execute("DELETE FROM saved_searches WHERE id=?", (sid,))
            self.db.execute("DELETE FROM seen WHERE search_id=?", (sid,))
            self.db.commit()

    # --- runs / seen
    def record_run(self, **kw) -> int:
        with self.lock:
            cur = self.db.execute(f"INSERT INTO runs ({', '.join(kw)}) VALUES ({', '.join('?' * len(kw))})",
                                  [json.dumps(v) if isinstance(v, list) else v for v in kw.values()])
            self.db.commit()
            return cur.lastrowid

    def mark_seen(self, sid, listing_ids, run_id) -> list[int]:
        """Returns the ids that this saved search had never seen before."""
        new = []
        with self.lock:
            for lid in listing_ids:
                cur = self.db.execute("INSERT OR IGNORE INTO seen (search_id, listing_id, first_run_id) VALUES (?,?,?)", (sid, lid, run_id))
                if cur.rowcount:
                    new.append(lid)
            self.db.commit()
        return new

    def runs(self, sid, limit=10):
        with self.lock:
            return [_row(r) for r in self.db.execute("SELECT * FROM runs WHERE search_id=? ORDER BY id DESC LIMIT ?", (sid, limit))]


def _row(r):
    if r is None:
        return None
    d = dict(r)
    for k in ("facts", "eval", "keywords", "filters", "new_ids"):
        if d.get(k):
            try:
                d[k] = json.loads(d[k])
            except (TypeError, ValueError):
                pass
    return d
