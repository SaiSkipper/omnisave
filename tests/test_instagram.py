"""Instagram: sign-in session, photo posts, carousels and honest error messages."""

import io
import sys
from pathlib import Path

import pytest

from omnisave.core import Downloader, DownloadError, Platform, Quality, Settings
from omnisave.core.downloader import explain_error
from omnisave.core.engine import EngineError
from omnisave.core.session import (
    Cookie,
    NoProtector,
    SessionStore,
    cookies_to_netscape,
    has_instagram_login,
)

SESSION = cookies_to_netscape([
    Cookie(".instagram.com", "sessionid", "123%3Aabc", expires=2_000_000_000),
    Cookie(".instagram.com", "csrftoken", "tok", expires=2_000_000_000),
])

PHOTO = {
    "id": "Dgdbk-uPdsS", "title": "Video by nasa", "formats": [], "extractor_key": "Instagram",
    "thumbnails": [{"url": "https://cdn.example/small.jpg"}, {"url": "https://cdn.example/full.jpg?x=1"}],
    "http_headers": {"Referer": "https://www.instagram.com/"},
}


class FakeEngine:
    """Plays back yt-dlp results. ``save_file`` stands in for fetching a photo.

    ``error`` may be a string (always fails) or a list (fails with each in turn, then succeeds).
    """

    def __init__(self, info=None, error=None, log=(), files=()):
        self.info = info
        self.errors = list(error) if isinstance(error, list) else [error] * 99 if error else []
        self.log = log  # (level, message) pairs sent to yt-dlp's logger during the run
        self.files = files
        self.calls = []
        self.processed = []
        self.saved = []

    def extract_info(self, url, options, download):
        self.calls.append((url, options, download))
        for level, message in self.log:
            getattr(options["logger"], level)(message)
        if self.errors:
            raise EngineError(self.errors.pop(0))
        if download:
            self._write_files(options)
        return self.info

    def download_info(self, info, options):
        self.processed.append(info)
        self.calls.append(("<info>", options, True))
        self._write_files(options)
        return info

    def _write_files(self, options):
        for name in self.files:
            for hook in options["post_hooks"]:
                hook(str(Path(options["paths"]["home"]) / name))

    def save_file(self, url, info, options):
        path = Path(options["paths"]["home"]) / f"{info['id']}.jpg"
        path.write_bytes(b"jpg")
        self.saved.append((url, info["id"]))
        return path


IG = "https://www.instagram.com/p/Dgdbk-uPdsS/"


# ------------------------------------------------------------------ photos & carousels
def test_photo_post_saves_the_full_size_image(tmp_path):
    engine = FakeEngine(info=PHOTO)
    result = Downloader(engine).download(IG, tmp_path)
    assert engine.saved == [("https://cdn.example/full.jpg?x=1", "Dgdbk-uPdsS")]
    assert result.files == [tmp_path / "Dgdbk-uPdsS.jpg"]
    url, options, download = engine.calls[0]
    assert download is False and options["ignore_no_formats_error"] is True  # read once, without downloading
    assert engine.processed == []  # nothing left for yt-dlp to download


def test_instagram_post_is_fetched_only_once(tmp_path):
    reel = {"id": "r1", "title": "Reel", "formats": [{"format_id": "dash"}], "extractor_key": "Instagram"}
    engine = FakeEngine(info=reel, files=("r1.mp4",))
    result = Downloader(engine).download(IG, tmp_path)
    assert [c[2] for c in engine.calls] == [False, True]  # one extraction, then download from that info
    assert engine.processed == [reel] and result.files == [tmp_path / "r1.mp4"]


def test_carousel_saves_videos_and_photos(tmp_path):
    carousel = {
        "_type": "playlist", "id": "Dga", "title": "Post by nasa",
        "entries": [
            {**PHOTO, "id": "img1"},
            {"id": "vid1", "formats": [{"format_id": "dash"}], "thumbnails": [{"url": "https://cdn.example/v.jpg"}]},
            None,  # an item yt-dlp couldn't read
            {**PHOTO, "id": "img2"},
        ],
    }
    engine = FakeEngine(info=carousel, files=("vid1.mp4",))
    result = Downloader(engine).download(IG, tmp_path)
    assert [i for _, i in engine.saved] == ["img1", "img2"]  # the video is left to yt-dlp
    assert sorted(f.name for f in result.files) == ["img1.jpg", "img2.jpg", "vid1.mp4"]
    [handed_over] = engine.processed
    assert [e["id"] for e in handed_over["entries"]] == ["vid1"]  # yt-dlp only gets the video slide
    assert carousel["entries"][0]["id"] == "img1"  # the original info was not modified


def test_youtube_item_without_formats_is_not_saved_as_a_photo(tmp_path):
    upcoming = {**PHOTO, "id": "live1", "extractor_key": "Youtube"}
    engine = FakeEngine(info=upcoming, log=[("error", "ERROR: [youtube] live1: This live event will begin in 3 hours")])
    with pytest.raises(DownloadError):
        Downloader(engine).download("https://youtu.be/live1", tmp_path)
    assert engine.saved == []
    assert "ignore_no_formats_error" not in engine.calls[0][1]


def test_mp3_of_a_photo_post_explains_itself(tmp_path):
    with pytest.raises(DownloadError, match="only photos"):
        Downloader(FakeEngine(info=PHOTO)).download(IG, tmp_path, Quality.AUDIO_MP3)


def test_photo_fetch_failure_is_reported(tmp_path):
    class Broken(FakeEngine):
        def save_file(self, url, info, options):
            raise EngineError("HTTP Error 403: Forbidden")

    with pytest.raises(DownloadError):
        Downloader(Broken(info=PHOTO)).download(IG, tmp_path)


# ------------------------------------------------------------------ file names
def test_collection_items_are_named_into_a_safe_sub_folder(tmp_path):
    engine = FakeEngine(info={"id": "x", "title": "t", "formats": [{}]}, files=("x.mp4",))
    Downloader(engine).download("https://youtu.be/x", tmp_path)
    name = engine.calls[0][1]["match_filter"]
    item = {"id": "v1", "title": "Clip", "playlist_index": 2, "playlist_title": "Post by nasa", "playlist_id": "Dga"}
    assert name(item, incomplete=False) is None  # never filters anything out
    assert item["omnisave_folder"] == "Post by nasa [Dga]"
    single = {"id": "v1", "title": "Clip"}
    name(single, incomplete=False)
    assert single["omnisave_folder"] is None


def test_carousel_photos_get_the_same_folder_as_its_videos(tmp_path):
    carousel = {"_type": "playlist", "id": "Dga", "title": "Post by nasa", "entries": [
        {**PHOTO, "id": "img1", "playlist_index": 1, "playlist_title": "Post by nasa", "playlist_id": "Dga"},
    ]}
    seen = []

    class Recording(FakeEngine):
        def save_file(self, url, info, options):
            seen.append(info)
            return super().save_file(url, info, options)

    Downloader(Recording(info=carousel)).download(IG, tmp_path)
    assert seen[0]["omnisave_folder"] == "Post by nasa [Dga]"
    assert seen[0]["title"] == "Photo by nasa"  # Instagram calls every post "Video by …"


@pytest.mark.parametrize("title", ["..", ".", "...", "", " .. ", "a/b", "../../evil", "..\\..\\evil", "CON", "nul.txt",
                                   "x" * 300, "Ok %(id)s", "تجميعة"])
def test_hostile_playlist_names_stay_inside_the_download_folder(title, tmp_path):
    yt_dlp = pytest.importorskip("yt_dlp")
    from omnisave.core.downloader import _TEMPLATE, _name_folder

    info = {"id": "abc", "title": "T", "ext": "mp4", "playlist_index": 1, "playlist_title": title, "playlist_id": ""}
    _name_folder(info, incomplete=False)
    options = {"paths": {"home": str(tmp_path)}, "outtmpl": {"default": _TEMPLATE}, "windowsfilenames": True, "quiet": True}
    with yt_dlp.YoutubeDL(options) as ydl:
        path = Path(ydl.prepare_filename(info)).resolve()
    assert path.is_relative_to(tmp_path.resolve())
    assert len(path.relative_to(tmp_path.resolve()).parts) <= 2  # at most one sub-folder
    folder = path.parent.name
    assert folder.split(".")[0].upper() not in {"CON", "PRN", "AUX", "NUL"}
    assert not folder.endswith((".", " "))


# ------------------------------------------------------------------ links
@pytest.mark.parametrize("url", [
    "https://www.instagram.com/nasa/",
    "https://www.instagram.com/nasa/reels/",
    "https://www.instagram.com/reels/audio/123/",
    "https://www.instagram.com/explore/",
])
def test_profile_and_feed_links_get_a_clear_message(url, tmp_path):
    engine = FakeEngine(info=PHOTO)
    with pytest.raises(DownloadError, match="single post"):
        Downloader(engine).probe(url)
    assert engine.calls == []


@pytest.mark.parametrize("url", [
    "https://www.instagram.com/p/Dgdbk-uPdsS/",
    "https://www.instagram.com/reel/DggJ6HXJodo/?igsh=MWQ1ZGUxMzBkMA==",
    "https://www.instagram.com/nasa/reel/DggJ6HXJodo/",
    "https://www.instagram.com/nasa/p/DgiICucjVx7/",
    "https://www.instagram.com/reels/Cop84x6u7CP/",
    "https://www.instagram.com/tv/BkfuX9UB-eK/",
    "https://www.instagram.com/share/reel/_69O6RoGd",
    "https://www.instagram.com/stories/nasa/3512345678901234567/",
    "instagram.com/p/Dgdbk-uPdsS",
])
def test_every_post_link_format_is_accepted(url):
    engine = FakeEngine(info=PHOTO)
    Downloader(engine).probe(url)
    assert len(engine.calls) == 1


# ------------------------------------------------------------------ sign-in session
def test_session_cookies_go_to_instagram_only_and_from_memory(tmp_path):
    engine = FakeEngine(info={"id": "x", "title": "t", "formats": [{}]}, files=("x.mp4",))
    downloader = Downloader(engine, instagram_cookies=SESSION, cookies_from_browser="firefox")
    downloader.download(IG, tmp_path)
    options = engine.calls[0][1]
    assert isinstance(options["cookiefile"], io.StringIO)
    assert "sessionid" in options["cookiefile"].getvalue()
    assert "cookiesfrombrowser" not in options  # the built-in sign-in wins for Instagram

    downloader.download("https://youtu.be/x", tmp_path)
    options = engine.calls[-1][1]
    assert "cookiefile" not in options
    assert options["cookiesfrombrowser"] == ("firefox",)


def test_each_run_gets_a_fresh_cookie_buffer(tmp_path):
    engine = FakeEngine(info=PHOTO)
    Downloader(engine, instagram_cookies=SESSION).download(IG, tmp_path)
    Downloader(engine, instagram_cookies=SESSION).probe(IG)
    first, second = engine.calls[0][1]["cookiefile"], engine.calls[1][1]["cookiefile"]
    assert first is not second and second.tell() == 0


def test_netscape_cookie_text():
    lines = [ln for ln in SESSION.splitlines() if ln and not ln.startswith("#")]
    assert lines[0].split("\t") == [".instagram.com", "TRUE", "/", "TRUE", "2000000000", "sessionid", "123%3Aabc"]
    assert SESSION.startswith("# Netscape HTTP Cookie File")
    assert has_instagram_login(SESSION)
    assert not has_instagram_login(cookies_to_netscape([Cookie(".instagram.com", "csrftoken", "x")]))
    assert not has_instagram_login(cookies_to_netscape([Cookie(".evil.com", "sessionid", "x")]))
    assert not has_instagram_login("")


def test_cookie_values_cannot_break_the_file_format():
    text = cookies_to_netscape([Cookie(".instagram.com", "sessionid", "a\tb\nc")])
    assert len([ln for ln in text.splitlines() if ln and not ln.startswith("#")]) == 1


def test_session_store_roundtrip(tmp_path):
    store = SessionStore(tmp_path / "ig.session", NoProtector())
    assert store.load() is None
    store.save(SESSION)
    assert store.load() == SESSION
    store.clear()
    assert store.load() is None and not (tmp_path / "ig.session").exists()


def test_session_store_refuses_text_without_a_login(tmp_path):
    store = SessionStore(tmp_path / "ig.session", NoProtector())
    with pytest.raises(ValueError):
        store.save("# Netscape HTTP Cookie File\n")


def test_damaged_session_file_counts_as_signed_out(tmp_path):
    class Failing(NoProtector):
        def unprotect(self, data):
            raise OSError("cannot decrypt")

    path = tmp_path / "ig.session"
    SessionStore(path, NoProtector()).save(SESSION)
    assert SessionStore(path, Failing()).load() is None


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")
def test_session_is_encrypted_on_disk_with_dpapi(tmp_path):
    from omnisave.core.session import DpapiProtector

    path = tmp_path / "ig.session"
    store = SessionStore(path, DpapiProtector())
    store.save(SESSION)
    assert b"sessionid" not in path.read_bytes()  # not readable as plain text
    assert store.load() == SESSION


# ------------------------------------------------------------------ honest errors
EMPTY = ("ERROR: [Instagram] X: Instagram sent an empty media response. Check if this post is accessible "
         "in your browser without being logged-in. If it is not, then use --cookies-from-browser")


def test_empty_response_when_signed_out_offers_sign_in():
    error = explain_error(EMPTY, Platform.INSTAGRAM, signed_in=False)
    assert error.needs_login and "sign in" in str(error).lower() and "deleted" in str(error).lower()


def test_empty_response_when_signed_in_says_unavailable_not_login():
    error = explain_error(EMPTY, Platform.INSTAGRAM, signed_in=True)
    assert not error.needs_login and "isn't available" in str(error)


@pytest.mark.parametrize("raw", [
    "ERROR: Could not copy Chrome cookie database. See https://github.com/yt-dlp/yt-dlp/issues/7271",
    "ERROR: Failed to decrypt with DPAPI. See https://github.com/yt-dlp/yt-dlp/issues/10927",
])
def test_browser_cookie_failures_are_named_correctly(raw):
    error = explain_error(raw, Platform.INSTAGRAM, signed_in=False)
    assert "browser" in str(error).lower() and "close" in str(error).lower()
    assert error.needs_login  # the built-in sign-in is the fix


def test_rate_limit_redirect_asks_to_sign_in():
    raw = ("ERROR: [Instagram] X: The webpage request was redirected to the login page. "
           "You have exceeded the rate-limit for accessing posts anonymously")
    assert explain_error(raw, Platform.INSTAGRAM, signed_in=False).needs_login


def test_expired_session_is_detected(tmp_path):
    engine = FakeEngine(
        log=[("warning", "[Instagram] The provided Instagram account cookies are no longer valid")],
        error=EMPTY,
    )
    with pytest.raises(DownloadError) as caught:
        Downloader(engine, instagram_cookies=SESSION).download(IG, tmp_path)
    assert caught.value.session_expired and caught.value.needs_login
    assert "expired" in str(caught.value)


UNAUTHORIZED = ("ERROR: [Instagram] X: Video info extraction failed: HTTP Error 401: Unauthorized "
                "(caused by <HTTPError 401: Unauthorized>)")


def test_rejected_session_retries_without_it_and_reports_expiry(tmp_path):
    reel = {"id": "r1", "title": "Reel", "formats": [{"format_id": "dash"}], "extractor_key": "Instagram"}
    engine = FakeEngine(info=reel, files=("r1.mp4",), error=[UNAUTHORIZED])
    downloader = Downloader(engine, instagram_cookies=SESSION)
    result = downloader.download(IG, tmp_path)
    assert result.files and result.session_expired
    assert "cookiefile" in engine.calls[0][1] and "cookiefile" not in engine.calls[1][1]  # retried signed-out
    assert not downloader.signed_in_to_instagram


def test_rejected_session_and_gated_post_asks_to_sign_in_again(tmp_path):
    engine = FakeEngine(error=[UNAUTHORIZED, EMPTY])
    with pytest.raises(DownloadError) as caught:
        Downloader(engine, instagram_cookies=SESSION).download(IG, tmp_path)
    assert caught.value.session_expired and caught.value.needs_login and "expired" in str(caught.value)


# What an expired session gets since December 2026: the sign-in page, with no error code.
SIGN_IN_PAGE = ("ERROR: [Instagram] X: Failed to parse JSON (caused by JSONDecodeError(\"Expecting value in "
                "'<!DOCTYPE ': line 1 column 1 (char 0)\")); please report this issue on https://github.com/yt-dlp")


def test_sign_in_page_instead_of_the_post_retries_signed_out(tmp_path):
    reel = {"id": "r1", "title": "Reel", "formats": [{"format_id": "dash"}], "extractor_key": "Instagram"}
    engine = FakeEngine(info=reel, files=("r1.mp4",), error=[SIGN_IN_PAGE])
    downloader = Downloader(engine, instagram_cookies=SESSION)
    result = downloader.download(IG, tmp_path)
    assert result.files and result.session_expired
    assert "cookiefile" not in engine.calls[1][1]
    assert not downloader.signed_in_to_instagram


def test_sign_in_page_and_gated_post_asks_to_sign_in_again(tmp_path):
    with pytest.raises(DownloadError) as caught:
        Downloader(FakeEngine(error=[SIGN_IN_PAGE, EMPTY]), instagram_cookies=SESSION).download(IG, tmp_path)
    assert caught.value.session_expired and "expired" in str(caught.value)


@pytest.mark.parametrize("second", [SIGN_IN_PAGE, "ERROR: [Instagram] X: The read operation timed out"])
def test_a_page_that_also_comes_signed_out_keeps_the_sign_in(tmp_path, second):
    downloader = Downloader(FakeEngine(error=[SIGN_IN_PAGE, second]), instagram_cookies=SESSION)
    with pytest.raises(DownloadError) as caught:
        downloader.download(IG, tmp_path)
    assert not caught.value.session_expired and downloader.signed_in_to_instagram  # Instagram's trouble, not the user's
    assert "JSON" not in str(caught.value)


class Swallowing(FakeEngine):
    """What yt-dlp really does with ``ignoreerrors``: logs the failure and returns nothing."""

    def extract_info(self, url, options, download):
        self.calls.append((url, options, download))
        if self.errors:
            options["logger"].error(self.errors.pop(0))
            return {}
        return self.info


def test_reported_401_also_retries_signed_out(tmp_path):
    reel = {"id": "r1", "title": "Reel", "formats": [{"format_id": "dash"}], "extractor_key": "Instagram"}
    engine = Swallowing(info=reel, files=("r1.mp4",), error=[UNAUTHORIZED])
    result = Downloader(engine, instagram_cookies=SESSION).download(IG, tmp_path)
    assert result.files and result.session_expired
    assert "cookiefile" not in engine.calls[1][1]


def test_reported_failure_never_reaches_the_download_step(tmp_path):
    engine = Swallowing(error=[EMPTY])
    with pytest.raises(DownloadError) as caught:
        Downloader(engine).download(IG, tmp_path)
    assert caught.value.needs_login and "deleted" in str(caught.value)
    assert engine.processed == []


def test_401_without_a_session_is_not_retried(tmp_path):
    engine = FakeEngine(error=UNAUTHORIZED)
    with pytest.raises(DownloadError):
        Downloader(engine).download(IG, tmp_path)
    assert len(engine.calls) == 1


def test_youtube_login_errors_do_not_offer_instagram_sign_in():
    raw = "ERROR: [youtube] x: Sign in to confirm you're not a bot. Use --cookies-from-browser or --cookies"
    error = explain_error(raw, Platform.YOUTUBE)
    assert not error.needs_login and "Firefox" in str(error)


# ------------------------------------------------------------------ settings
def test_chromium_browsers_are_dropped_on_windows(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    path.write_text('{"cookies_browser": "brave"}')
    monkeypatch.setattr(sys, "platform", "win32")
    assert Settings.load(path).cookies_browser == ""
    path.write_text('{"cookies_browser": "firefox"}')
    assert Settings.load(path).cookies_browser == "firefox"
