"""The seam between OmniSave and the library that actually talks to the sites.

``Downloader`` only calls the three methods of ``Engine``. In the
app that is ``YtDlpEngine``; in the tests it is a fake that returns canned data,
so the whole download logic can be tested without the internet.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

from .models import DownloadError

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic"}
MAX_IMAGE_BYTES = 50 * 1024 * 1024


# What yt-dlp's --load-info-json strips from saved info before downloading it again: the
# results of the last run (chosen formats, file names) and its private "__" keys. Unlike
# --load-info-json, playlist entries are kept, so a carousel downloads without a refetch.
_RUN_KEYS = {
    "requested_downloads", "requested_formats", "requested_subtitles", "requested_entries",
    "filepath", "_filename", "filename", "infojson_filename", "original_url", "playlist_autonumber",
}


def _reusable(info: Any) -> Any:
    if isinstance(info, dict):
        return {k: _reusable(v) for k, v in info.items() if not k.startswith("__") and k not in _RUN_KEYS}
    if isinstance(info, list):
        return [_reusable(v) for v in info]
    return info


class EngineError(Exception):
    """The engine could not fetch the link. Carries the engine's raw message."""


class Engine(Protocol):
    def extract_info(self, url: str, options: dict[str, Any], download: bool) -> dict[str, Any]:
        """Return the info dict for ``url``; download it too when ``download`` is True.

        Raises ``EngineError`` when the site refuses or the link is broken.
        A ``DownloadError`` raised by a hook in ``options`` (such as a cancel) must pass through.
        """
        ...

    def download_info(self, info: dict[str, Any], options: dict[str, Any]) -> dict[str, Any]:
        """Download what ``info`` (from ``extract_info(..., download=False)``) describes,
        without asking the site again. Same errors as ``extract_info``."""
        ...

    def save_file(self, url: str, info: dict[str, Any], options: dict[str, Any]) -> Path:
        """Download ``url`` (a photo of item ``info``) to where ``options``' output template puts it.

        Returns the path. Raises ``EngineError`` on failure.
        """
        ...


class YtDlpEngine:
    """Adapter for yt-dlp, which supports YouTube, Instagram, TikTok, Pinterest and ~1800 more sites."""

    def extract_info(self, url: str, options: dict[str, Any], download: bool) -> dict[str, Any]:
        return self._with_ydl(options, lambda ydl: ydl.extract_info(url, download=download))

    def download_info(self, info: dict[str, Any], options: dict[str, Any]) -> dict[str, Any]:
        # The same call yt-dlp's --load-info-json uses: no second request to the site.
        return self._with_ydl(options, lambda ydl: ydl.process_ie_result(_reusable(info), download=True))

    @staticmethod
    def _with_ydl(options: dict[str, Any], action) -> dict[str, Any]:
        import yt_dlp  # imported here so the UI starts fast and tests never need it

        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                return ydl.sanitize_info(action(ydl)) or {}
        except (yt_dlp.utils.DownloadError, yt_dlp.utils.ExtractorError) as exc:
            # yt-dlp wraps exceptions raised in our own hooks (e.g. cancel); hand those back untouched.
            original = (getattr(exc, "exc_info", None) or (None, None))[1]
            if isinstance(original, DownloadError):
                raise original from exc
            raise EngineError(str(exc)) from exc
        except DownloadError:
            raise
        except Exception as exc:  # network errors and extractor bugs that yt-dlp didn't wrap
            raise EngineError(str(exc)) from exc

    def save_file(self, url: str, info: dict[str, Any], options: dict[str, Any]) -> Path:
        import yt_dlp
        from yt_dlp.networking import Request

        if urlparse(url).scheme != "https":
            raise EngineError("Refusing to fetch a non-https photo link")
        ext = Path(urlparse(url).path).suffix.lower()
        ext = ext if ext in IMAGE_EXTENSIONS else ".jpg"
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                # Same folder and naming rules as the videos (the template from ``options``).
                target = Path(ydl.prepare_filename({**info, "ext": ext.lstrip(".")}))
                if target.exists():
                    return target
                target.parent.mkdir(parents=True, exist_ok=True)
                part = target.with_name(target.name + ".part")
                received = 0
                try:
                    request = Request(url, headers=info.get("http_headers") or {})
                    with ydl.urlopen(request) as response, part.open("wb") as out:
                        while chunk := response.read(256 * 1024):
                            received += len(chunk)
                            if received > MAX_IMAGE_BYTES:
                                raise EngineError("The photo is unexpectedly large")
                            out.write(chunk)
                    os.replace(part, target)
                except BaseException:
                    part.unlink(missing_ok=True)  # never leave half a photo behind
                    raise
                return target
        except EngineError:
            raise
        except Exception as exc:
            raise EngineError(str(exc)) from exc
