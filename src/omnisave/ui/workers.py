"""Run downloads on background threads so the window never freezes."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Signal

from ..core import DownloadCancelled, Downloader, DownloadError, Progress, Quality


class JobSignals(QObject):
    """Qt delivers these on the UI thread, so slots can touch widgets safely."""

    started = Signal()
    probed = Signal(object)  # MediaInfo
    progress = Signal(object)  # Progress
    finished = Signal(object)  # DownloadResult
    failed = Signal(object)  # DownloadError (message, needs_login, session_expired)
    cancelled = Signal()


class DownloadJob(QRunnable):
    # Progress hooks fire many times a second; the UI only needs ~8 updates/s.
    MIN_INTERVAL = 0.12

    def __init__(self, downloader: Downloader, url: str, folder: Path, quality: Quality) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.downloader = downloader
        self.url = url
        self.folder = folder
        self.quality = quality
        self.signals = JobSignals()
        self._cancel = threading.Event()
        self._last_emit = 0.0
        self._last_stage = ""

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def is_cancelled(self) -> bool:
        return self._cancel.is_set()

    def run(self) -> None:  # called on a worker thread
        if self._cancel.is_set():
            self.signals.cancelled.emit()
            return
        self.signals.started.emit()
        try:
            info = self.downloader.probe(self.url)
            self.signals.probed.emit(info)
            if self._cancel.is_set():
                raise DownloadCancelled("Download cancelled")
            result = self.downloader.download(self.url, self.folder, self.quality, self._on_progress, self._cancel)
        except DownloadCancelled:
            self.signals.cancelled.emit()
        except DownloadError as exc:
            self.signals.failed.emit(exc)
        except Exception as exc:  # never let a worker crash the app
            self.signals.failed.emit(DownloadError(f"Unexpected error: {exc}"))
        else:
            self.signals.finished.emit(result)

    def _on_progress(self, progress: Progress) -> None:
        now = time.monotonic()
        if progress.stage == self._last_stage and now - self._last_emit < self.MIN_INTERVAL:
            return
        self._last_emit, self._last_stage = now, progress.stage
        self.signals.progress.emit(progress)
