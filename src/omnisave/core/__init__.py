"""OmniSave core: everything except the window. Usable from scripts too."""

from .downloader import Downloader, friendly_error
from .history import History, HistoryEntry
from .models import DownloadCancelled, DownloadError, DownloadResult, MediaInfo, Progress, Quality
from .platforms import Platform, detect_platform, is_media, looks_like_url
from .settings import Settings

__all__ = [
    "Downloader",
    "DownloadCancelled",
    "DownloadError",
    "DownloadResult",
    "History",
    "HistoryEntry",
    "MediaInfo",
    "Platform",
    "Progress",
    "Quality",
    "Settings",
    "detect_platform",
    "friendly_error",
    "is_media",
    "looks_like_url",
]
