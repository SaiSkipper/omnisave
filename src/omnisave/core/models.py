"""Plain data types shared by the core and the UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from .platforms import Platform


class Quality(str, Enum):
    """What the user wants to save. The value is what the UI shows."""

    BEST = "Best video"
    P1080 = "Video 1080p"
    P720 = "Video 720p"
    AUDIO_MP3 = "Audio only (MP3)"


@dataclass(frozen=True)
class MediaInfo:
    """What a link contains, found without downloading it."""

    url: str
    platform: Platform
    title: str
    uploader: str | None = None
    duration: float | None = None  # seconds
    thumbnail: str | None = None
    entry_count: int = 1  # more than 1 for playlists, carousels and profiles

    @property
    def is_collection(self) -> bool:
        return self.entry_count > 1


@dataclass(frozen=True)
class Progress:
    """One progress update from a running download."""

    stage: str  # "downloading" or "processing"
    fraction: float | None = None  # 0..1 for the current file, None when unknown
    downloaded_bytes: int = 0
    total_bytes: int | None = None
    speed: float | None = None  # bytes per second
    eta: int | None = None  # seconds
    item_index: int = 1  # which item of a playlist is downloading (1-based)
    item_count: int = 1


@dataclass(frozen=True)
class DownloadResult:
    files: list[Path] = field(default_factory=list)
    # Instagram rejected the saved sign-in; the download went ahead signed-out.
    session_expired: bool = False


class DownloadError(Exception):
    """A download failed. ``str(error)`` is a message fit to show the user.

    ``needs_login``: signing in to Instagram inside OmniSave would likely fix it.
    ``session_expired``: Instagram rejected the saved sign-in; it should be forgotten.
    """

    def __init__(self, message: str, *, needs_login: bool = False, session_expired: bool = False) -> None:
        super().__init__(message)
        self.needs_login = needs_login
        self.session_expired = session_expired


class DownloadCancelled(DownloadError):
    """The user cancelled the download."""
