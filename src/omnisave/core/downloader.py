"""The heart of OmniSave: look at a link, then download it.

The UI only needs two calls:

    info = downloader.probe(url)                     # fast, nothing saved
    result = downloader.download(url, folder, Quality.BEST, on_progress, cancel)

Everything else (yt-dlp options, format choice, playlists, progress maths,
turning cryptic errors into helpful ones) stays in here.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .engine import Engine, EngineError, YtDlpEngine
from .models import DownloadCancelled, DownloadError, DownloadResult, MediaInfo, Progress, Quality
from .platforms import Platform, detect_platform

ProgressCallback = Callable[[Progress], None]

_FORMATS: dict[Quality, str] = {
    Quality.BEST: "bv*+ba/b",
    Quality.P1080: "bv*[height<=1080]+ba/b[height<=1080]/b",
    Quality.P720: "bv*[height<=720]+ba/b[height<=720]/b",
    Quality.AUDIO_MP3: "ba/b",
}

# File names: "<title> [<id>].<ext>", collections get their own sub-folder.
_SINGLE_TEMPLATE = "%(title).120B [%(id)s].%(ext)s"
_COLLECTION_TEMPLATE = "%(playlist_title,playlist_id|Collection).80B/%(playlist_index|0)03d - %(title).100B [%(id)s].%(ext)s"


class Downloader:
    def __init__(
        self,
        engine: Engine | None = None,
        *,
        cookies_from_browser: str | None = None,
        ffmpeg_location: str | None = None,
    ) -> None:
        """
        ``cookies_from_browser``: e.g. "firefox" or "edge". Lets private or
        login-only posts (common on Instagram) download using the user's own login.
        """
        self._engine = engine or YtDlpEngine()
        self._cookies_from_browser = cookies_from_browser
        self._ffmpeg_location = ffmpeg_location

    # ------------------------------------------------------------------ probe
    def probe(self, url: str) -> MediaInfo:
        """Read title, thumbnail and size of a link without downloading. Raises ``DownloadError``."""
        url = _clean_url(url)
        options = self._base_options() | {"extract_flat": "in_playlist", "skip_download": True}
        info = self._run(url, options, download=False)
        entries = info.get("entries")
        thumbnail = info.get("thumbnail") or _first_thumbnail(info)
        if not thumbnail and entries:
            thumbnail = next((e.get("thumbnail") or _first_thumbnail(e) for e in entries if e), None)
        return MediaInfo(
            url=url,
            platform=detect_platform(url),
            title=info.get("title") or info.get("id") or "Untitled",
            uploader=info.get("uploader") or info.get("channel") or info.get("uploader_id"),
            duration=info.get("duration"),
            thumbnail=thumbnail,
            entry_count=len(entries) if entries is not None else 1,
        )

    # --------------------------------------------------------------- download
    def download(
        self,
        url: str,
        folder: Path,
        quality: Quality = Quality.BEST,
        on_progress: ProgressCallback | None = None,
        cancel: threading.Event | None = None,
    ) -> DownloadResult:
        """Save ``url`` into ``folder``. Blocks until done, so call it from a worker thread.

        Raises ``DownloadCancelled`` if ``cancel`` gets set, ``DownloadError`` on failure.
        """
        url = _clean_url(url)
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        files: list[Path] = []

        def progress_hook(d: dict[str, Any]) -> None:
            if cancel is not None and cancel.is_set():
                raise DownloadCancelled("Download cancelled")
            if on_progress is not None:
                on_progress(_to_progress(d))

        def post_hook(filepath: str) -> None:
            files.append(Path(filepath))

        options = self._base_options() | {
            "format": _FORMATS[quality],
            "paths": {"home": str(folder)},
            "outtmpl": {"default": _SINGLE_TEMPLATE, "pl_video": _COLLECTION_TEMPLATE},
            "progress_hooks": [progress_hook],
            "post_hooks": [post_hook],
            "windowsfilenames": True,
            "overwrites": False,
            "ignoreerrors": "only_download",  # one broken item must not stop a whole playlist
        }
        if quality is Quality.AUDIO_MP3:
            options["postprocessors"] = [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"},
                {"key": "FFmpegMetadata"},
            ]
        else:
            options["merge_output_format"] = "mp4"

        # With ignoreerrors yt-dlp logs item errors instead of raising; keep them to explain failures.
        errors: list[str] = []
        options["logger"] = _ErrorCollector(errors)

        cancelled = lambda: cancel is not None and cancel.is_set()  # noqa: E731
        try:
            self._run(url, options, download=True)
        except DownloadError:
            if cancelled():
                raise DownloadCancelled("Download cancelled") from None
            raise
        if cancelled():
            raise DownloadCancelled("Download cancelled")
        if not files:
            if errors:
                raise DownloadError(friendly_error(errors[-1], detect_platform(url)))
            raise DownloadError("Nothing was downloaded. The post may be private, deleted or image-only.")
        return DownloadResult(files=files)

    # ---------------------------------------------------------------- helpers
    def _base_options(self) -> dict[str, Any]:
        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "logger": _ErrorCollector([]),  # keep the console clean; errors come back as exceptions
        }
        if self._cookies_from_browser:
            options["cookiesfrombrowser"] = (self._cookies_from_browser,)
        if self._ffmpeg_location:
            options["ffmpeg_location"] = self._ffmpeg_location
        return options

    def _run(self, url: str, options: dict[str, Any], download: bool) -> dict[str, Any]:
        try:
            return self._engine.extract_info(url, options, download)
        except EngineError as exc:
            raise DownloadError(friendly_error(str(exc), detect_platform(url))) from exc


class _ErrorCollector:
    """yt-dlp logger that stays silent and remembers error messages."""

    def __init__(self, errors: list[str]) -> None:
        self._errors = errors

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        pass

    def error(self, msg: str) -> None:
        self._errors.append(msg)


# --------------------------------------------------------------------- pure functions
def _clean_url(url: str) -> str:
    """Accept only http(s) links to the four supported platforms.

    Security: yt-dlp also has a "generic" extractor that downloads files from any
    website. Refusing other sites means OmniSave can't be used to fetch an .exe from
    an unknown page, and file://, ftp:// and similar schemes never reach yt-dlp.
    """
    url = url.strip()
    if not url:
        raise DownloadError("Paste a link first.")
    if "://" not in url:
        url = "https://" + url
    if urlparse(url).scheme.lower() not in ("http", "https"):
        raise DownloadError("Only web links (https://…) are supported.")
    if detect_platform(url) is Platform.OTHER:
        raise DownloadError("OmniSave supports YouTube, Instagram, TikTok and Pinterest links only.")
    return url


def _first_thumbnail(info: dict[str, Any]) -> str | None:
    thumbs = info.get("thumbnails") or []
    return thumbs[-1].get("url") if thumbs else None


def _to_progress(d: dict[str, Any]) -> Progress:
    info = d.get("info_dict") or {}
    index = info.get("playlist_index") or 1
    count = info.get("n_entries") or info.get("playlist_count") or 1
    if d.get("status") != "downloading":
        return Progress(stage="processing", fraction=1.0, item_index=index, item_count=count)
    done = d.get("downloaded_bytes") or 0
    total = d.get("total_bytes") or d.get("total_bytes_estimate")
    fraction = min(done / total, 1.0) if total else None
    return Progress(
        stage="downloading",
        fraction=fraction,
        downloaded_bytes=done,
        total_bytes=int(total) if total else None,
        speed=d.get("speed"),
        eta=d.get("eta"),
        item_index=index,
        item_count=count,
    )


_ANSI = re.compile(r"\x1b\[[0-9;]*m")

_HINTS: list[tuple[tuple[str, ...], str]] = [
    (("unsupported url",), "This link isn't supported. Copy the link of a single post, video or playlist."),
    (
        ("login required", "log in", "login_required", "cookies", "private", "rate-limit"),
        "This post needs you to be logged in. Open Settings and pick the browser you use {site} in.",
    ),
    (("video unavailable", "has been removed", "not available", "404"), "This content is unavailable — it may be deleted or blocked in your region."),
    (("sign in to confirm your age", "age-restricted"), "This video is age-restricted. Pick your browser in Settings so OmniSave can use your login."),
    (("ffmpeg",), "FFmpeg is missing. Install it (winget install ffmpeg) and restart OmniSave."),
    (("getaddrinfo", "timed out", "connection", "network"), "Couldn't reach {site}. Check your internet connection and try again."),
]


def friendly_error(raw: str, platform: Platform = Platform.OTHER) -> str:
    """Turn a yt-dlp error into one short sentence the user can act on."""
    message = _ANSI.sub("", raw).removeprefix("ERROR:").strip()
    site = platform.value if platform is not Platform.OTHER else "the site"
    lowered = message.lower()
    for needles, hint in _HINTS:
        if any(n in lowered for n in needles):
            return hint.format(site=site)
    # Unknown error: keep the useful part of yt-dlp's message, drop the "[extractor] id:" prefix.
    message = re.sub(r"^\[[^\]]+\]\s*[^:]*:\s*", "", message)
    return message[:200] or "Something went wrong."
