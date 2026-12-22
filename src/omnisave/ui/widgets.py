"""Reusable widgets: platform chips, download cards, thumbnails and toasts."""

from __future__ import annotations

import os
import subprocess
import sys
from html import escape
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..core import DownloadError, DownloadResult, MediaInfo, Platform, Progress, Quality, is_media
from . import theme
from .icons import icon

THUMB_W, THUMB_H = 144, 81


# ------------------------------------------------------------------ formatting
def human_bytes(n: float | None) -> str:
    if not n:
        return "—"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def human_time(seconds: float | None) -> str:
    if seconds is None:
        return ""
    seconds = int(seconds)
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def open_path(path: Path) -> None:
    """Open a downloaded media file, or a folder. Never runs other file types."""
    if path.is_dir() or is_media(path):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
    else:
        reveal_in_folder(path)


def reveal_in_folder(path: Path) -> None:
    if sys.platform == "win32" and path.is_file():
        explorer = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "explorer.exe"
        subprocess.Popen([str(explorer), "/select,", str(path)])  # list form: no shell, no injection
    else:
        folder = path if path.is_dir() else path.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


def dark_title_bar(window: QWidget) -> None:
    """Ask Windows 10/11 for a dark title bar to match the app."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(int(window.winId()), 20, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


# ------------------------------------------------------------------ small pieces
class PlatformChip(QLabel):
    """A rounded pill showing a platform name in its colour."""

    def __init__(self, platform: Platform = Platform.OTHER, text: str | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.set_platform(platform, text)

    def set_platform(self, platform: Platform, text: str | None = None) -> None:
        color = QColor(theme.PLATFORM_COLORS[platform])
        self.setText(text or platform.value)
        self.setStyleSheet(
            f"background: rgba({color.red()},{color.green()},{color.blue()},38);"
            f"color: {color.name()}; border: 1px solid rgba({color.red()},{color.green()},{color.blue()},90);"
            "border-radius: 9px; padding: 3px 10px; font-weight: 700; font-size: 8.5pt;"
        )
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.adjustSize()
        self.updateGeometry()


def icon_button(name: str, tooltip: str, color: str = theme.MUTED) -> QPushButton:
    button = QPushButton()
    button.setObjectName("iconButton")
    button.setIcon(icon(name, color))
    button.setIconSize(QSize(18, 18))
    button.setToolTip(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


class Thumbnail(QLabel):
    """Rounded thumbnail; shows a gradient placeholder with the platform name until the image arrives."""

    def __init__(self, platform: Platform, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(THUMB_W, THUMB_H)
        self._platform = platform
        self._image: QPixmap | None = None

    def set_platform(self, platform: Platform) -> None:
        self._platform = platform
        self.update()

    def set_image(self, pixmap: QPixmap) -> None:
        self._image = pixmap
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt name)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(0, 0, self.width(), self.height(), 10, 10)
        painter.setClipPath(path)
        if self._image and not self._image.isNull():
            scaled = self._image.scaled(
                self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation
            )
            x = (scaled.width() - self.width()) // 2
            y = (scaled.height() - self.height()) // 2
            painter.drawPixmap(0, 0, scaled, x, y, self.width(), self.height())
        else:
            color = QColor(theme.PLATFORM_COLORS[self._platform])
            gradient = QLinearGradient(0, 0, self.width(), self.height())
            gradient.setColorAt(0, color.darker(260))
            gradient.setColorAt(1, QColor(theme.CARD_HOVER))
            painter.fillPath(path, gradient)
            painter.setPen(color)
            font = QFont(painter.font())
            font.setBold(True)
            font.setPointSizeF(9)
            painter.setFont(font)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._platform.value)


class ThumbnailLoader:
    """Fetches thumbnail images over HTTP without blocking the UI."""

    def __init__(self) -> None:
        self._manager = QNetworkAccessManager()

    MAX_BYTES = 5 * 1024 * 1024

    def load(self, url: str, target: Thumbnail) -> None:
        qurl = QUrl(url)
        if qurl.scheme() != "https":  # never read file:// or plain-http URLs that come from a website
            return
        request = QNetworkRequest(qurl)
        request.setHeader(QNetworkRequest.KnownHeaders.UserAgentHeader, "Mozilla/5.0")
        request.setAttribute(
            QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy
        )
        request.setTransferTimeout(15000)
        reply = self._manager.get(request)

        def check_size(received: int, _total: int) -> None:
            if received > self.MAX_BYTES:  # a "thumbnail" this big isn't one
                reply.abort()

        reply.downloadProgress.connect(check_size)

        def done() -> None:
            if reply.error() == QNetworkReply.NetworkError.NoError:
                pixmap = QPixmap()
                if pixmap.loadFromData(reply.readAll()):
                    try:
                        target.set_image(pixmap)
                    except RuntimeError:  # card was removed while the image was loading
                        pass
            reply.deleteLater()

        reply.finished.connect(done)


# ------------------------------------------------------------------ download card
class DownloadCard(QFrame):
    """One row in the queue. The window drives it through the ``on_*`` methods."""

    remove_requested = Signal()
    retry_requested = Signal()
    cancel_requested = Signal()
    sign_in_requested = Signal()  # sign in to Instagram, then retry

    def __init__(self, url: str, platform: Platform, quality: Quality, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("card")
        self.url = url
        self.quality = quality
        self.state = "queued"
        self.result: DownloadResult | None = None
        self.info: MediaInfo | None = None

        self.thumb = Thumbnail(platform)

        self.title = QLabel(url)
        self.title.setObjectName("cardTitle")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._set_tooltip(url)

        self.chip = PlatformChip(platform)
        self.quality_label = QLabel(quality.value)
        self.quality_label.setObjectName("subtle")
        self.status = QLabel("Waiting in queue…")
        self.status.setObjectName("muted")

        meta = QHBoxLayout()
        meta.setSpacing(8)
        meta.addWidget(self.chip)
        meta.addWidget(self.quality_label)
        meta.addStretch()
        meta.addWidget(self.status)

        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)

        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet(f"color: {theme.DANGER};")
        self.error.hide()
        # Titles, names and errors come from the site. As "rich text" a title like <img src=...> would
        # make Qt open that path, so they are always shown letter for letter.
        for label in (self.title, self.quality_label, self.status, self.error):
            label.setTextFormat(Qt.TextFormat.PlainText)

        self.btn_sign_in = QPushButton("Sign in to Instagram")
        self.btn_sign_in.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_sign_in.clicked.connect(self.sign_in_requested.emit)
        self.btn_sign_in.hide()
        sign_in_row = QHBoxLayout()
        sign_in_row.addWidget(self.btn_sign_in)
        sign_in_row.addStretch()

        middle = QVBoxLayout()
        middle.setSpacing(8)
        middle.addWidget(self.title)
        middle.addLayout(meta)
        middle.addWidget(self.error)
        middle.addLayout(sign_in_row)
        middle.addWidget(self.bar)

        self.btn_play = icon_button("play", "Open file", theme.TEXT)
        self.btn_folder = icon_button("folder", "Show in folder")
        self.btn_retry = icon_button("retry", "Try again")
        self.btn_cancel = icon_button("close", "Cancel")
        self.btn_remove = icon_button("close", "Remove from list")
        self.btn_play.clicked.connect(lambda: self.result and open_path(self.result.files[0]))
        self.btn_folder.clicked.connect(lambda: self.result and reveal_in_folder(self.result.files[0]))
        self.btn_retry.clicked.connect(self.retry_requested.emit)
        self.btn_cancel.clicked.connect(self.cancel_requested.emit)
        self.btn_remove.clicked.connect(self.remove_requested.emit)

        actions = QHBoxLayout()
        actions.setSpacing(2)
        for button in (self.btn_play, self.btn_folder, self.btn_retry, self.btn_cancel, self.btn_remove):
            actions.addWidget(button)

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 12, 12, 12)
        row.setSpacing(16)
        row.addWidget(self.thumb)
        row.addLayout(middle, 1)
        row.addLayout(actions)
        self._show_buttons()

    # -- states -----------------------------------------------------------
    @property
    def is_active(self) -> bool:
        return self.state in ("queued", "fetching", "downloading")

    def on_started(self) -> None:
        self._set_state("fetching", "Reading link…")
        self.bar.setRange(0, 0)  # busy animation

    def on_probed(self, info: MediaInfo) -> None:
        self.info = info
        title = info.title if not info.is_collection else f"{info.title}  ·  {info.entry_count} items"
        self.title.setText(title)
        self._set_tooltip(title, self.url)
        if info.uploader:
            self.quality_label.setText(f"{info.uploader}  ·  {self.quality.value}")

    def on_progress(self, progress: Progress) -> None:
        prefix = f"{progress.item_index}/{progress.item_count}  ·  " if progress.item_count > 1 else ""
        if progress.stage == "photos":
            self._set_state("downloading", prefix + "Saving photo…")
            self.bar.setRange(0, 0)
            return
        if progress.stage == "processing":
            self._set_state("downloading", prefix + ("Converting to MP3…" if self.quality is Quality.AUDIO_MP3 else "Finishing…"))
            self.bar.setRange(0, 0)
            return
        self._set_state("downloading", None)
        if progress.fraction is None:
            self.bar.setRange(0, 0)
            self.status.setText(prefix + human_bytes(progress.downloaded_bytes))
            return
        self.bar.setRange(0, 1000)
        self.bar.setValue(int(progress.fraction * 1000))
        parts = [f"{progress.fraction * 100:.0f}%"]
        if progress.speed:
            parts.append(f"{human_bytes(progress.speed)}/s")
        if progress.eta:
            parts.append(f"{human_time(progress.eta)} left")
        self.status.setText(prefix + "  ·  ".join(parts))

    def on_finished(self, result: DownloadResult) -> None:
        self.result = result
        size = sum(f.stat().st_size for f in result.files if f.exists())
        count = f"{len(result.files)} files  ·  " if len(result.files) > 1 else ""
        self._finish("done", f"{count}{human_bytes(size)}  ·  Saved", theme.SUCCESS)

    def on_failed(self, error: DownloadError) -> None:
        self._finish("failed", "Failed", theme.DANGER)
        self.error.setText(str(error))
        self.error.show()
        self.btn_sign_in.setVisible(error.needs_login)

    def on_cancelled(self) -> None:
        self._finish("cancelled", "Cancelled", theme.MUTED)

    def reset_for_retry(self) -> None:
        self.error.hide()
        self.btn_sign_in.hide()
        self.bar.setProperty("state", "")
        self._restyle(self.bar)
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self._set_state("queued", "Waiting in queue…")
        self.status.setStyleSheet("")

    # -- helpers ----------------------------------------------------------
    def _set_tooltip(self, *lines: str) -> None:
        # A tooltip has no plain-text mode, so the text is escaped.
        self.title.setToolTip("<p>" + "<br>".join(escape(line) for line in lines) + "</p>")

    def _finish(self, state: str, text: str, color: str) -> None:
        self._set_state(state, text)
        self.status.setStyleSheet(f"color: {color}; font-weight: 600;")
        self.bar.setRange(0, 1000)
        self.bar.setValue(1000 if state == "done" else self.bar.value())
        self.bar.setProperty("state", state)
        self._restyle(self.bar)

    def _set_state(self, state: str, text: str | None) -> None:
        self.state = state
        if text is not None:
            self.status.setText(text)
        self._show_buttons()

    def _show_buttons(self) -> None:
        done = self.state == "done"
        self.btn_play.setVisible(done)
        self.btn_folder.setVisible(done)
        self.btn_retry.setVisible(self.state in ("failed", "cancelled"))
        self.btn_cancel.setVisible(self.is_active)
        self.btn_remove.setVisible(not self.is_active)

    @staticmethod
    def _restyle(widget: QWidget) -> None:
        widget.style().unpolish(widget)
        widget.style().polish(widget)


# ------------------------------------------------------------------ toast
class Toast(QLabel):
    """A short message that fades in at the bottom of the window and fades out."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("toast")
        self.setTextFormat(Qt.TextFormat.PlainText)  # it shows titles that come from the sites
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._effect)
        self._fade = QPropertyAnimation(self._effect, b"opacity", self)
        self._fade.setDuration(220)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._timer = QTimer(self, singleShot=True, timeout=self._hide)
        self.hide()

    def show_message(self, text: str, ms: int = 2600) -> None:
        self.setText(text)
        self.adjustSize()
        parent = self.parentWidget()
        self.move((parent.width() - self.width()) // 2, parent.height() - self.height() - 28)
        self.raise_()
        self.show()
        self._fade.stop()
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()
        self._timer.start(ms)

    def _hide(self) -> None:
        self._fade.stop()
        self._fade.setStartValue(1.0)
        self._fade.setEndValue(0.0)
        self._fade.finished.connect(self.hide, Qt.ConnectionType.SingleShotConnection)
        self._fade.start()
