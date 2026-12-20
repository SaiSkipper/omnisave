"""The in-app Instagram sign-in window. Needs Qt WebEngine (skipped where it isn't installed)."""

import os
import time

import pytest

pytest.importorskip("PySide6.QtWebEngineWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, Qt, QUrl  # noqa: E402
from PySide6.QtNetwork import QNetworkCookie  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402


@pytest.fixture(scope="module")
def app():
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _delete_windows_after_each_test():
    # deleteLater() only marks a window; the deleting happens in the event loop, which these tests
    # don't run. Web views left alive until Python exits make it crash (exit code 139) or hang.
    yield
    if QApplication.instance() is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QCoreApplication.processEvents()


def _cookie(domain, name, value):
    cookie = QNetworkCookie(name.encode(), value.encode())
    cookie.setDomain(domain)
    cookie.setPath("/")
    cookie.setSecure(True)
    return cookie


def _wait(app, condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.02)


def test_signing_in_keeps_only_the_instagram_session(app):
    from omnisave.ui.login_dialog import InstagramLoginDialog

    dialog = InstagramLoginDialog(start_url="about:blank")  # no live page changing cookies
    store = dialog._profile.cookieStore()  # stands in for Instagram setting cookies after sign-in
    store.setCookie(_cookie(".evil.example", "sessionid", "stolen"))
    store.setCookie(_cookie(".instagram.com", "csrftoken", "tok"))
    store.setCookie(_cookie(".instagram.com", "sessionid", "123%3Aabc"))
    _wait(app, lambda: dialog.session is not None)
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert "sessionid\t123%3Aabc" in dialog.session and "csrftoken\ttok" in dialog.session
    assert "evil" not in dialog.session and "stolen" not in dialog.session
    dialog.deleteLater()


def test_a_session_instagram_takes_back_is_not_kept(app):
    from omnisave.ui.login_dialog import SETTLE_MS, InstagramLoginDialog

    dialog = InstagramLoginDialog(start_url="about:blank")
    store = dialog._profile.cookieStore()
    rejected = _cookie(".instagram.com", "sessionid", "bad")
    store.setCookie(rejected)
    _wait(app, lambda: any(name == "sessionid" for _d, name, _p in dialog._cookies), seconds=3)
    store.deleteCookie(rejected)  # what Instagram does with a session it doesn't accept
    _wait(app, lambda: dialog.session is not None, seconds=SETTLE_MS / 1000 + 1)
    assert dialog.session is None and dialog.result() != QDialog.DialogCode.Accepted
    dialog.reject()
    dialog.deleteLater()


def test_closing_without_signing_in_gives_no_session(app):
    from omnisave.ui.login_dialog import InstagramLoginDialog

    dialog = InstagramLoginDialog(start_url="about:blank")  # no live page changing cookies
    dialog._profile.cookieStore().setCookie(_cookie(".instagram.com", "csrftoken", "tok"))  # visited, not signed in
    _wait(app, lambda: False, seconds=0.5)
    dialog.reject()
    assert dialog.session is None
    dialog.deleteLater()


@pytest.mark.parametrize("url, ok", [
    ("https://www.instagram.com/accounts/login/", True),
    ("https://www.facebook.com/login.php", True),
    ("https://instagram.com/challenge/", True),
    ("https://accounts.meta.com/login/", True),
    ("https://meta.com.evil.example/", False),
    ("about:blank", True),
    ("http://www.instagram.com/accounts/login/", False),  # never without https
    ("https://instagram.com.evil.example/", False),
    ("https://evil.example/?next=instagram.com", False),
    ("file:///C:/Windows/win.ini", False),
    ("javascript:alert(1)", False),
])
def test_the_window_only_opens_instagram_and_facebook_pages(url, ok):
    from omnisave.ui.login_dialog import allowed

    assert allowed(QUrl(url)) is ok
