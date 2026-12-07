"""The seam between OmniSave and the library that actually talks to the sites.

``Downloader`` only ever calls ``Engine.extract_info``. In the app that is
``YtDlpEngine``; in the tests it is a fake that returns canned data, so the
whole download logic can be tested without the internet.
"""

from __future__ import annotations

from typing import Any, Protocol

from .models import DownloadError


class EngineError(Exception):
    """The engine could not fetch the link. Carries the engine's raw message."""


class Engine(Protocol):
    def extract_info(self, url: str, options: dict[str, Any], download: bool) -> dict[str, Any]:
        """Return the info dict for ``url``; download it too when ``download`` is True.

        Raises ``EngineError`` when the site refuses or the link is broken.
        A ``DownloadError`` raised by a hook in ``options`` (such as a cancel) must pass through.
        """
        ...


class YtDlpEngine:
    """Adapter for yt-dlp, which supports YouTube, Instagram, TikTok, Pinterest and ~1800 more sites."""

    def extract_info(self, url: str, options: dict[str, Any], download: bool) -> dict[str, Any]:
        import yt_dlp  # imported here so the UI starts fast and tests never need it

        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=download)
                return ydl.sanitize_info(info) or {}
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
