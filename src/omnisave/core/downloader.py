"""The heart of OmniSave: look at a link, then download it.

The UI only needs two calls:

    info = downloader.probe(url)                     # fast, nothing saved
    result = downloader.download(url, folder, Quality.BEST, on_progress, cancel)

Everything else (yt-dlp options, format choice, playlists, photos, the
Instagram sign-in, progress maths, turning cryptic errors into helpful ones)
stays in here.
"""

from __future__ import annotations

import io
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .engine import Engine, EngineError, YtDlpEngine
from .models import DownloadCancelled, DownloadError, DownloadResult, MediaInfo, Progress, Quality
from .platforms import Platform, detect_platform
from .session import has_instagram_login

ProgressCallback = Callable[[Progress], None]

# "1080p" is the shorter side of the picture, so an upright 1080 x 1920 reel counts as 1080p. yt-dlp's
# "res" sorting measures it that way: the best one up to the limit, else the smallest one above it.
# (A filter such as height<=1080 would save that reel as 608 x 1080.)
_FORMATS: dict[Quality, dict[str, Any]] = {
    Quality.BEST: {"format": "bv*+ba/b"},
    Quality.P1080: {"format": "bv*+ba/b", "format_sort": ["lang", "res:1080"]},
    Quality.P720: {"format": "bv*+ba/b", "format_sort": ["lang", "res:720"]},
    Quality.AUDIO_MP3: {"format": "ba/b"},
}

# "<title> [<id>].<ext>"; items of a playlist or carousel go into a sub-folder named after it.
# The folder name is made here (``_folder_for``), never taken from the site as it is: yt-dlp
# keeps names like ".." and "CON", which would save outside the folder or fail on Windows.
# "." (no collection) means "this folder".
_FOLDER = "omnisave_folder"
_TEMPLATE = f"%({_FOLDER}|.)s/%(title).120B [%(id)s].%(ext)s"
_RESERVED_NAME = re.compile(r"^(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(?:\.|$)", re.IGNORECASE)

# Sites whose posts can be photos. Only for these does a missing video mean "save the photo".
_PHOTO_SITES = (Platform.INSTAGRAM, Platform.PINTEREST)

# A single Instagram post, reel, video, story or share link — not a profile or feed page.
_INSTAGRAM_POST = re.compile(r"^/(?:[^/]+/)?(?:p|reels?|tv)/(?!audio/)[^/]+|^/(?:stories|share)/[^/]+", re.IGNORECASE)


class Downloader:
    def __init__(
        self,
        engine: Engine | None = None,
        *,
        cookies_from_browser: str | None = None,
        instagram_cookies: str | None = None,
        ffmpeg_location: str | None = None,
    ) -> None:
        """
        ``instagram_cookies``: the session from OmniSave's own Instagram sign-in
        (cookies.txt text). Used for Instagram links only, and handed over from memory.

        ``cookies_from_browser``: e.g. "firefox". Lets login-only content download
        using the user's browser login (not used for Instagram when signed in above).
        """
        self._engine = engine or YtDlpEngine()
        self._cookies_from_browser = cookies_from_browser
        self._instagram_cookies = instagram_cookies if has_instagram_login(instagram_cookies) else None
        self._ffmpeg_location = ffmpeg_location
        self._session_expired = False

    @property
    def signed_in_to_instagram(self) -> bool:
        """False once Instagram has rejected the session (``session_expired`` on the result or error)."""
        return self._instagram_cookies is not None

    # ------------------------------------------------------------------ probe
    def probe(self, url: str) -> MediaInfo:
        """Read title, thumbnail and size of a link without downloading. Raises ``DownloadError``."""
        url = _clean_url(url)
        log = _Log()

        def options() -> dict[str, Any]:
            return self._options(url, log) | {"extract_flat": "in_playlist", "skip_download": True}

        info = self._run(url, options, log, download=False)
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
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:  # an unplugged drive, no permission
            raise DownloadError(f"Can't save to {folder} ({exc.strerror or exc}). Pick another folder in Settings.") from exc
        files: list[Path] = []
        log = _Log()

        def cancelled() -> bool:
            return cancel is not None and cancel.is_set()

        def progress_hook(d: dict[str, Any]) -> None:
            if cancelled():
                raise DownloadCancelled("Download cancelled")
            if on_progress is not None:
                on_progress(_to_progress(d))

        def post_hook(filepath: str) -> None:
            files.append(Path(filepath))

        def options() -> dict[str, Any]:
            # Built fresh for every yt-dlp run: the in-memory cookie buffer is used up by each run.
            opts = self._options(url, log) | _FORMATS[quality] | {
                "paths": {"home": str(folder)},
                "outtmpl": {"default": _TEMPLATE},
                "match_filter": _name_folder,  # runs on each video just before yt-dlp names its file
                "progress_hooks": [progress_hook],
                "post_hooks": [post_hook],
                "windowsfilenames": True,
                "overwrites": False,
                "ignoreerrors": "only_download",  # one broken item must not stop a whole playlist
            }
            if quality is Quality.AUDIO_MP3:
                opts["postprocessors"] = [
                    {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"},
                    {"key": "FFmpegMetadata"},
                ]
            else:
                opts["merge_output_format"] = "mp4"
            return opts

        photos: list[dict[str, Any]] = []
        try:
            if detect_platform(url) in _PHOTO_SITES:
                # Posts here can be photos, which yt-dlp doesn't save. Read the post once,
                # let yt-dlp download its videos from what it read, and save the photos below.
                info = self._run(url, options, log, download=False)
                photos = [item for item in _items(info) if _is_photo(item)]
                videos = _videos_only(info)
                if videos is not None and not cancelled():
                    try:
                        self._engine.download_info(videos, options())
                    except EngineError as exc:
                        raise self._explain(str(exc), url, log) from exc
            else:
                self._run(url, options, log, download=True)
        except DownloadError:
            if cancelled():
                raise DownloadCancelled("Download cancelled") from None
            raise
        if cancelled():
            raise DownloadCancelled("Download cancelled")

        if photos and quality is not Quality.AUDIO_MP3:
            for number, item in enumerate(photos, 1):
                if cancelled():
                    raise DownloadCancelled("Download cancelled")
                if on_progress is not None:
                    on_progress(Progress(stage="photos", item_index=number, item_count=len(photos)))
                try:
                    files.append(self._engine.save_file(_best_image(item), _as_photo(item), options()))
                except EngineError as exc:
                    log.errors.append(str(exc))

        files = list(dict.fromkeys(files))  # same file reported twice -> once
        if not files:
            if photos and quality is Quality.AUDIO_MP3:
                raise DownloadError("This post has only photos, so there's no audio to save as MP3. Pick a video format instead.")
            if log.errors:
                raise self._explain(log.errors[-1], url, log)
            raise DownloadError("Nothing was downloaded. The post may be private or deleted.")
        return DownloadResult(files=files, session_expired=self._session_expired)

    # ---------------------------------------------------------------- helpers
    def _options(self, url: str, log: _Log) -> dict[str, Any]:
        platform = detect_platform(url)
        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "logger": log,  # keeps the console clean and remembers errors and warnings
            # A video link copied while a playlist or an endless YouTube mix plays carries that list along.
            # It means the video; the list has its own link (youtube.com/playlist?list=...).
            "noplaylist": True,
        }
        if platform in _PHOTO_SITES:
            options["ignore_no_formats_error"] = True  # photo posts have no video formats; handled above
        if platform is Platform.INSTAGRAM and self._instagram_cookies:
            options["cookiefile"] = io.StringIO(self._instagram_cookies)  # from memory, never a plain file
        elif self._cookies_from_browser:
            options["cookiesfrombrowser"] = (self._cookies_from_browser,)
        if self._ffmpeg_location:
            options["ffmpeg_location"] = self._ffmpeg_location
        return options

    def _run(self, url: str, options: Callable[[], dict[str, Any]], log: _Log, download: bool) -> dict[str, Any]:
        """``extract_info``, recovering once when Instagram rejects the saved sign-in.

        ``options`` is called for every attempt: a cookie buffer can only be read once,
        and a retry must not carry the rejected session.
        """

        def attempt() -> dict[str, Any]:
            reported = len(log.errors)
            info = self._engine.extract_info(url, options(), download)
            if not info:
                # With "ignoreerrors" yt-dlp reports a failed link to the logger and returns
                # nothing instead of raising. Treat both the same.
                raise EngineError(log.errors[-1] if len(log.errors) > reported else "Nothing was found at this link.")
            return info

        using_session = detect_platform(url) is Platform.INSTAGRAM and self.signed_in_to_instagram
        try:
            info = attempt()
        except EngineError as exc:
            page = _is_a_page(str(exc))
            if not (using_session and (page or _rejects_session(str(exc)))):
                raise self._explain(str(exc), url, log) from exc
            # An expired session gets HTTP 401 or the sign-in page even for public posts, and yt-dlp
            # doesn't fall back by itself. Retry signed-out so public posts keep working.
            session = self._instagram_cookies
            self._forget_session()
            try:
                info = attempt()
            except EngineError as again:
                if page and not explain_error(str(again), Platform.INSTAGRAM).needs_login:
                    # Signed-out fares no better, so the page says nothing about the session: keep it.
                    self._instagram_cookies, self._session_expired = session, False
                raise self._explain(str(again), url, log) from again
        self._check_session(log)
        return info

    def _check_session(self, log: _Log) -> None:
        # yt-dlp notices some expired sessions itself, warns, and carries on signed-out.
        if self.signed_in_to_instagram and any("cookies are no longer valid" in w.lower() for w in log.warnings):
            self._forget_session()

    def _forget_session(self) -> None:
        self._instagram_cookies = None
        self._session_expired = True

    def _explain(self, raw: str, url: str, log: _Log) -> DownloadError:
        platform = detect_platform(url)
        if platform is Platform.INSTAGRAM:
            self._check_session(log)
        error = explain_error(raw, platform, signed_in=platform is Platform.INSTAGRAM and self.signed_in_to_instagram)
        if self._session_expired:
            if error.needs_login:  # signing in again is what would fix it
                return DownloadError(
                    "Your Instagram sign-in has expired. Sign in again to continue.",
                    needs_login=True, session_expired=True,
                )
            error.session_expired = True
        return error


class _Log:
    """yt-dlp logger that stays silent and remembers errors and warnings."""

    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        self.warnings.append(msg)

    def error(self, msg: str) -> None:
        self.errors.append(msg)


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
    try:
        parsed = urlparse(url)
    except ValueError:
        raise DownloadError("That doesn't look like a link.") from None
    if parsed.scheme.lower() not in ("http", "https"):
        raise DownloadError("Only web links (https://…) are supported.")
    platform = detect_platform(url)
    if platform is Platform.OTHER:
        raise DownloadError("OmniSave supports YouTube, Instagram, TikTok and Pinterest links only.")
    if platform is Platform.INSTAGRAM and not _INSTAGRAM_POST.match(parsed.path or "/"):
        raise DownloadError("Copy the link of a single post, reel or story — whole profiles and feeds can't be downloaded.")
    return url


def _items(info: dict[str, Any]) -> list[dict[str, Any]]:
    entries = info.get("entries")
    if entries is None:
        return [info]
    return [e for e in entries if isinstance(e, dict)]


def _videos_only(info: dict[str, Any]) -> dict[str, Any] | None:
    """``info`` without its photos (a copy), or None when there's no video left for yt-dlp."""
    if info.get("entries") is None:
        return None if _is_photo(info) else info
    videos = [item for item in _items(info) if not _is_photo(item)]
    return {**info, "entries": videos, "playlist_count": len(videos)} if videos else None


def _folder_for(item: dict[str, Any]) -> str | None:
    """The sub-folder for an item of a playlist or carousel ("<title> [<id>]"), else None.

    Always a single, valid folder name: no path separators, no ".." or reserved
    Windows names, no trailing dots or spaces, and short enough for Windows paths.
    """
    if item.get("playlist_index") is None:
        return None
    title = str(item.get("playlist_title") or item.get("playlist") or "").strip()
    playlist_id = str(item.get("playlist_id") or "").strip()
    name = f"{title} [{playlist_id}]" if title and playlist_id else title or playlist_id
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*%]', "_", name)
    name = " ".join(name.split())[:60].strip(" .")
    if not name:
        return None
    return "_" + name if _RESERVED_NAME.match(name) else name


def _name_folder(info: dict[str, Any], *, incomplete: bool = False) -> str | None:
    """yt-dlp ``match_filter``: sets the sub-folder of each video.

    Skips only what yt-dlp's "generic" extractor found: a link that started at a supported site
    but was redirected to a file on some other one.
    """
    if incomplete:
        return None
    if info.get("extractor_key") == "Generic":
        return "This link leads to a site OmniSave doesn't support"
    info[_FOLDER] = _folder_for(info)
    return None


def _rejects_session(raw: str) -> bool:
    lowered = raw.lower()
    return "http error 401" in lowered or "unauthorized" in lowered


def _is_a_page(raw: str) -> bool:
    """Instagram answered with a web page (mostly its sign-in page) where yt-dlp expected data."""
    lowered = raw.lower()
    return "failed to parse json" in lowered and "<!doctype" in lowered


def _is_photo(item: dict[str, Any]) -> bool:
    """An Instagram/Pinterest item that yt-dlp found no video for, but that has an image."""
    site = str(item.get("extractor_key") or item.get("ie_key") or "").lower()
    return site.startswith(("instagram", "pinterest")) and not item.get("formats") and bool(_best_image(item))


def _as_photo(item: dict[str, Any]) -> dict[str, Any]:
    """The item as named on disk: in its collection's folder, and not titled "Video by …"."""
    title = re.sub(r"^Video by ", "Photo by ", str(item.get("title") or ""))
    return {**item, "title": title or item.get("id") or "photo", _FOLDER: _folder_for(item)}


def _best_image(item: dict[str, Any]) -> str | None:
    # yt-dlp lists thumbnails smallest first; for Instagram the last one is the full-size photo.
    for thumb in reversed(item.get("thumbnails") or []):
        if str(thumb.get("url", "")).startswith("https://"):
            return thumb["url"]
    thumb = item.get("thumbnail")
    return thumb if isinstance(thumb, str) and thumb.startswith("https://") else None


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


# --------------------------------------------------------------------- error messages
_ANSI = re.compile(r"\x1b\[[0-9;]*m")

_BROWSER_COOKIE_FAILURE = ("cookie database", "decrypt", "failed to load cookies", "could not find firefox", "cookies database")
_INSTAGRAM_UNAVAILABLE = ("empty media response", "post isn't available", "not granting access", "media not found")
_INSTAGRAM_LOGIN = ("login page", "rate-limit", "login required", "login_required", "registered users", "checkpoint")

_HINTS: list[tuple[tuple[str, ...], str]] = [
    (("unsupported url",), "This link isn't supported. Copy the link of a single post, video or playlist."),
    (("there is no video in this post",), "This post has no video or photo that OmniSave can save."),
    (("requested format is not available",), "This item isn't available in that format. Try “Best video”."),
    (  # YouTube's answer to many requests in a row, for videos that are open to everyone
        ("not a bot",),
        "{Site} thinks too many requests came from your connection. Wait a few minutes and try again. "
        "If it keeps happening, pick Firefox in Settings to use your login there.",
    ),
    (
        ("sign in to confirm", "confirm your age", "age-restricted", "login required", "log in", "cookies", "private"),
        "{Site} wants you to be signed in for this. Pick Firefox in Settings to use your login there, then try again.",
    ),
    (("http error 403",), "{Site} refused the download. Wait a few minutes and try again; if it keeps happening, update yt-dlp."),
    (("video unavailable", "has been removed", "not available", "http error 404"), "This content is unavailable — it may be deleted or blocked in your region."),
    (("ffmpeg is not installed", "ffmpeg not found", "ffmpeg-location"), "FFmpeg is missing. Install it (winget install ffmpeg) and restart OmniSave."),
    (("failed to parse json",), "{Site} sent something that couldn't be read. Wait a few minutes and try again; if it keeps happening, update yt-dlp."),
    (("getaddrinfo", "timed out", "connection", "network"), "Couldn't reach {site}. Check your internet connection and try again."),
]


def explain_error(raw: str, platform: Platform = Platform.OTHER, *, signed_in: bool = False) -> DownloadError:
    """Turn a yt-dlp error into one short, honest sentence the user can act on.

    yt-dlp gives Instagram posts that were deleted and posts that need a login the
    same "empty media response" error, so the message depends on ``signed_in``.
    """
    message = _ANSI.sub("", raw).removeprefix("ERROR:").strip()
    lowered = message.lower()
    site = platform.value if platform is not Platform.OTHER else "the site"
    instagram = platform is Platform.INSTAGRAM

    if any(n in lowered for n in _BROWSER_COOKIE_FAILURE):
        if instagram:
            return DownloadError(
                "Couldn't read your login from your browser (close it completely and retry) — "
                "or simply sign in to Instagram inside OmniSave.",
                needs_login=True,
            )
        return DownloadError("Couldn't read your login from your browser. Close the browser completely and try again.")

    if instagram and any(n in lowered for n in _INSTAGRAM_UNAVAILABLE):
        if signed_in:
            return DownloadError("This post isn't available — it was deleted, or it's from a private account you don't follow.")
        return DownloadError(
            "Instagram shows this post only to signed-in users — or it was deleted. Sign in to Instagram and try again.",
            needs_login=True,
        )

    if instagram and any(n in lowered for n in _INSTAGRAM_LOGIN):
        if signed_in:
            return DownloadError("Instagram asked you to sign in again. Sign in again to continue.", needs_login=True)
        return DownloadError("Instagram needs you to sign in to see this. Sign in to Instagram and try again.", needs_login=True)

    # "[TikTok] 7404123: ..." - the number is the post's, not an error code, so it isn't searched.
    lowered = re.sub(r"^\[[^\]]+\]\s*[\w-]+:\s*", "", lowered)
    for needles, hint in _HINTS:
        if any(n in lowered for n in needles):
            return DownloadError(hint.format(site=site, Site=site[0].upper() + site[1:]))
    # Unknown error: keep the useful part of yt-dlp's message, drop the "[extractor] id:" prefix.
    message = re.sub(r"^\[[^\]]+\]\s*[^:]*:\s*", "", message)
    return DownloadError(message[:200] or "Something went wrong.")


def friendly_error(raw: str, platform: Platform = Platform.OTHER, *, signed_in: bool = False) -> str:
    return str(explain_error(raw, platform, signed_in=signed_in))
