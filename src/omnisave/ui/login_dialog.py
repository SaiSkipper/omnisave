"""Sign in to Instagram inside OmniSave.

Instagram's own sign-in page opens in a private browser window (nothing is written to
disk). OmniSave never sees the password: it waits for the session cookie Instagram
sets after a successful sign-in, keeps the instagram.com cookies, and closes.
"""

from __future__ import annotations

import re

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtNetwork import QNetworkCookie
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineScript, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout, QWidget

from ..core.session import Cookie, cookies_to_netscape, has_instagram_login
from .widgets import dark_title_bar

LOGIN_URL = "https://www.instagram.com/accounts/login/"
# Runs in the page before Instagram's own scripts.
_PAGE_FIXES = """
// On a PC with a touch screen Instagram shows "Get the tablet app" instead of the sign-in
// form (it checks maxTouchPoints). This window is used with a mouse, so say so.
Object.defineProperty(Navigator.prototype, 'maxTouchPoints', {get: () => 0});

// The page asks for a passkey "conditionally": in Chrome that is a quiet autofill
// suggestion, but this engine turns it into a Windows Security pop-up the moment the page
// opens. Leave such requests waiting, as a browser does until the user picks a passkey.
// Asking for a passkey on purpose (a passkey button) still works.
if (window.PublicKeyCredential) {
  PublicKeyCredential.isConditionalMediationAvailable = () => Promise.resolve(false);
}
if (window.CredentialsContainer) {
  const realGet = CredentialsContainer.prototype.get;
  CredentialsContainer.prototype.get = function (options) {
    return options && options.mediation === 'conditional' ? new Promise(() => {}) : realGet.call(this, options);
  };
}
"""
# Pages the sign-in may pass through ("Log in with Facebook", two-factor, account checks
# on Meta's accounts.meta.com).
ALLOWED_HOSTS = ("instagram.com", "facebook.com", "meta.com")
# Instagram sets more cookies right after "sessionid"; wait for them before closing.
SETTLE_MS = 1500


def allowed(url: QUrl) -> bool:
    """Whether the sign-in window may open ``url`` as a page."""
    if url.scheme() in ("about", "data", "blob"):  # blank and in-page documents
        return True
    host = url.host().lower()
    return url.scheme() == "https" and any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)


class _SignInPage(QWebEnginePage):
    """Stays on Instagram/Facebook pages; any other link is simply not followed."""

    def acceptNavigationRequest(self, url: QUrl, kind, is_main_frame: bool) -> bool:  # noqa: N802 (Qt name)
        return allowed(url) if is_main_frame else True


def _to_cookie(c: QNetworkCookie) -> Cookie:
    expires = 0 if c.isSessionCookie() else max(0, c.expirationDate().toSecsSinceEpoch())
    domain = c.domain() or ".instagram.com"
    return Cookie(
        domain=domain,
        name=bytes(c.name().data()).decode("utf-8", "replace"),
        value=bytes(c.value().data()).decode("utf-8", "replace"),
        path=c.path() or "/",
        secure=c.isSecure(),
        expires=expires,
    )


class InstagramLoginDialog(QDialog):
    """``exec()`` it; afterwards ``session`` holds the cookies.txt text, or None if cancelled."""

    def __init__(self, parent: QWidget | None = None, start_url: str = LOGIN_URL) -> None:
        super().__init__(parent)
        self.setWindowTitle("Sign in to Instagram")
        self.resize(540, 760)  # narrower than ~500 px and Instagram's form needs a sideways scroll
        self.session: str | None = None
        self._cookies: dict[tuple[str, str, str], Cookie] = {}

        note = QLabel(
            "Sign in with your Instagram account. OmniSave never sees your password — "
            "it keeps only the sign-in session, encrypted on this PC."
        )
        note.setObjectName("muted")
        note.setWordWrap(True)

        # Created in this order on purpose: the view (and the page it owns) must be
        # deleted before the profile, or Qt warns and can crash on exit.
        self._view = QWebEngineView(self)
        self._profile = QWebEngineProfile(self)  # no storage name = private, nothing on disk
        # Look like the Chrome this engine is (Instagram serves less to unknown browsers).
        self._profile.setHttpUserAgent(re.sub(r"\s*QtWebEngine/\S+", "", self._profile.httpUserAgent()))
        fixes = QWebEngineScript()
        fixes.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        fixes.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        fixes.setRunsOnSubFrames(True)
        fixes.setSourceCode(_PAGE_FIXES)
        self._profile.scripts().insert(fixes)
        self._page = _SignInPage(self._profile, self._view)
        # Instagram's page is a few pixels wider than any window once a scrollbar shows;
        # hide them (the mouse wheel still scrolls).
        self._page.settings().setAttribute(QWebEngineSettings.WebAttribute.ShowScrollBars, False)
        self._view.setPage(self._page)

        store = self._profile.cookieStore()
        store.cookieAdded.connect(self._on_cookie_added)
        store.cookieRemoved.connect(self._on_cookie_removed)

        self._settle = QTimer(self, singleShot=True, interval=SETTLE_MS, timeout=self._finish)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(note)
        layout.addWidget(self._view, 1)

        self._view.load(QUrl(start_url))

    def _on_cookie_added(self, cookie: QNetworkCookie) -> None:
        c = _to_cookie(cookie)
        if not c.is_instagram:
            return
        self._cookies[(c.domain, c.name, c.path)] = c
        if c.name == "sessionid" and c.value:
            self._settle.start()  # signed in; collect the cookies that follow, then close

    def _on_cookie_removed(self, cookie: QNetworkCookie) -> None:
        c = _to_cookie(cookie)
        self._cookies.pop((c.domain, c.name, c.path), None)
        if c.name == "sessionid":
            self._settle.stop()

    def _finish(self) -> None:
        text = cookies_to_netscape(list(self._cookies.values()))
        if has_instagram_login(text):
            self.session = text
            self.accept()

    def showEvent(self, event) -> None:  # noqa: N802 (Qt name)
        super().showEvent(event)
        dark_title_bar(self)

    def done(self, result: int) -> None:
        self._settle.stop()
        self._view.stop()
        super().done(result)
