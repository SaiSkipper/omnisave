"""Remember finished downloads in a small SQLite database."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .platforms import Platform


@dataclass(frozen=True)
class HistoryEntry:
    url: str
    title: str
    platform: Platform
    quality: str
    files: list[Path]
    finished_at: datetime


class History:
    """``add`` a finished download, read back the ``recent`` ones, or ``clear`` them all.

    Pass ``":memory:"`` as the path for a throw-away store (used by the tests).
    """

    def __init__(self, path: Path | str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS downloads (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   url TEXT NOT NULL,
                   title TEXT NOT NULL,
                   platform TEXT NOT NULL,
                   quality TEXT NOT NULL,
                   files TEXT NOT NULL,
                   finished_at TEXT NOT NULL
               )"""
        )
        self._db.commit()

    def add(self, entry: HistoryEntry) -> None:
        self._db.execute(
            "INSERT INTO downloads (url, title, platform, quality, files, finished_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                entry.url,
                entry.title,
                entry.platform.value,
                entry.quality,
                json.dumps([str(f) for f in entry.files]),
                entry.finished_at.isoformat(timespec="seconds"),
            ),
        )
        self._db.commit()

    def recent(self, limit: int = 200) -> list[HistoryEntry]:
        rows = self._db.execute(
            "SELECT url, title, platform, quality, files, finished_at FROM downloads ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            HistoryEntry(
                url=url,
                title=title,
                platform=Platform(platform),
                quality=quality,
                files=[Path(f) for f in json.loads(files)],
                finished_at=datetime.fromisoformat(finished_at),
            )
            for url, title, platform, quality, files, finished_at in rows
        ]

    def clear(self) -> None:
        self._db.execute("DELETE FROM downloads")
        self._db.commit()

    def close(self) -> None:
        self._db.close()
