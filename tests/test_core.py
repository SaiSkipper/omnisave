import threading
from datetime import datetime
from pathlib import Path

import pytest

from omnisave.core import (
    DownloadCancelled,
    Downloader,
    DownloadError,
    History,
    HistoryEntry,
    Platform,
    Quality,
    Settings,
    detect_platform,
    friendly_error,
    looks_like_url,
)
from omnisave.core.downloader import explain_error
from omnisave.core.engine import EngineError


class FakeEngine:
    """Stands in for yt-dlp: records the options it got and plays back a scripted download."""

    def __init__(self, info=None, files=("clip.mp4",), error=None, progress=None, log_errors=()):
        self.info = info or {"id": "abc", "title": "A clip", "uploader": "someone", "duration": 12.0}
        self.files = files
        self.error = error
        self.progress = progress or [
            {"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100, "speed": 10.0, "eta": 5},
            {"status": "finished"},
        ]
        self.log_errors = log_errors
        self.calls = []

    def extract_info(self, url, options, download):
        self.calls.append((url, options, download))
        if self.error:
            raise EngineError(self.error)
        if download:
            self._play(options)
        return self.info

    def download_info(self, info, options):
        self.calls.append(("<info>", options, True))
        self._play(options)
        return info

    def _play(self, options):
        for message in self.log_errors:
            options["logger"].error(message)
        for event in self.progress:
            for hook in options["progress_hooks"]:
                hook(event)
        for name in self.files:
            for hook in options["post_hooks"]:
                hook(str(Path(options["paths"]["home"]) / name))


# ------------------------------------------------------------------ platforms
@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", Platform.YOUTUBE),
        ("youtu.be/dQw4w9WgXcQ", Platform.YOUTUBE),
        ("https://music.youtube.com/playlist?list=x", Platform.YOUTUBE),
        ("https://www.instagram.com/reel/Cxyz/", Platform.INSTAGRAM),
        ("https://vm.tiktok.com/ZM123/", Platform.TIKTOK),
        ("https://www.tiktok.com/@user/video/1", Platform.TIKTOK),
        ("https://www.pinterest.com/pin/123/", Platform.PINTEREST),
        ("https://pinterest.co.uk/pin/123/", Platform.PINTEREST),
        ("https://pin.it/abc", Platform.PINTEREST),
        ("https://notyoutube.com/watch", Platform.OTHER),
        ("https://example.com/youtube.com", Platform.OTHER),
        ("", Platform.OTHER),
    ],
)
def test_detect_platform(url, expected):
    assert detect_platform(url) is expected


def test_only_media_files_count_as_openable():
    from omnisave.core import is_media

    assert is_media("clip.MP4") and is_media(Path("song.mp3")) and is_media("pin.webp")
    for name in ("setup.exe", "run.bat", "x.lnk", "page.html", "a.mp4.exe", "script.ps1", "noext"):
        assert not is_media(name)


def test_looks_like_url():
    assert looks_like_url("https://youtu.be/x")
    assert looks_like_url("tiktok.com/@a/video/1")
    assert not looks_like_url("hello world")
    assert not looks_like_url("just-text")


# ---------------------------------------------------------------------- probe
def test_probe_single_video():
    info = Downloader(FakeEngine(info={"id": "x", "title": "Song", "uploader": "Band", "duration": 200,
                                       "thumbnail": "http://t/1.jpg"})).probe("youtu.be/x")
    assert info.title == "Song"
    assert info.platform is Platform.YOUTUBE
    assert info.url == "https://youtu.be/x"
    assert not info.is_collection


def test_probe_playlist_counts_entries_and_finds_thumbnail():
    engine = FakeEngine(info={"title": "Mix", "entries": [{"thumbnails": [{"url": "a"}, {"url": "b"}]}, {}]})
    info = Downloader(engine).probe("https://www.youtube.com/playlist?list=1")
    assert info.entry_count == 2 and info.is_collection
    assert info.thumbnail == "b"
    _, options, download = engine.calls[0]
    assert download is False and options["extract_flat"] == "in_playlist"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/malware.exe",  # generic sites are refused
        "https://youtube.com@evil.example/x",  # user-info trick: the real host is evil.example
        "file:///C:/Windows/System32/calc.exe",
        "ftp://youtube.com/x",
        "javascript:alert(1)",
    ],
)
def test_unsupported_or_dangerous_links_never_reach_the_engine(url, tmp_path):
    engine = FakeEngine()
    with pytest.raises(DownloadError):
        Downloader(engine).probe(url)
    with pytest.raises(DownloadError):
        Downloader(engine).download(url, tmp_path)
    assert engine.calls == []


def test_probe_empty_url():
    with pytest.raises(DownloadError, match="Paste a link"):
        Downloader(FakeEngine()).probe("   ")


# ------------------------------------------------------------------- download
def test_download_reports_progress_and_files(tmp_path):
    seen = []
    result = Downloader(FakeEngine()).download("https://tiktok.com/@a/video/1", tmp_path, on_progress=seen.append)
    assert result.files == [tmp_path / "clip.mp4"]
    assert seen[0].stage == "downloading" and seen[0].fraction == 0.5 and seen[0].eta == 5
    assert seen[1].stage == "processing"


def test_audio_quality_converts_to_mp3(tmp_path):
    engine = FakeEngine(files=("song.mp3",))
    Downloader(engine).download("https://youtu.be/x", tmp_path, Quality.AUDIO_MP3)
    options = engine.calls[0][1]
    assert options["format"] == "ba/b"
    assert options["postprocessors"][0]["preferredcodec"] == "mp3"
    assert "merge_output_format" not in options


def _picked(quality, sizes, tmp_path):
    """Which of these picture sizes yt-dlp itself would save, without the internet."""
    yt_dlp = pytest.importorskip("yt_dlp")
    engine = FakeEngine()
    Downloader(engine).download("https://youtu.be/x", tmp_path, quality)
    options = engine.calls[0][1]
    assert options["merge_output_format"] == "mp4"
    formats = [{"format_id": f"{w}x{h}", "url": "https://example.com/v", "ext": "mp4", "width": w, "height": h,
                "tbr": w * h / 1000, "vcodec": "avc1", "acodec": "mp4a"} for w, h in sizes]
    video = {"id": "x", "title": "t", "formats": formats, "extractor": "t", "extractor_key": "T"}
    choice = {k: options[k] for k in ("format", "format_sort") if k in options}
    with yt_dlp.YoutubeDL({"quiet": True, "simulate": True, **choice}) as ydl:
        return ydl.process_video_result(video, download=False)["format_id"]


@pytest.mark.parametrize(
    ("quality", "sizes", "expected"),
    [
        (Quality.P1080, [(640, 360), (1280, 720), (1920, 1080), (3840, 2160)], "1920x1080"),
        (Quality.P720, [(640, 360), (1280, 720), (1920, 1080), (3840, 2160)], "1280x720"),
        (Quality.BEST, [(640, 360), (1280, 720), (1920, 1080), (3840, 2160)], "3840x2160"),
        # upright videos: the shorter side is what counts
        (Quality.P1080, [(360, 640), (608, 1080), (720, 1280), (1080, 1920), (2160, 3840)], "1080x1920"),
        (Quality.P720, [(406, 720), (576, 1024), (720, 1280), (1080, 1920)], "720x1280"),
        # nothing that small: the nearest one, not an error
        (Quality.P720, [(3840, 2160), (1920, 1080)], "1920x1080"),
    ],
)
def test_the_saved_picture_size(quality, sizes, expected, tmp_path):
    assert _picked(quality, sizes, tmp_path) == expected


def test_a_video_link_from_a_playlist_means_the_video(tmp_path):
    engine = FakeEngine()
    Downloader(engine).download("https://www.youtube.com/watch?v=x&list=RDx&start_radio=1", tmp_path)
    assert engine.calls[0][1]["noplaylist"] is True


def test_a_redirect_to_another_site_is_not_downloaded(tmp_path):
    engine = FakeEngine()
    Downloader(engine).download("https://youtu.be/x", tmp_path)
    check = engine.calls[0][1]["match_filter"]
    assert "doesn't support" in check({"extractor_key": "Generic", "title": "setup.exe"}, incomplete=False)
    assert check({"extractor_key": "Youtube", "title": "clip"}, incomplete=False) is None


def test_a_folder_that_cannot_be_made_is_explained(tmp_path):
    (tmp_path / "file").write_text("not a folder")
    with pytest.raises(DownloadError, match="Pick another folder"):
        Downloader(FakeEngine()).download("https://youtu.be/x", tmp_path / "file" / "videos")


def test_cookies_browser_is_passed_through(tmp_path):
    engine = FakeEngine()
    Downloader(engine, cookies_from_browser="firefox").download("https://instagram.com/p/1", tmp_path)
    assert engine.calls[0][1]["cookiesfrombrowser"] == ("firefox",)


def test_cancel_stops_download(tmp_path):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(DownloadCancelled):
        Downloader(FakeEngine()).download("https://youtu.be/x", tmp_path, cancel=cancel)


def test_engine_error_becomes_friendly_message(tmp_path):
    engine = FakeEngine(error="ERROR: [Instagram] abc: Requested content is not available, rate-limit reached or login required")
    with pytest.raises(DownloadError, match="sign in to see this"):
        Downloader(engine).download("https://www.instagram.com/p/abc/", tmp_path)


def test_no_files_uses_logged_error(tmp_path):
    engine = FakeEngine(files=(), log_errors=["ERROR: [youtube] x: Video unavailable"])
    with pytest.raises(DownloadError, match="unavailable"):
        Downloader(engine).download("https://youtu.be/x", tmp_path)


def test_friendly_error_fallback_strips_prefix():
    assert friendly_error("ERROR: [generic] xyz: Weird thing happened") == "Weird thing happened"


# ------------------------------------------------------------ history & settings
def test_history_roundtrip():
    history = History(":memory:")
    history.add(HistoryEntry("u1", "First", Platform.TIKTOK, "Best video", [Path("a.mp4")], datetime(2026, 1, 1)))
    history.add(HistoryEntry("u2", "Second", Platform.YOUTUBE, "Audio only (MP3)", [Path("b.mp3")], datetime(2026, 1, 2)))
    recent = history.recent()
    assert [e.title for e in recent] == ["Second", "First"]
    assert recent[0].files == [Path("b.mp3")] and recent[0].platform is Platform.YOUTUBE
    history.clear()
    assert history.recent() == []


def test_settings_roundtrip_and_bad_file(tmp_path):
    path = tmp_path / "settings.json"
    assert Settings.load(path) == Settings()
    Settings(quality="AUDIO_MP3", max_parallel=99).save(path)
    loaded = Settings.load(path)
    assert loaded.quality_enum is Quality.AUDIO_MP3 and loaded.max_parallel == 6
    path.write_text("{not json")
    assert Settings.load(path) == Settings()


def test_settings_with_wrong_types_fall_back_safely(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"max_parallel": "lots", "cookies_browser": "../../evil", "quality": 5, "watch_clipboard": false}')
    loaded = Settings.load(path)
    assert loaded.max_parallel == 2 and loaded.cookies_browser == "" and loaded.quality == "BEST"
    assert loaded.watch_clipboard is False
    path.write_text("[1, 2, 3]")
    assert Settings.load(path) == Settings()


@pytest.mark.parametrize("url", ["https://[abc", "http://[::1", "[", "https://pinterest.zip/x", "https://pinterest.ab.io/x.exe"])
def test_odd_and_lookalike_links_are_refused(url):
    assert detect_platform(url) is Platform.OTHER
    assert not looks_like_url("https://[abc")
    with pytest.raises(DownloadError):
        Downloader(FakeEngine()).probe(url)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("ERROR: [TikTok] 7404123412341234123: Unable to extract webpage", "Unable to extract webpage"),
        ("ERROR: unable to download video data: HTTP Error 404: Not Found", "This content is unavailable"),
        ("ERROR: unable to download video data: HTTP Error 403: Forbidden", "update yt-dlp"),
        ("ERROR: Postprocessing: ffmpeg exited with code 1", "ffmpeg exited"),
        ("ERROR: Postprocessing: ffprobe and ffmpeg not found. Please install", "FFmpeg is missing"),
    ],
)
def test_errors_are_not_mistaken_for_others(raw, expected):
    assert expected in friendly_error(raw)


def test_a_damaged_history_is_set_aside(tmp_path):
    path = tmp_path / "history.db"
    path.write_bytes(b"not a database" * 100)
    history = History(path)
    history.add(HistoryEntry("u", "New", Platform.TIKTOK, "Best video", [], datetime(2026, 1, 1)))
    assert [e.title for e in history.recent()] == ["New"]
    history.close()
    assert (tmp_path / "history.db.bad").read_bytes().startswith(b"not a database")


def test_one_odd_history_row_does_not_hide_the_others(tmp_path):
    history = History(":memory:")
    history.add(HistoryEntry("u1", "Good", Platform.TIKTOK, "Best video", [], datetime(2026, 1, 1)))
    history._db.execute("INSERT INTO downloads (url, title, platform, quality, files, finished_at) "
                        "VALUES ('u2', 'Bad', 'MySpace', 'Best video', '[]', '2026-01-01T00:00:00')")
    assert [e.title for e in history.recent()] == ["Good"]


def test_the_download_folder_follows_a_moved_downloads_folder(monkeypatch):
    winreg = pytest.importorskip("winreg")
    from omnisave.core import settings

    monkeypatch.setattr(settings.sys, "platform", "win32")
    monkeypatch.setattr(winreg, "QueryValueEx", lambda key, name: ("D:\\Stuff", 1))
    assert settings.default_download_dir() == Path("D:\\Stuff/OmniSave")
    monkeypatch.setattr(winreg, "QueryValueEx", lambda key, name: ("%NO_SUCH_VARIABLE%\\Downloads", 1))
    assert settings.default_download_dir() == Path.home() / "Downloads" / "OmniSave"


@pytest.mark.parametrize("apostrophe", ["'", "\u2019"])
def test_a_bot_check_says_to_wait(apostrophe):
    raw = f"ERROR: [youtube] aqz-KE-bpKQ: Sign in to confirm you{apostrophe}re not a bot. Use --cookies-from-browser"
    message = str(explain_error(raw, Platform.YOUTUBE))
    assert message.startswith("YouTube thinks too many requests") and "Wait a few minutes" in message
    assert "signed in" in str(explain_error("ERROR: [youtube] x: Sign in to confirm your age.", Platform.YOUTUBE))
