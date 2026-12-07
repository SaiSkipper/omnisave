"""The window's controls, driven the way a user does. Needs PySide6 (skipped where it isn't installed)."""

import os

import pytest

pytest.importorskip("PySide6.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from omnisave.core import Quality, Settings  # noqa: E402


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
