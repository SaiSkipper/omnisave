"""The main window: sidebar + pages, and the glue between the UI and the core."""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThreadPool
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core import Downloader, History, HistoryEntry, Platform, Quality, Settings, detect_platform, looks_like_url
from ..core.settings import app_data_dir
from . import theme
from .icons import app_icon, icon, logo
from .pages import DownloadsPage, HistoryPage, SettingsPage
from .widgets import DownloadCard, ThumbnailLoader, Toast
from .workers import DownloadJob


class MainWindow(QMainWindow):
    def __init__(self, data_dir: Path | None = None) -> None:
        super().__init__()
        self.data_dir = data_dir or app_data_dir()
        self.settings_path = self.data_dir / "settings.json"
        self.settings = Settings.load(self.settings_path)
        self.history = History(self.data_dir / "history.db")
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(self.settings.max_parallel)
        self.thumbs = ThumbnailLoader()
        self.jobs: dict[DownloadCard, DownloadJob] = {}
        self._last_clipboard = ""

        self.setWindowTitle("OmniSave")
        self.setWindowIcon(app_icon())
        self.resize(1180, 760)
        self.setMinimumSize(900, 600)
        self.setAcceptDrops(True)

        root = QWidget()
        root.setObjectName("root")
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setCentralWidget(root)

        self.downloads = DownloadsPage(self.settings)
        self.history_page = HistoryPage(self.history)
        self.settings_page = SettingsPage(self.settings)
        self.stack = QStackedWidget()
        for page in (self.downloads, self.history_page, self.settings_page):
            self.stack.addWidget(page)

        layout.addWidget(self._sidebar())
        layout.addWidget(self.stack, 1)

        self.toast = Toast(root)
        self.downloads.download_requested.connect(self.start_download)
        self.history_page.redownload_requested.connect(self._redownload)
        self.settings_page.changed.connect(self._settings_changed)

        paste = QAction(self)
        paste.setShortcut(QKeySequence.StandardKey.Paste)
        paste.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        paste.triggered.connect(self._paste_shortcut)
        self.addAction(paste)

        QGuiApplication.instance().applicationStateChanged.connect(self._on_app_state)

    # ------------------------------------------------------------------ layout
    def _sidebar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("sidebar")
        bar.setFixedWidth(232)
        v = QVBoxLayout(bar)
        v.setContentsMargins(18, 24, 18, 18)
        v.setSpacing(6)

        brand = QHBoxLayout()
        mark = QLabel()
        mark.setPixmap(logo(80).scaled(40, 40, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation))
        names = QVBoxLayout()
        names.setSpacing(0)
        title = QLabel("OmniSave")
        title.setObjectName("brand")
        sub = QLabel("Every platform. One app.")
        sub.setObjectName("brandSub")
        names.addWidget(title)
        names.addWidget(sub)
        brand.addWidget(mark)
        brand.addSpacing(6)
        brand.addLayout(names)
        brand.addStretch()
        v.addLayout(brand)
        v.addSpacing(28)

        self.nav = QButtonGroup(self)
        for index, (name, text) in enumerate([("download", "Downloads"), ("history", "History"), ("settings", "Settings")]):
            button = QPushButton(f"   {text}")
            button.setObjectName("navButton")
            button.setIcon(icon(name, theme.MUTED))
            button.setIconSize(QSize(18, 18))
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.nav.addButton(button, index)
            v.addWidget(button)
        self.nav.button(0).setChecked(True)
        self.nav.idClicked.connect(self._go_to)
        v.addStretch()
        foot = QLabel(f"v{__version__}  ·  Made with Python + Qt")
        foot.setObjectName("sidebarFoot")
        v.addWidget(foot)
        return bar

    def _go_to(self, index: int) -> None:
        if index == 1:
            self.history_page.reload()
        self.nav.button(index).setChecked(True)
        self.stack.setCurrentIndex(index)

    # --------------------------------------------------------------- downloads
    def _make_downloader(self) -> Downloader:
        return Downloader(cookies_from_browser=self.settings.cookies_browser or None)

    def start_download(self, url: str, quality: Quality) -> None:
        if not looks_like_url(url):
            self.toast.show_message("That doesn't look like a link.")
            return
        if detect_platform(url) is Platform.OTHER:
            self.toast.show_message("Only YouTube, Instagram, TikTok and Pinterest links are supported.")
            return
        card = DownloadCard(url if "://" in url else "https://" + url, detect_platform(url), quality)
        card.remove_requested.connect(lambda: self._remove(card))
        card.retry_requested.connect(lambda: self._retry(card))
        card.cancel_requested.connect(lambda: self._cancel(card))
        self.downloads.add_card(card)
        self._run_job(card)
        self.nav.button(0).setChecked(True)
        self._go_to(0)

    def _run_job(self, card: DownloadCard) -> None:
        job = DownloadJob(self._make_downloader(), card.url, Path(self.settings.download_dir), card.quality)
        s = job.signals
        s.started.connect(card.on_started)
        s.probed.connect(lambda info: self._on_probed(card, info))
        s.progress.connect(card.on_progress)
        s.finished.connect(lambda result: self._on_finished(card, result))
        s.failed.connect(lambda msg: (card.on_failed(msg), self.downloads.refresh_counts()))
        s.cancelled.connect(lambda: (card.on_cancelled(), self.downloads.refresh_counts()))
        self.jobs[card] = job
        self.pool.start(job)
        self.downloads.refresh_counts()

    def _on_probed(self, card: DownloadCard, info) -> None:
        card.on_probed(info)
        if info.thumbnail:
            self.thumbs.load(info.thumbnail, card.thumb)

    def _on_finished(self, card: DownloadCard, result) -> None:
        card.on_finished(result)
        self.downloads.refresh_counts()
        title = card.info.title if card.info else card.url
        self.history.add(HistoryEntry(card.url, title, detect_platform(card.url), card.quality.value,
                                      result.files, datetime.now()))
        self.toast.show_message(f"Saved  “{title[:60]}”")

    def _cancel(self, card: DownloadCard) -> None:
        job = self.jobs.get(card)
        if job:
            job.cancel()
            if self.pool.tryTake(job):  # still waiting: it will never run, so finish it here
                card.on_cancelled()
                self.downloads.refresh_counts()
            else:
                card.status.setText("Cancelling…")

    def _retry(self, card: DownloadCard) -> None:
        card.reset_for_retry()
        self._run_job(card)

    def _remove(self, card: DownloadCard) -> None:
        self.jobs.pop(card, None)
        self.downloads.remove_card(card)

    def _redownload(self, url: str) -> None:
        self.start_download(url, self.settings.quality_enum)

    # ---------------------------------------------------------------- settings
    def _settings_changed(self) -> None:
        self.settings.save(self.settings_path)
        self.pool.setMaxThreadCount(self.settings.max_parallel)

    # ------------------------------------------------------- clipboard & drops
    def _paste_shortcut(self) -> None:
        if not self.downloads.input.hasFocus():
            self._go_to(0)
            self.nav.button(0).setChecked(True)
            self.downloads.set_url(QGuiApplication.clipboard().text())
        else:
            self.downloads.input.paste()

    def _on_app_state(self, state: Qt.ApplicationState) -> None:
        if state != Qt.ApplicationState.ApplicationActive or not self.settings.watch_clipboard:
            return
        text = QGuiApplication.clipboard().text().strip()
        if (text and text != self._last_clipboard and looks_like_url(text)
                and detect_platform(text) is not Platform.OTHER and not self.downloads.input.text()):
            self._last_clipboard = text
            self.downloads.set_url(text)
            self.toast.show_message(f"{detect_platform(text).value} link from your clipboard is ready — press Enter")

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        data = event.mimeData()
        text = data.urls()[0].toString() if data.hasUrls() else data.text()
        self._go_to(0)
        self.nav.button(0).setChecked(True)
        self.downloads.set_url(text)

    def closeEvent(self, event) -> None:  # noqa: N802
        for job in self.jobs.values():
            job.cancel()
        self.pool.clear()
        self.pool.waitForDone(3000)
        self.history.close()
        super().closeEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        _dark_title_bar(self)


def _dark_title_bar(window: QWidget) -> None:
    """Ask Windows 10/11 for a dark title bar to match the app."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(int(window.winId()), 20, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


def run(argv: list[str] | None = None) -> int:
    app = QApplication.instance() or QApplication(argv or sys.argv)
    app.setApplicationName("OmniSave")
    app.setStyle("Fusion")
    app.setStyleSheet(theme.STYLE_SHEET)
    app.setWindowIcon(app_icon())
    window = MainWindow()
    window.show()
    return app.exec()
