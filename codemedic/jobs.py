"""Bounded fixture job lifecycle and durable history."""
import json
import sqlite3
from contextlib import closing, contextmanager
from threading import Event, Lock, Thread
import uuid

from .cli import demo_report
from .engine import JobCancelled


class Jobs:
    def __init__(self, path, run=demo_report):
        self.path = path
        self.run = run
        self.lock = Lock()
        self.active = None
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, fixture TEXT NOT NULL, status TEXT NOT NULL,
                stage TEXT NOT NULL, report TEXT, error TEXT,
                created TEXT DEFAULT CURRENT_TIMESTAMP
            )""")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 1 and db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='reports'"
            ).fetchone():
                db.execute("""INSERT INTO jobs (id, fixture, status, stage, report)
                            SELECT lower(hex(randomblob(16))), fixture, 'completed', 'Completed', report
                            FROM reports""")
            if version < 2:
                db.execute("PRAGMA user_version = 2")
            db.execute("""UPDATE jobs SET status='interrupted', stage='Server restarted'
                        WHERE status='running'""")

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def start(self, fixture):
        with self.lock:
            if self.active is not None:
                return None
            job = uuid.uuid4().hex
            stop = Event()
            with self.connect() as db:
                db.execute("INSERT INTO jobs (id, fixture, status, stage) VALUES (?, ?, 'running', 'Starting')",
                           (job, fixture))
                db.execute("""DELETE FROM jobs WHERE id IN
                            (SELECT id FROM jobs ORDER BY rowid DESC LIMIT -1 OFFSET 100)""")
            self.active = job, stop
            Thread(target=self.execute, args=(job, fixture, stop), daemon=True).start()
            return job

    def execute(self, job, fixture, stop):
        def progress(stage):
            with self.connect() as db:
                db.execute("UPDATE jobs SET stage=? WHERE id=?", (stage, job))

        try:
            result = self.run(fixture, stop.is_set, progress)
            status, error = ("cancelled", None) if stop.is_set() else ("completed", None)
            report = None if stop.is_set() else json.dumps(result, ensure_ascii=True)
        except JobCancelled:
            status, report, error = "cancelled", None, None
        except Exception as exc:
            status, report, error = "failed", None, str(exc)[:500]
        try:
            with self.connect() as db:
                db.execute("UPDATE jobs SET status=?, stage=?, report=?, error=? WHERE id=?",
                           (status, status.capitalize(), report, error, job))
        finally:
            with self.lock:
                self.active = None

    def cancel(self, job):
        with self.lock:
            if self.active is None or self.active[0] != job:
                return False
            self.active[1].set()
            return True

    def get(self, job):
        with self.connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["report"] = json.loads(row["report"]) if row["report"] else None
        return result

    def history(self):
        with self.connect() as db:
            rows = db.execute("""SELECT id, fixture, status, stage, created
                               FROM jobs ORDER BY rowid DESC LIMIT 30""").fetchall()
        return [dict(row) for row in rows]

    def latest(self):
        with self.connect() as db:
            rows = db.execute("""SELECT fixture, report FROM jobs WHERE status='completed'
                               ORDER BY rowid""").fetchall()
        return {row["fixture"]: json.loads(row["report"]) for row in rows}
