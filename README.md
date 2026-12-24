<div align="center">

# OmniSave

**One desktop app to save videos, audio and images from YouTube, Instagram, TikTok and Pinterest.**

[![CI](https://github.com/SaiSkipper/omnisave/actions/workflows/ci.yml/badge.svg)](https://github.com/SaiSkipper/omnisave/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![Qt](https://img.shields.io/badge/UI-PySide6%20(Qt%206)-41CD52?logo=qt&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-8b6cff)

![OmniSave downloading from four platforms at once](docs/downloads.png)

</div>

## Why

Every platform has its own "downloader" website, most of them full of ads. OmniSave puts all of them behind
one clean window: paste a link, pick a format, done.

## Features

- **Four platforms, one box** — YouTube (videos, Shorts, playlists), Instagram (reels, videos, photos,
  carousels; stories when signed in), TikTok and Pinterest (videos and images). The site is detected as you type.
- **Photos too** — Instagram and Pinterest photos are saved full size; a carousel's slides (photos and
  videos) go into one folder named after the post.
- **Formats** — best quality, 1080p, 720p, or **MP3** audio with tags. 1080p is the shorter side, so an
  upright reel is saved as 1080 x 1920.
- **Playlists on purpose** — a video link copied while a playlist or mix is playing saves that one video.
  Paste the playlist's own link (`youtube.com/playlist?list=…`) to save all of it.
- **Parallel queue** — several downloads at once, live speed / ETA, cancel and retry.
- **Thumbnails and titles** before the download starts.
- **Clipboard pickup** — copy a link anywhere, switch to OmniSave, press Enter. Drag-and-drop works too.
- **History** with search, "show in folder" and "download again", stored in SQLite.
- **Built-in Instagram sign-in** — for posts Instagram shows only to signed-in users. You sign in on
  Instagram's own page inside the app; OmniSave never sees your password and keeps the session encrypted.
  If the session expires, public posts keep downloading and the app asks you to sign in again.
- **Honest errors** — "This post isn't available — it was deleted, or it's from a private account you
  don't follow" instead of a stack trace, with a "Sign in to Instagram" button when that would help.

| History | Settings |
|---|---|
| ![History](docs/history.png) | ![Settings](docs/settings.png) |

## Download for Windows

**[Download OmniSave-windows.zip](https://github.com/SaiSkipper/omnisave/releases/latest/download/OmniSave-windows.zip)**,
extract it and start `OmniSave.exe`. Python is not needed.
HD video and MP3 need FFmpeg: `winget install ffmpeg`. Sites change often, so if downloads stop working, use the Python
version below, where `pip install -U yt-dlp` brings the newest site support.

The program is built from this code by [GitHub Actions](.github/workflows/release.yml), but it is not signed with a
paid certificate. Windows may warn about it, and Smart App Control refuses to start it. If so, use Python as below.

## Run it

You need **Python 3.10+** and **FFmpeg** (for HD video and MP3).

```powershell
winget install ffmpeg            # Windows; use brew/apt on macOS/Linux
git clone https://github.com/SaiSkipper/omnisave.git
cd omnisave
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m omnisave
```

On macOS and Linux, write `.venv/bin/python` instead of `.venv\Scripts\python`.

Build a standalone `OmniSave.exe` (no Python needed on the target PC):

```powershell
.venv\Scripts\python scripts/build_exe.py      # result: dist/OmniSave/OmniSave.exe
```

Tagged releases (`v*`) are built automatically by GitHub Actions and attached to the release.

## How it works

```mermaid
flowchart LR
    UI["Qt window<br/>(ui/)"] -- "probe(url)<br/>download(url, folder, quality)" --> D["Downloader<br/>(core/downloader.py)"]
    D -- "extract_info / download_info / save_file" --> E{{"Engine seam"}}
    E --> Y["YtDlpEngine<br/>(real sites)"]
    E -.-> F["FakeEngine<br/>(tests)"]
    UI --> H[("History<br/>SQLite")]
    UI --> S[("Settings<br/>JSON")]
```

- **`core/` knows nothing about the UI.** The window talks to one class, `Downloader`, through two calls:
  `probe()` and `download()`. Format strings, playlist folders, progress maths, cancelling and turning
  cryptic errors into readable ones all live behind those two calls.
- **The network sits behind a seam.** `Downloader` only calls the three methods of `Engine`. The app
  plugs in yt-dlp; the tests plug in a fake, so the core tests run in under a second without the internet.
- **Each Instagram post is read once.** OmniSave reads the post, saves its photos itself and hands its
  videos back to yt-dlp to download from what was already read, so the site is asked only once.
- **The window never freezes.** Each download is a `QRunnable` on a thread pool. Progress comes back
  through Qt signals (throttled to ~8 updates/s), so widgets are only touched on the UI thread.

```
src/omnisave/
├── core/            # pure Python, no Qt — usable from scripts too
│   ├── downloader.py   # probe() / download(): the heart of the app
│   ├── engine.py       # seam to yt-dlp
│   ├── session.py      # Instagram sign-in session, encrypted on disk
│   ├── platforms.py    # which site is this link from?
│   ├── history.py      # SQLite store
│   ├── settings.py     # JSON settings
│   └── models.py       # dataclasses: MediaInfo, Progress, Quality…
└── ui/              # PySide6 window, pages, cards, theme, icons, Instagram sign-in window
tests/               # pytest, runs offline (test_live.py checks the real sites on request)
```

## Tests

```powershell
.venv\Scripts\python -m pytest            # offline
.venv\Scripts\python -m ruff check .      # lint
$env:OMNISAVE_LIVE = "1"                  # against the real sites (needs the internet)
.venv\Scripts\python -m pytest tests/test_live.py
```

## Roadmap

- [ ] Subtitles download and burn-in
- [ ] Trim a clip before saving
- [ ] Light theme
- [ ] Batch import from a text file of links

## Legal

OmniSave is for saving content **you own or have permission to download** (your own uploads,
Creative Commons, public-domain media). Respect each platform's terms and creators' rights.

## License

MIT — see [LICENSE](LICENSE). Built on the excellent [yt-dlp](https://github.com/yt-dlp/yt-dlp).
