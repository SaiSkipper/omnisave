"""The window's controls, driven the way a user does. Needs PySide6 (skipped where it isn't installed)."""

import os
from datetime import datetime

import pytest

pytest.importorskip("PySide6.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from omnisave.core import (  # noqa: E402
    DownloadError,
    History,
    HistoryEntry,
    MediaInfo,
    Platform,
    Quality,
    Settings,
)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("quality", list(Quality))
def test_download_button_sends_the_chosen_format(app, quality):
    from omnisave.ui.pages import DownloadsPage

    page = DownloadsPage(Settings())
    sent = []
    page.download_requested.connect(lambda url, q: sent.append((url, q)))
    page.set_url("https://www.instagram.com/reel/DggJ6HXJodo/")
    page.quality.setCurrentIndex(list(Quality).index(quality))
    assert page.go.isEnabled()
    page.go.click()
    assert sent == [("https://www.instagram.com/reel/DggJ6HXJodo/", quality)]
    assert isinstance(sent[0][1], Quality)  # Qt turns str-based enums into plain text if stored as data


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    from omnisave.ui.main_window import MainWindow

    window = MainWindow(tmp_path)
    monkeypatch.setattr(window.pool, "start", lambda job: None)  # downloads stay waiting: no internet here
    yield window
    window.close()


def test_text_from_a_site_is_never_shown_as_html(app):
    from PySide6.QtCore import Qt

    from omnisave.ui.widgets import DownloadCard

    title = "<img src='//example.com/share/x.png'> 5 < 6 & 7"
    card = DownloadCard("https://youtu.be/x", Platform.YOUTUBE, Quality.BEST)
    card.on_probed(MediaInfo("https://youtu.be/x", Platform.YOUTUBE, title, uploader="<b>me</b>"))
    card.on_failed(DownloadError("<b>oops</b>"))
    assert card.title.text() == title
    for label in (card.title, card.quality_label, card.status, card.error):
        assert label.textFormat() is Qt.TextFormat.PlainText
    assert "<img" not in card.title.toolTip() and "&lt;img" in card.title.toolTip()


def test_the_same_link_is_not_downloaded_twice_at_once(window):
    window.start_download("youtu.be/x", Quality.BEST)
    window.start_download("https://youtu.be/x", Quality.BEST)
    assert len(window.downloads.cards()) == 1
    window.start_download("https://youtu.be/x", Quality.AUDIO_MP3)  # another format is another file
    assert len(window.downloads.cards()) == 2


def test_clear_finished_forgets_the_finished_ones_only(window):
    window.start_download("https://youtu.be/x", Quality.BEST)
    window.start_download("https://youtu.be/y", Quality.BEST)
    waiting, done = window.downloads.cards()
    done.on_failed(DownloadError("no"))
    window.downloads.clear_finished()
    assert window.downloads.cards() == [waiting] and list(window.jobs) == [waiting]


def test_typing_an_odd_link_is_fine(window):
    window.downloads.input.setText("https://[abc")
    assert not window.downloads.go.isEnabled()


def test_the_app_opens_with_damaged_files(app, tmp_path):
    from omnisave.ui.main_window import MainWindow

    (tmp_path / "history.db").write_bytes(b"\x00garbage" * 200)
    (tmp_path / "settings.json").write_bytes(b"\xff\xfe{")
    (tmp_path / "instagram.session").write_bytes(b"garbage")
    window = MainWindow(tmp_path)
    assert window.history.recent() == [] and window.instagram_session is None
    window.close()


def test_history_search_looks_through_everything(app, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from omnisave.ui.pages import HistoryPage

    history = History(":memory:")
    for i in range(250):
        history.add(HistoryEntry(f"u{i}", f"Clip {i}", Platform.TIKTOK, "Best video", [], datetime(2026, 1, 1)))
    page = HistoryPage(history)
    assert page.table.rowCount() == 200 and page.table.item(0, 0).text() == "Clip 249"
    page.search.setText("clip 3")
    assert page.table.item(page.table.rowCount() - 1, 0).text() == "Clip 3"

    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
    page._clear()
    assert len(history.recent()) == 250
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    page._clear()
    assert history.recent() == []


def test_settings_that_cannot_be_saved_are_told(window):
    window.settings_path = window.data_dir / "file" / "settings.json"
    (window.data_dir / "file").write_text("not a folder")
    window._settings_changed()
    assert "couldn't be saved" in window.toast.text()


def test_an_unexpected_error_is_shown_once(monkeypatch):
    import sys

    from PySide6.QtWidgets import QApplication, QMessageBox

    from omnisave.ui.main_window import _show_errors

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)  # put back afterwards
    _show_errors(app)
    shown = []

    def critical(parent, title, text):
        shown.append(text)
        sys.excepthook(ValueError, ValueError("odd file"), None)  # it repeats while the message is open

    monkeypatch.setattr(QMessageBox, "critical", critical)
    sys.excepthook(ValueError, ValueError("odd file"), None)
    assert len(shown) == 1 and "ValueError: odd file" in shown[0]
