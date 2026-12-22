"""Remember finished downloads in a small SQLite database."""

from __future__ import annotations

import json
import os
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

    Pass ``":memory:"`` as the path for a store that is gone when the app closes.
    A damaged database is set aside as "history.db.bad" and a new one started.
    """

    def __init__(self, path: Path | str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        try:
            self._open(path)
        except sqlite3.OperationalError:  # locked or not writable: nothing wrong with the file itself
            self._db.close()
            raise
        except sqlite3.DatabaseError:
            self._db.close()
            os.replace(path, f"{path}.bad")
            self._open(path)

    def _open(self, path: Path | str) -> None:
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
        self._db.execute("SELECT * FROM downloads").fetchall()  # damage further in shows only when it is read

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

    def recent(self, limit: int | None = None) -> list[HistoryEntry]:
        """The newest downloads first; all of them without a ``limit``."""
        rows = self._db.execute(
            "SELECT url, title, platform, quality, files, finished_at FROM downloads ORDER BY id DESC LIMIT ?",
            (-1 if limit is None else limit,),
        ).fetchall()
        entries = []
        for url, title, platform, quality, files, finished_at in rows:
            try:
                paths, when = [Path(f) for f in json.loads(files)], datetime.fromisoformat(finished_at)
                entries.append(HistoryEntry(url, title, Platform(platform), quality, paths, when))
            except (ValueError, TypeError):  # one odd row mustn't hide the others
                continue
        return entries

    def clear(self) -> None:
        self._db.execute("DELETE FROM downloads")
        self._db.commit()

    def close(self) -> None:
        self._db.close()
