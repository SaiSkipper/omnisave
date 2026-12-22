"""The three screens: Downloads, History and Settings."""

from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSize, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core import History, Platform, Quality, Settings, detect_platform
from ..core.settings import usable_browsers
from . import theme
from .icons import icon
from .widgets import DownloadCard, PlatformChip, open_path, reveal_in_folder

_BROWSER_NAMES = {"": "Don't use a login", "firefox": "Firefox", "edge": "Edge", "chrome": "Chrome",
                  "brave": "Brave", "opera": "Opera"}
# Only browsers whose login can really be read here (on Windows, just Firefox).
BROWSERS = [(_BROWSER_NAMES[b], b) for b in usable_browsers()]


def page_header(title: str, subtitle: str) -> QVBoxLayout:
    box = QVBoxLayout()
    box.setSpacing(4)
    t = QLabel(title)
    t.setObjectName("pageTitle")
    s = QLabel(subtitle)
    s.setObjectName("pageSubtitle")
    box.addWidget(t)
    box.addWidget(s)
    return box


# =================================================================== Downloads
class DownloadsPage(QWidget):
    download_requested = Signal(str, object)  # url, Quality

    def __init__(self, settings: Settings, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 36, 40, 24)
        layout.setSpacing(20)
        layout.addLayout(page_header("Download anything", "YouTube, Instagram, TikTok and Pinterest — in one place."))

        # ---- the link box
        self.bar = QFrame()
        self.bar.setObjectName("inputBar")
        bar = QHBoxLayout(self.bar)
        bar.setContentsMargins(14, 10, 10, 10)
        bar.setSpacing(10)
        self.chip = PlatformChip(Platform.OTHER, "Link")
        self.input = QLineEdit()
        self.input.setObjectName("urlInput")
        self.input.setPlaceholderText("Paste a link from YouTube, Instagram, TikTok or Pinterest…")
        self.input.setClearButtonEnabled(True)
        self.input.textChanged.connect(self._on_text)
        self.input.returnPressed.connect(self._submit)
        self.input.installEventFilter(self)

        paste = QPushButton("  Paste")
        paste.setObjectName("ghostButton")
        paste.setIcon(icon("paste", theme.MUTED))
        paste.setCursor(Qt.CursorShape.PointingHandCursor)
        paste.clicked.connect(self._paste)

        self.quality = QComboBox()
        for q in Quality:
            self.quality.addItem(q.value, q.name)  # the name: Qt would hand a str-based enum back as plain text
        self.quality.setCurrentIndex(list(Quality).index(settings.quality_enum))
        self.quality.setCursor(Qt.CursorShape.PointingHandCursor)

        self.go = QPushButton("  Download")
        self.go.setObjectName("primaryButton")
        self.go.setIcon(icon("download", "#FFFFFF"))
        self.go.setIconSize(QSize(18, 18))
        self.go.setCursor(Qt.CursorShape.PointingHandCursor)
        self.go.setEnabled(False)
        self.go.clicked.connect(self._submit)

        bar.addWidget(self.chip)
        bar.addWidget(self.input, 1)
        bar.addWidget(paste)
        bar.addWidget(self.quality)
        bar.addWidget(self.go)
        layout.addWidget(self.bar)

        supported = QHBoxLayout()
        supported.setSpacing(8)
        hint = QLabel("Works with")
        hint.setObjectName("subtle")
        supported.addWidget(hint)
        for p in (Platform.YOUTUBE, Platform.INSTAGRAM, Platform.TIKTOK, Platform.PINTEREST):
            supported.addWidget(PlatformChip(p))
        supported.addStretch()
        tip = QLabel("Tip: drop a link anywhere on the window, or press Ctrl+V")
        tip.setObjectName("subtle")
        supported.addWidget(tip)
        layout.addLayout(supported)

        # ---- queue header
        head = QHBoxLayout()
        q_title = QLabel("Queue")
        q_title.setObjectName("sectionTitle")
        self.counts = QLabel("")
        self.counts.setObjectName("muted")
        self.clear_btn = QPushButton("Clear finished")
        self.clear_btn.setObjectName("ghostButton")
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.clicked.connect(self.clear_finished)
        head.addWidget(q_title)
        head.addSpacing(8)
        head.addWidget(self.counts)
        head.addStretch()
        head.addWidget(self.clear_btn)
        layout.addLayout(head)

        # ---- queue list
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("scrollBody")
        self.list = QVBoxLayout(body)
        self.list.setContentsMargins(0, 0, 6, 0)
        self.list.setSpacing(10)
        self.empty = self._empty_state()
        self.list.addWidget(self.empty)
        self.list.addStretch()
        self.scroll.setWidget(body)
        layout.addWidget(self.scroll, 1)
        self.refresh_counts()

    # -- link box ----------------------------------------------------------
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if obj is self.input and event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.bar.setProperty("focused", event.type() == QEvent.Type.FocusIn)
            self.bar.style().unpolish(self.bar)
            self.bar.style().polish(self.bar)
        return super().eventFilter(obj, event)

    def set_url(self, url: str) -> None:
        self.input.setText(url.strip())
        self.input.setFocus()
        self.input.setCursorPosition(0)

    def _on_text(self, text: str) -> None:
        text = text.strip()
        platform = detect_platform(text)
        self.chip.set_platform(platform, "Link" if not text else None if platform is not Platform.OTHER else "Not supported")
        self.go.setEnabled(bool(text) and platform is not Platform.OTHER)

    def _paste(self) -> None:
        self.set_url(QGuiApplication.clipboard().text())

    def _submit(self) -> None:
        url = self.input.text().strip()
        if not url:
            return
        self.download_requested.emit(url, Quality[self.quality.currentData()])
        self.input.clear()

    # -- queue -------------------------------------------------------------
    def add_card(self, card: DownloadCard) -> None:
        self.empty.hide()
        self.list.insertWidget(0, card)
        self.scroll.verticalScrollBar().setValue(0)
        self.refresh_counts()

    def remove_card(self, card: DownloadCard) -> None:
        self.list.removeWidget(card)
        card.deleteLater()
        self.refresh_counts()

    def cards(self) -> list[DownloadCard]:
        return [self.list.itemAt(i).widget() for i in range(self.list.count())
                if isinstance(self.list.itemAt(i).widget(), DownloadCard)]

    def clear_finished(self) -> None:
        for card in self.cards():
            if not card.is_active:
                card.remove_requested.emit()  # the window also forgets the card's job

    def refresh_counts(self) -> None:
        cards = [c for c in self.cards() if not c.isHidden()]
        cards = [c for c in cards if c.parent() is not None]
        active = sum(c.is_active for c in cards)
        done = sum(c.state == "done" for c in cards)
        self.empty.setVisible(not cards)
        self.counts.setText(f"{active} active  ·  {done} done" if cards else "")
        self.clear_btn.setVisible(any(not c.is_active for c in cards))

    def _empty_state(self) -> QWidget:
        box = QFrame()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 50, 0, 50)
        v.setSpacing(10)
        art = QLabel()
        art.setPixmap(icon("inbox", theme.SUBTLE, 96).pixmap(56, 56))
        art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel("Your downloads will show up here")
        title.setObjectName("sectionTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub = QLabel("Copy a link in any app — OmniSave picks it up when you come back.")
        sub.setObjectName("muted")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for w in (art, title, sub):
            v.addWidget(w)
        return box


# =================================================================== History
class HistoryPage(QWidget):
    redownload_requested = Signal(str)
    MAX_ROWS = 200  # each row has buttons, so thousands would be slow; the search looks through all of them

    def __init__(self, history: History, parent: QWidget | None = None):
        super().__init__(parent)
        self.history = history
        self.entries = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 36, 40, 24)
        layout.setSpacing(18)
        layout.addLayout(page_header("History", "Everything you've saved. Double-click a row to open it."))

        tools = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by title or site…")
        self.search.addAction(icon("search", theme.MUTED), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self._fill)
        self.search.setMaximumWidth(360)
        clear = QPushButton("Clear history")
        clear.setObjectName("dangerButton")
        clear.setCursor(Qt.CursorShape.PointingHandCursor)
        clear.clicked.connect(self._clear)
        tools.addWidget(self.search)
        tools.addStretch()
        tools.addWidget(clear)
        layout.addLayout(tools)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Title", "Site", "Format", "Saved", ""])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.verticalHeader().setDefaultSectionSize(46)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (2, 3):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        for col, width in ((1, 120), (4, 120)):  # cell widgets don't report a size, so give them room
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, width)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.cellDoubleClicked.connect(lambda row, _c: self._open(row))
        layout.addWidget(self.table, 1)
        self.reload()

    def reload(self) -> None:
        self.entries = self.history.recent()
        self._fill()

    def _visible(self):
        needle = self.search.text().strip().lower()
        found = [e for e in self.entries if needle in e.title.lower() or needle in e.platform.value.lower()]
        return found[:self.MAX_ROWS]

    def _fill(self) -> None:
        rows = self._visible()
        self.table.setRowCount(len(rows))
        for r, entry in enumerate(rows):
            self.table.setItem(r, 0, QTableWidgetItem(entry.title))
            chip_box = QWidget()
            h = QHBoxLayout(chip_box)
            h.setContentsMargins(6, 0, 6, 0)
            h.addWidget(PlatformChip(entry.platform))
            self.table.setCellWidget(r, 1, chip_box)
            self.table.setItem(r, 2, QTableWidgetItem(entry.quality))
            self.table.setItem(r, 3, QTableWidgetItem(entry.finished_at.strftime("%d %b %Y, %H:%M")))
            self.table.setCellWidget(r, 4, self._row_actions(entry))

    def _row_actions(self, entry) -> QWidget:
        from .widgets import icon_button

        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(4, 0, 4, 0)
        h.setSpacing(0)
        folder = icon_button("folder", "Show in folder")
        folder.clicked.connect(lambda: entry.files and reveal_in_folder(entry.files[0]))
        copy = icon_button("copy", "Copy link")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(entry.url))
        again = icon_button("retry", "Download again")
        again.clicked.connect(lambda: self.redownload_requested.emit(entry.url))
        for b in (folder, copy, again):
            h.addWidget(b)
        return box

    def _open(self, row: int) -> None:
        rows = self._visible()
        if 0 <= row < len(rows) and rows[row].files and rows[row].files[0].exists():
            open_path(rows[row].files[0])

    def _clear(self) -> None:
        answer = QMessageBox.question(self, "Clear history",
                                      "Forget everything in this list? The files you downloaded stay where they are.")
        if answer == QMessageBox.StandardButton.Yes:
            self.history.clear()
            self.reload()


# =================================================================== Settings
class SettingsPage(QWidget):
    changed = Signal()
    instagram_sign_in_requested = Signal()
    instagram_sign_out_requested = Signal()

    def __init__(self, settings: Settings, parent: QWidget | None = None):
        super().__init__(parent)
        self.settings = settings
        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 36, 40, 24)
        outer.setSpacing(18)
        outer.addLayout(page_header("Settings", "Saved automatically."))

        # Save location
        self.folder_label = QLabel(settings.download_dir)
        self.folder_label.setObjectName("muted")
        self.folder_label.setTextFormat(Qt.TextFormat.PlainText)
        change = QPushButton("Change…")
        change.setCursor(Qt.CursorShape.PointingHandCursor)
        change.clicked.connect(self._pick_folder)
        open_btn = QPushButton("Open")
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.clicked.connect(lambda: open_path(Path(self.settings.download_dir)))
        outer.addWidget(self._card("Save files to", "Every download goes into this folder.",
                                   [self.folder_label], [open_btn, change]))

        # Defaults
        self.quality = QComboBox()
        for q in Quality:
            self.quality.addItem(q.value, q.name)
        self.quality.setCurrentIndex(list(Quality).index(settings.quality_enum))
        self.quality.currentIndexChanged.connect(self._save)
        self.parallel = QSpinBox()
        self.parallel.setRange(1, 6)
        self.parallel.setValue(settings.max_parallel)
        self.parallel.valueChanged.connect(self._save)
        outer.addWidget(self._card("Default format", "Pre-selected next to the link box.", [], [self.quality]))
        outer.addWidget(self._card("Downloads at the same time", "More is faster on a good connection.", [], [self.parallel]))

        # Instagram account (OmniSave's own sign-in)
        self.instagram_status = QLabel()
        self.instagram_button = QPushButton()
        self.instagram_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.instagram_button.clicked.connect(self._instagram_clicked)
        outer.addWidget(self._card(
            "Instagram account",
            "Sign in to save posts that Instagram shows only to signed-in users. "
            "Your password goes to Instagram only; OmniSave keeps the sign-in encrypted on this PC.",
            [self.instagram_status], [self.instagram_button]))
        self.set_instagram_signed_in(False)

        # Login cookies from a browser (for the other sites)
        self.browser = QComboBox()
        for label, value in BROWSERS:
            self.browser.addItem(label, value)
        values = [v for _l, v in BROWSERS]
        self.browser.setCurrentIndex(values.index(settings.cookies_browser) if settings.cookies_browser in values else 0)
        self.browser.currentIndexChanged.connect(self._save)
        outer.addWidget(self._card(
            "Use my browser login",
            "For login-only videos on YouTube, TikTok and Pinterest. Your login stays on this computer.",
            [], [self.browser]))

        self.clipboard = QCheckBox("Offer links I copy")
        self.clipboard.setChecked(settings.watch_clipboard)
        self.clipboard.toggled.connect(self._save)
        outer.addWidget(self._card("Clipboard", "When you come back to OmniSave with a link copied, it's ready to go.",
                                   [], [self.clipboard]))

        if not shutil.which("ffmpeg"):
            warn = QLabel("FFmpeg isn't installed, so HD video and MP3 can't be made. Install it with:  winget install ffmpeg")
            warn.setObjectName("warningBox")
            warn.setWordWrap(True)
            warn.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            outer.addWidget(warn)

        outer.addStretch()
        about = QLabel(f"OmniSave {__version__}  ·  powered by yt-dlp  ·  for content you have the right to save")
        about.setObjectName("subtle")
        outer.addWidget(about)

    def _card(self, title: str, text: str, extra_left: list[QWidget], right: list[QWidget]) -> QFrame:
        card = QFrame()
        card.setObjectName("settingsCard")
        row = QHBoxLayout(card)
        row.setContentsMargins(20, 16, 20, 16)
        left = QVBoxLayout()
        left.setSpacing(4)
        t = QLabel(title)
        t.setObjectName("sectionTitle")
        d = QLabel(text)
        d.setObjectName("muted")
        d.setWordWrap(True)
        left.addWidget(t)
        left.addWidget(d)
        for w in extra_left:
            left.addWidget(w)
        row.addLayout(left, 1)
        for w in right:
            row.addWidget(w)
        return card

    def set_instagram_signed_in(self, signed_in: bool) -> None:
        self._instagram_signed_in = signed_in
        self.instagram_status.setText("●  Signed in" if signed_in else "Not signed in")
        self.instagram_status.setStyleSheet(f"color: {theme.SUCCESS if signed_in else theme.SUBTLE}; font-weight: 600;")
        self.instagram_button.setText("Sign out" if signed_in else "Sign in…")
        self.instagram_button.setObjectName("dangerButton" if signed_in else "")
        self.instagram_button.style().unpolish(self.instagram_button)
        self.instagram_button.style().polish(self.instagram_button)

    def _instagram_clicked(self) -> None:
        if self._instagram_signed_in:
            self.instagram_sign_out_requested.emit()
        else:
            self.instagram_sign_in_requested.emit()

    def _pick_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose download folder", self.settings.download_dir)
        if folder:
            self.settings.download_dir = folder
            self.folder_label.setText(folder)
            self._save()

    def _save(self) -> None:
        self.settings.quality = self.quality.currentData()
        self.settings.max_parallel = self.parallel.value()
        self.settings.cookies_browser = self.browser.currentData()
        self.settings.watch_clipboard = self.clipboard.isChecked()
        self.changed.emit()
