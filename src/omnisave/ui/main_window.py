"""The main window: sidebar + pages, and the glue between the UI and the core."""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, QThreadPool
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core import (
    Downloader,
    DownloadError,
    History,
    HistoryEntry,
    Platform,
    Quality,
    Settings,
    detect_platform,
    looks_like_url,
)
from ..core.session import SessionStore, default_protector
from ..core.settings import app_data_dir
from . import theme
from .icons import app_icon, icon, logo
from .pages import DownloadsPage, HistoryPage, SettingsPage
from .widgets import DownloadCard, ThumbnailLoader, Toast, dark_title_bar
from .workers import DownloadJob


class MainWindow(QMainWindow):
    def __init__(self, data_dir: Path | None = None) -> None:
        super().__init__()
        self.data_dir = data_dir or app_data_dir()
        self.settings_path = self.data_dir / "settings.json"
        self.settings = Settings.load(self.settings_path)
        try:
            self.history = History(self.data_dir / "history.db")
        except (sqlite3.Error, OSError):  # locked, or the folder isn't writable: downloads still work
            self.history = History(":memory:")
        self.instagram = SessionStore(self.data_dir / "instagram.session", default_protector())
        self.instagram_session = self.instagram.load()  # cookies.txt text, or None when signed out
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
        self.settings_page.instagram_sign_in_requested.connect(self.sign_in_to_instagram)
        self.settings_page.instagram_sign_out_requested.connect(self._sign_out_of_instagram)
        self.settings_page.set_instagram_signed_in(self.instagram_session is not None)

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
        return Downloader(
            cookies_from_browser=self.settings.cookies_browser or None,
            instagram_cookies=self.instagram_session,
        )

    def start_download(self, url: str, quality: Quality) -> None:
        if not looks_like_url(url):
            self.toast.show_message("That doesn't look like a link.")
            return
        if detect_platform(url) is Platform.OTHER:
            self.toast.show_message("Only YouTube, Instagram, TikTok and Pinterest links are supported.")
            return
        url = url if "://" in url else "https://" + url
        if any(c.is_active and c.url == url and c.quality is quality for c in self.downloads.cards()):
            self.toast.show_message("That link is already downloading.")  # twice at once, the two would clash
            return
        card = DownloadCard(url, detect_platform(url), quality)
        card.remove_requested.connect(lambda: self._remove(card))
        card.retry_requested.connect(lambda: self._retry(card))
        card.cancel_requested.connect(lambda: self._cancel(card))
        card.sign_in_requested.connect(lambda: self.sign_in_to_instagram(retry=card))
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
        used = self.instagram_session  # the sign-in this download was given
        s.finished.connect(lambda result: self._on_finished(card, result, used))
        s.failed.connect(lambda error: self._on_failed(card, error, used))
        s.cancelled.connect(lambda: (card.on_cancelled(), self.downloads.refresh_counts()))
        self.jobs[card] = job
        self.pool.start(job)
        self.downloads.refresh_counts()

    def _on_probed(self, card: DownloadCard, info) -> None:
        card.on_probed(info)
        if info.thumbnail:
            self.thumbs.load(info.thumbnail, card.thumb)

    def _on_finished(self, card: DownloadCard, result, used_session: str | None) -> None:
        card.on_finished(result)
        self.downloads.refresh_counts()
        title = card.info.title if card.info else card.url
        try:
            self.history.add(HistoryEntry(card.url, title, detect_platform(card.url), card.quality.value,
                                          result.files, datetime.now()))
        except sqlite3.Error:  # disk full, database locked: the file itself is saved
            pass
        self.toast.show_message(f"Saved  “{title[:60]}”")
        if result.session_expired:
            self._forget_instagram_session(used_session)

    def _on_failed(self, card: DownloadCard, error: DownloadError, used_session: str | None) -> None:
        card.on_failed(error)
        self.downloads.refresh_counts()
        if error.session_expired:
            self._forget_instagram_session(used_session)

    # --------------------------------------------------------------- instagram
    def sign_in_to_instagram(self, retry: DownloadCard | None = None) -> None:
        """Open Instagram's sign-in page; on success keep the session and retry ``retry``."""
        from .login_dialog import InstagramLoginDialog  # Qt WebEngine is big; load it only when needed

        dialog = InstagramLoginDialog(self)
        try:
            if not dialog.exec() or not dialog.session:
                return
            try:
                self.instagram.save(dialog.session)
            except (OSError, ValueError):
                self.toast.show_message("Signed in for now, but the sign-in couldn't be saved for next time.")
            self.instagram_session = dialog.session
        finally:
            dialog.deleteLater()
        self.settings_page.set_instagram_signed_in(True)
        self.toast.show_message("Signed in to Instagram")
        if retry is not None and retry in self.jobs and not retry.is_active:
            self._retry(retry)

    def _sign_out_of_instagram(self) -> None:
        self.instagram.clear()
        self.instagram_session = None
        self.settings_page.set_instagram_signed_in(False)
        self.toast.show_message("Signed out of Instagram")

    def _forget_instagram_session(self, expired: str | None) -> None:
        if expired is None or expired != self.instagram_session:
            return  # already forgotten, or the user has signed in again since that download started
        self.instagram.clear()
        self.instagram_session = None
        self.settings_page.set_instagram_signed_in(False)
        self.toast.show_message("Your Instagram sign-in expired. Sign in again in Settings for private posts.", 4500)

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
        try:
            self.settings.save(self.settings_path)
        except OSError as exc:
            self.toast.show_message(f"Your settings couldn't be saved: {exc.strerror or exc}")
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
        dark_title_bar(self)


def _show_errors(app: QApplication) -> None:
    """Show an unexpected error in the window: the Windows download has no console to print one to."""
    showing = False

    def show(kind, error, trace) -> None:
        nonlocal showing
        if sys.stderr:
            sys.__excepthook__(kind, error, trace)
        if not showing and QThread.currentThread() is app.thread():  # one at a time, and only from the window's thread
            showing = True
            QMessageBox.critical(None, "Something went wrong",
                                 f"That did not work because of an unexpected error:\n\n{kind.__name__}: {error}")
            showing = False

    sys.excepthook = show


def run(argv: list[str] | None = None) -> int:
    # Qt WebEngine (the Instagram sign-in window) needs this before the app object exists.
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication.instance() or QApplication(argv or sys.argv)
    app.setApplicationName("OmniSave")
    _show_errors(app)
    app.setStyle("Fusion")
    app.setStyleSheet(theme.STYLE_SHEET)
    app.setWindowIcon(app_icon())
    window = MainWindow()
    window.show()
    return app.exec()
