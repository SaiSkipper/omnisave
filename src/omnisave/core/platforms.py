"""Work out which site a link belongs to.

This is a pure function (no network, no side effects), so it is easy to test
and cheap to call on every keystroke in the URL box.
"""

from __future__ import annotations

import re
from enum import Enum
from pathlib import PurePath
from urllib.parse import urlparse


class Platform(str, Enum):
    YOUTUBE = "YouTube"
    INSTAGRAM = "Instagram"
    TIKTOK = "TikTok"
    PINTEREST = "Pinterest"
    OTHER = "Other"


# Each platform is matched on the link's host name. A host matches when it is
# the domain itself or any sub-domain of it (www., m., music., vm. ...).
_HOST_PATTERNS: dict[Platform, re.Pattern[str]] = {
    Platform.YOUTUBE: re.compile(r"(^|\.)(youtube\.com|youtu\.be|youtube-nocookie\.com)$"),
    Platform.INSTAGRAM: re.compile(r"(^|\.)(instagram\.com|instagr\.am)$"),
    Platform.TIKTOK: re.compile(r"(^|\.)tiktok\.com$"),
    # Pinterest has country domains (pinterest.co.uk, pinterest.fr ...) and the pin.it short links.
    Platform.PINTEREST: re.compile(r"(^|\.)(pinterest\.[a-z.]{2,6}|pin\.it)$"),
}


def detect_platform(url: str) -> Platform:
    """Return the platform a link points at, or ``Platform.OTHER``.

    Links without a scheme (``youtu.be/abc``) are accepted too.
    """
    text = url.strip()
    if not text:
        return Platform.OTHER
    if "://" not in text:
        text = "https://" + text
    host = (urlparse(text).hostname or "").lower()
    for platform, pattern in _HOST_PATTERNS.items():
        if pattern.search(host):
            return platform
    return Platform.OTHER


# Security: the app's "Open file" button only launches these. Anything else
# (.exe, .bat, .lnk, .html …) is shown in its folder instead of being run.
MEDIA_EXTENSIONS = frozenset({
    ".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi",
    ".mp3", ".m4a", ".aac", ".opus", ".ogg", ".wav", ".flac",
    ".jpg", ".jpeg", ".png", ".webp", ".gif",
})


def is_media(path: str | PurePath) -> bool:
    return PurePath(path).suffix.lower() in MEDIA_EXTENSIONS


def looks_like_url(text: str) -> bool:
    """True when ``text`` is a single http(s) link (used for clipboard detection)."""
    text = text.strip()
    if not text or any(ch.isspace() for ch in text):
        return False
    parsed = urlparse(text if "://" in text else "https://" + text)
    return parsed.scheme in {"http", "https"} and "." in (parsed.hostname or "")
