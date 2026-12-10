"""Local Kindle vocabulary trainer. Run with: python3 app.py"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import hashlib
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("KINDLE_LANGUAGE_DATA", ROOT / "data"))
DB = DATA / "learning.db"
MAX_UPLOAD = 50 * 1024 * 1024


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript("""
        CREATE TABLE IF NOT EXISTS words (
            id INTEGER PRIMARY KEY,
            kindle_id TEXT UNIQUE,
            word TEXT NOT NULL,
            stem TEXT,
            lang TEXT,
            meaning TEXT NOT NULL DEFAULT '',
            context TEXT NOT NULL DEFAULT '',
            book TEXT NOT NULL DEFAULT '',
            kindle_mastered INTEGER NOT NULL DEFAULT 0,
            looked_up_at TEXT,
            created_at TEXT NOT NULL,
            due_at TEXT NOT NULL,
            interval_days REAL NOT NULL DEFAULT 0,
            ease REAL NOT NULL DEFAULT 2.5,
            repetitions INTEGER NOT NULL DEFAULT 0,
            lapses INTEGER NOT NULL DEFAULT 0,
            suspended INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY,
            word_id INTEGER NOT NULL REFERENCES words(id) ON DELETE CASCADE,
            rating TEXT NOT NULL,
            reviewed_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS words_due ON words(suspended, due_at);
        CREATE TABLE IF NOT EXISTS sync_state (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
    """)
    return con


def timestamp(value) -> str | None:
    if value is None:
        return None
    try:
        numeric = float(value)
        if numeric > 100_000_000_000:
            numeric /= 1000
        return iso(datetime.fromtimestamp(numeric, timezone.utc))
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def import_vocab(payload: bytes) -> dict:
    if not payload.startswith(b"SQLite format 3\x00"):
        raise ValueError("This is not a SQLite vocab.db file.")
    with tempfile.NamedTemporaryFile(suffix=".db") as temp:
        temp.write(payload)
        temp.flush()
        source = sqlite3.connect(f"file:{temp.name}?mode=ro", uri=True)
        source.row_factory = sqlite3.Row
        try:
            tables = {row[0].upper() for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"WORDS", "LOOKUPS"}.issubset(tables):
                raise ValueError("This database does not contain Kindle WORDS and LOOKUPS tables.")
            columns = {row[1].lower() for row in source.execute("PRAGMA table_info(WORDS)")}
            required = {"id", "word", "stem", "lang", "category"}
            if not required.issubset(columns):
                raise ValueError("The Kindle WORDS table has an unsupported format.")
            book_join = "LEFT JOIN BOOK_INFO b ON b.id = l.book_key" if "BOOK_INFO" in tables else ""
            book_select = "b.title" if "BOOK_INFO" in tables else "NULL"
            rows = source.execute(f"""
                SELECT w.id, w.word, w.stem, w.lang, w.category,
                       l.usage, l.timestamp, {book_select} AS book
                FROM WORDS w
                LEFT JOIN LOOKUPS l ON l.rowid = (
                    SELECT l2.rowid FROM LOOKUPS l2 WHERE l2.word_key = w.id
                    ORDER BY l2.timestamp DESC, l2.rowid DESC LIMIT 1
                )
                {book_join}
            """).fetchall()
        except sqlite3.DatabaseError as exc:
            raise ValueError("Could not read the Kindle database.") from exc
        finally:
            source.close()

    added = updated = skipped = 0
    with connect() as con:
        for row in rows:
            word = (row["word"] or row["stem"] or "").strip()
            if not word:
                skipped += 1
                continue
            key = str(row["id"])
            existing = con.execute("SELECT id, context, book FROM words WHERE kindle_id=?", (key,)).fetchone()
            context = (row["usage"] or "").strip()
            book = (row["book"] or "").strip()
            if existing:
                con.execute("""
                    UPDATE words SET word=?, stem=?, lang=?, kindle_mastered=?,
                    context=?, book=?, looked_up_at=? WHERE id=?
                """, (word, row["stem"], row["lang"], int(row["category"] == 100),
                      context or existing["context"], book or existing["book"],
                      timestamp(row["timestamp"]), existing["id"]))
                updated += 1
            else:
                current = iso(now())
                con.execute("""
                    INSERT INTO words (kindle_id, word, stem, lang, context, book,
                    kindle_mastered, looked_up_at, created_at, due_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (key, word, row["stem"], row["lang"], context, book,
                      int(row["category"] == 100), timestamp(row["timestamp"]), current, current))
                added += 1
    return {"added": added, "updated": updated, "skipped": skipped}


def find_kindle_vocab(roots: list[Path] | None = None) -> Path | None:
    """Find Vocabulary Builder on a mounted Kindle USB volume."""
    if roots is None:
        try:
            roots = [path for path in Path("/Volumes").iterdir() if path.is_dir() and not path.is_symlink()]
        except OSError:
            roots = []
    for root in roots:
        for relative in ("system/vocabulary/vocab.db", "documents/system/vocabulary/vocab.db"):
            candidate = root / relative
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue
    return None


def sync_kindle_once(roots: list[Path] | None = None) -> dict:
    source = find_kindle_vocab(roots)
    if source is None:
        return {"found": False, "message": "No vocab.db was found on a mounted Kindle drive. Newer Kindles may use MTP over USB; in that case, copy vocab.db with a USB file manager and import the copy here."}
    try:
        payload = source.read_bytes()
    except OSError as exc:
        raise ValueError(f"Could not read {source}: {exc}") from exc
    digest = hashlib.sha256(payload).hexdigest()
    with connect() as con:
        previous = con.execute("SELECT value FROM sync_state WHERE key='kindle_digest'").fetchone()
    if previous and previous[0] == digest:
        return {"found": True, "changed": False, "source": str(source)}
    result = import_vocab(payload)
    completed = iso(now())
    with connect() as con:
        con.execute("INSERT OR REPLACE INTO sync_state (key, value) VALUES ('kindle_digest', ?)", (digest,))
        con.execute("INSERT OR REPLACE INTO sync_state (key, value) VALUES ('last_sync_at', ?)", (completed,))
        con.execute("INSERT OR REPLACE INTO sync_state (key, value) VALUES ('last_sync_source', ?)", (str(source),))
    return {"found": True, "changed": True, "source": str(source), "synced_at": completed, **result}


def watch_kindle():
    """Import changes when a Kindle USB volume appears while the app runs."""
    while True:
        try:
            sync_kindle_once()
        except (ValueError, sqlite3.DatabaseError, OSError) as exc:
            print(f"Kindle sync: {exc}", flush=True)
        time.sleep(20)


def schedule(interval: float, ease: float, repetitions: int, lapses: int, rating: str):
    if rating == "again":
        return 0, max(1.3, ease - 0.2), 0, lapses + 1, timedelta(minutes=10)
    if rating == "hard":
        return max(1, interval * 1.2), max(1.3, ease - 0.15), repetitions + 1, lapses, None
    if rating == "good":
        days = 1 if repetitions == 0 else (3 if repetitions == 1 else max(1, interval * ease))
        return days, ease, repetitions + 1, lapses, None
    if rating == "easy":
        days = 4 if repetitions == 0 else max(4, interval * ease * 1.3)
        return days, ease + 0.15, repetitions + 1, lapses, None
    raise ValueError("Rating must be again, hard, good, or easy.")


def stats(con):
    current = iso(now())
    row = con.execute("""
        SELECT COUNT(*) total,
          COALESCE(SUM(CASE WHEN suspended=0 AND due_at<=? THEN 1 ELSE 0 END), 0) due,
          COALESCE(SUM(CASE WHEN repetitions=0 THEN 1 ELSE 0 END), 0) new,
          COALESCE(SUM(CASE WHEN repetitions>0 THEN 1 ELSE 0 END), 0) learning
        FROM words
    """, (current,)).fetchone()
    local_midnight = datetime.now(ZoneInfo("Europe/Zagreb")).replace(hour=0, minute=0, second=0, microsecond=0)
    reviewed = con.execute("SELECT COUNT(*) FROM reviews WHERE reviewed_at >= ?", (iso(local_midnight.astimezone(timezone.utc)),)).fetchone()[0]
    return {"total": row["total"], "due": row["due"], "new": row["new"], "learning": row["learning"], "reviewed_today": reviewed}


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length > MAX_UPLOAD:
            raise ValueError("File is too large (50 MB limit).")
        return self.rfile.read(length)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            data = (ROOT / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif path == "/api/state":
            with connect() as con:
                words = [dict(r) for r in con.execute("SELECT * FROM words ORDER BY due_at ASC, id DESC")]
                sync = {row["key"]: row["value"] for row in con.execute("SELECT key, value FROM sync_state")}
                self.respond(200, {"stats": stats(con), "words": words, "sync": sync})
        else:
            self.respond(404, {"error": "Not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            if path == "/api/import":
                result = import_vocab(self.body())
            elif path == "/api/sync":
                result = sync_kindle_once()
            else:
                data = json.loads(self.body())
                with connect() as con:
                    if path == "/api/words":
                        word = str(data.get("word", "")).strip()
                        if not word:
                            raise ValueError("Enter a word.")
                        lang = str(data.get("lang", "en"))
                        if lang not in ("en", "es"):
                            raise ValueError("Choose English or Spanish.")
                        current = iso(now())
                        cur = con.execute("INSERT INTO words (word, lang, meaning, context, created_at, due_at) VALUES (?, ?, ?, ?, ?, ?)",
                                          (word, lang, str(data.get("meaning", "")).strip(), str(data.get("context", "")).strip(), current, current))
                        result = {"id": cur.lastrowid}
                    elif path.startswith("/api/words/") and path.endswith("/review"):
                        word_id = int(path.split("/")[3])
                        row = con.execute("SELECT * FROM words WHERE id=?", (word_id,)).fetchone()
                        if not row:
                            self.respond(404, {"error": "Word not found"})
                            return
                        rating = data.get("rating")
                        interval, ease, repetitions, lapses, minutes = schedule(row["interval_days"], row["ease"], row["repetitions"], row["lapses"], rating)
                        current = now()
                        due = current + (minutes if minutes else timedelta(days=interval))
                        con.execute("UPDATE words SET interval_days=?, ease=?, repetitions=?, lapses=?, due_at=? WHERE id=?",
                                    (interval, ease, repetitions, lapses, iso(due), word_id))
                        con.execute("INSERT INTO reviews (word_id, rating, reviewed_at) VALUES (?, ?, ?)", (word_id, rating, iso(current)))
                        result = {"due_at": iso(due)}
                    elif path.startswith("/api/words/"):
                        word_id = int(path.split("/")[3])
                        allowed = {"meaning", "context", "suspended", "lang"}
                        fields = {k: data[k] for k in allowed if k in data}
                        if not fields:
                            raise ValueError("No changes supplied.")
                        if "lang" in fields and fields["lang"] not in ("en", "es"):
                            raise ValueError("Choose English or Spanish.")
                        if "suspended" in fields:
                            fields["suspended"] = int(bool(fields["suspended"]))
                        query = ", ".join(f"{key}=?" for key in fields)
                        cur = con.execute(f"UPDATE words SET {query} WHERE id=?", (*fields.values(), word_id))
                        if cur.rowcount == 0:
                            self.respond(404, {"error": "Word not found"})
                            return
                        result = {"ok": True}
                    else:
                        self.respond(404, {"error": "Not found"})
                        return
            self.respond(200, result)
        except (ValueError, json.JSONDecodeError, sqlite3.DatabaseError) as exc:
            self.respond(400, {"error": str(exc)})


if __name__ == "__main__":
    connect().close()
    threading.Thread(target=watch_kindle, daemon=True).start()
    host = "127.0.0.1"
    port = int(os.environ.get("PORT", "8000"))
    print(f"Kindle Language is ready at http://{host}:{port}")
    ThreadingHTTPServer((host, port), Handler).serve_forever()
