"""Checks against the real sites. Off by default (they need the internet and sites change).

    OMNISAVE_LIVE=1 pytest tests/test_live.py -v
"""

import os

import pytest

from omnisave.core import Downloader, DownloadError, Quality
from omnisave.core.session import Cookie, cookies_to_netscape

pytestmark = pytest.mark.skipif(not os.environ.get("OMNISAVE_LIVE"), reason="set OMNISAVE_LIVE=1 to run")


@pytest.mark.parametrize("url", [
    "https://www.instagram.com/reel/DggJ6HXJodo/",
    "https://www.instagram.com/nasa/reel/DggJ6HXJodo/",  # the format Instagram's web app copies
    "https://www.instagram.com/reel/DgnVN8gvDk7/?igsh=MWQ1ZGUxMzBkMA==",  # the format the phone app shares
])
def test_public_reel_downloads(url, tmp_path):
    result = Downloader().download(url, tmp_path)
    assert result.files and all(f.suffix == ".mp4" and f.stat().st_size > 100_000 for f in result.files)


def test_photo_post_saves_a_full_size_jpg(tmp_path):
    result = Downloader().download("https://www.instagram.com/nasa/p/DgiICucjVx7/", tmp_path)
    [photo] = result.files
    assert photo.suffix == ".jpg" and photo.read_bytes()[:3] == b"\xff\xd8\xff"  # a real JPEG
    assert photo.stat().st_size > 50_000  # full size, not a thumbnail


def test_carousel_saves_every_slide_in_its_own_folder(tmp_path):
    result = Downloader().download("https://www.instagram.com/p/DgaUGIuDT0h/", tmp_path)
    assert len(result.files) == 2
    assert all(f.parent != tmp_path and f.parent.parent == tmp_path for f in result.files)


def test_deleted_post_says_so_and_offers_sign_in(tmp_path):
    with pytest.raises(DownloadError) as caught:
        Downloader().download("https://www.instagram.com/share/reel/_69O6RoGd", tmp_path)
    assert caught.value.needs_login and "deleted" in str(caught.value)


def test_expired_session_still_downloads_public_reels(tmp_path):
    stale = cookies_to_netscape([Cookie(".instagram.com", "sessionid", "0%3Aexpired%3A0", expires=2_000_000_000)])
    result = Downloader(instagram_cookies=stale).download("https://www.instagram.com/reel/DggJ6HXJodo/", tmp_path)
    assert result.files


def test_mp3_from_a_reel(tmp_path):
    result = Downloader().download("https://www.instagram.com/reel/DggJ6HXJodo/", tmp_path, Quality.AUDIO_MP3)
    assert result.files[0].suffix == ".mp3"
