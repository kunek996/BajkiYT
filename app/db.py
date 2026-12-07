"""SQLite storage for videos and their review status."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

# Status flow:
#   queued -> generating -> ready (waiting for review) -> approved -> published
#                        \-> failed                    \-> rejected
STATUS_LABELS = {
    "queued": "W kolejce",
    "generating": "Generowanie",
    "ready": "Do przeglądu",
    "approved": "Zatwierdzony",
    "uploading": "Wysyłanie na YouTube",
    "published": "Opublikowany",
    "rejected": "Odrzucony",
    "failed": "Błąd",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL,
    stage TEXT DEFAULT '',
    error TEXT DEFAULT '',
    topic TEXT DEFAULT '',
    demo INTEGER DEFAULT 0,
    title TEXT DEFAULT '',
    description TEXT DEFAULT '',
    tags TEXT DEFAULT '[]',
    thumbnail_text TEXT DEFAULT '',
    duration_sec REAL DEFAULT 0,
    cost_usd REAL DEFAULT 0,
    publish_at TEXT DEFAULT '',
    youtube_id TEXT DEFAULT '',
    youtube_url TEXT DEFAULT ''
);
"""


def now() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


class DB:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def _exec(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self.lock, self._conn() as c:
            return c.execute(sql, params)

    def _rows(self, sql: str, params: tuple = ()) -> list[dict]:
        with self.lock, self._conn() as c:
            return [self._to_dict(r) for r in c.execute(sql, params).fetchall()]

    @staticmethod
    def _to_dict(row: sqlite3.Row) -> dict:
        d = dict(row)
        d["tags"] = json.loads(d.get("tags") or "[]")
        d["status_label"] = STATUS_LABELS.get(d["status"], d["status"])
        return d

    # --- create / read -------------------------------------------------
    def create(self, topic: str = "", demo: bool = False) -> int:
        ts = now()
        cur = self._exec(
            "INSERT INTO videos (created_at, updated_at, status, topic, demo) VALUES (?, ?, 'queued', ?, ?)",
            (ts, ts, topic.strip(), int(demo)),
        )
        return int(cur.lastrowid)

    def get(self, video_id: int) -> dict | None:
        rows = self._rows("SELECT * FROM videos WHERE id = ?", (video_id,))
        return rows[0] if rows else None

    def list(self, statuses: list[str] | None = None, limit: int = 200) -> list[dict]:
        if statuses:
            marks = ",".join("?" * len(statuses))
            return self._rows(
                f"SELECT * FROM videos WHERE status IN ({marks}) ORDER BY id DESC LIMIT ?",
                (*statuses, limit),
            )
        return self._rows("SELECT * FROM videos ORDER BY id DESC LIMIT ?", (limit,))

    def next_queued(self) -> dict | None:
        rows = self._rows("SELECT * FROM videos WHERE status = 'queued' ORDER BY id LIMIT 1")
        return rows[0] if rows else None

    def count(self, statuses: list[str]) -> int:
        marks = ",".join("?" * len(statuses))
        with self.lock, self._conn() as c:
            return c.execute(f"SELECT COUNT(*) FROM videos WHERE status IN ({marks})", statuses).fetchone()[0]

    def count_created_since(self, since: str, include_demo: bool = False) -> int:
        sql = "SELECT COUNT(*) FROM videos WHERE created_at >= ?"
        if not include_demo:
            sql += " AND demo = 0"
        with self.lock, self._conn() as c:
            return c.execute(sql, (since,)).fetchone()[0]

    def recent_titles(self, limit: int = 60) -> list[str]:
        rows = self._rows(
            "SELECT * FROM videos WHERE title != '' AND status != 'failed' ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [r["title"] for r in rows]

    def latest_publish_at(self) -> str:
        with self.lock, self._conn() as c:
            row = c.execute(
                "SELECT MAX(publish_at) FROM videos WHERE publish_at != '' AND status IN ('approved','uploading','published')"
            ).fetchone()
        return row[0] or ""

    # --- update --------------------------------------------------------
    def update(self, video_id: int, **fields) -> None:
        if not fields:
            return
        if "tags" in fields and not isinstance(fields["tags"], str):
            fields["tags"] = json.dumps(fields["tags"], ensure_ascii=False)
        fields["updated_at"] = now()
        cols = ", ".join(f"{k} = ?" for k in fields)
        self._exec(f"UPDATE videos SET {cols} WHERE id = ?", (*fields.values(), video_id))

    def delete(self, video_id: int) -> None:
        self._exec("DELETE FROM videos WHERE id = ?", (video_id,))

    def reset_interrupted(self) -> None:
        """After a restart nothing is generating any more: mark such rows as failed."""
        self._exec(
            "UPDATE videos SET status = 'failed', error = 'Przerwane przez restart narzędzia', updated_at = ? "
            "WHERE status = 'generating'",
            (now(),),
        )
        self._exec(
            "UPDATE videos SET status = 'approved', updated_at = ? WHERE status = 'uploading'",
            (now(),),
        )
