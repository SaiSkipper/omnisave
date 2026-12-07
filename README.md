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

- **Four platforms, one box** — YouTube (videos, Shorts, playlists), Instagram (posts, reels, carousels),
  TikTok and Pinterest. The site is detected as you type.
- **Formats** — best quality, 1080p, 720p, or **MP3** audio with tags.
- **Parallel queue** — several downloads at once, live speed / ETA, cancel and retry.
- **Thumbnails and titles** before the download starts.
- **Clipboard pickup** — copy a link anywhere, switch to OmniSave, press Enter. Drag-and-drop works too.
- **History** with search, "show in folder" and "download again", stored in SQLite.
- **Login-only posts** — can reuse your browser's login (cookies stay on your computer).
- **Helpful errors** — "This post needs you to be logged in…" instead of a stack trace.

| History | Settings |
|---|---|
| ![History](docs/history.png) | ![Settings](docs/settings.png) |

## Run it

You need **Python 3.10+** and **FFmpeg** (for HD video and MP3).

```bash
winget install ffmpeg            # Windows; use brew/apt on macOS/Linux
git clone https://github.com/SaiSkipper/omnisave.git
cd omnisave
python -m venv .venv
.venv\Scripts\activate           # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
python -m omnisave
```

Build a standalone `OmniSave.exe` (no Python needed on the target PC):

```bash
python scripts/build_exe.py      # result: dist/OmniSave/OmniSave.exe
```

Tagged releases (`v*`) are built automatically by GitHub Actions and attached to the release.

## How it works

```mermaid
flowchart LR
    UI["Qt window<br/>(ui/)"] -- "probe(url)<br/>download(url, folder, quality)" --> D["Downloader<br/>(core/downloader.py)"]
    D -- "extract_info(url, options)" --> E{{"Engine seam"}}
    E --> Y["YtDlpEngine<br/>(real sites)"]
    E -.-> F["FakeEngine<br/>(tests)"]
    UI --> H[("History<br/>SQLite")]
    UI --> S[("Settings<br/>JSON")]
```

- **`core/` knows nothing about the UI.** The window talks to one class, `Downloader`, through two calls:
  `probe()` and `download()`. Format strings, playlist folders, progress maths, cancelling and turning
  cryptic errors into readable ones all live behind those two calls.
- **The network sits behind a seam.** `Downloader` only calls `Engine.extract_info()`. The app plugs in
  yt-dlp; the tests plug in a fake, so all 26 tests run in under a second without the internet.
- **The window never freezes.** Each download is a `QRunnable` on a thread pool. Progress comes back
  through Qt signals (throttled to ~8 updates/s), so widgets are only touched on the UI thread.

```
src/omnisave/
├── core/            # pure Python, no Qt — usable from scripts too
│   ├── downloader.py   # probe() / download(): the heart of the app
│   ├── engine.py       # seam to yt-dlp
│   ├── platforms.py    # which site is this link from?
│   ├── history.py      # SQLite store
│   ├── settings.py     # JSON settings
│   └── models.py       # dataclasses: MediaInfo, Progress, Quality…
└── ui/              # PySide6 window, pages, cards, theme, icons
tests/               # pytest, runs offline
```

## Tests

```bash
pytest          # 26 tests, offline
ruff check .    # lint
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
