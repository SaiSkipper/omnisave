"""User settings, saved as JSON in the user's app-data folder."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .models import Quality

APP_NAME = "OmniSave"
BROWSERS = ("", "firefox", "edge", "chrome", "brave", "opera")
# On Windows yt-dlp can't read these browsers' logins: they lock the cookie file while
# running and use an encryption yt-dlp can't open (yt-dlp issue #10927).
CHROMIUM_BROWSERS = ("edge", "chrome", "brave", "opera")


def usable_browsers() -> tuple[str, ...]:
    """Browsers whose login OmniSave can actually use on this system."""
    if sys.platform == "win32":
        return tuple(b for b in BROWSERS if b not in CHROMIUM_BROWSERS)
    return BROWSERS


def app_data_dir() -> Path:
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP_NAME


def _downloads_folder() -> Path:
    """The user's Downloads folder, also when they have moved it to another drive."""
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
                value, _ = winreg.QueryValueEx(key, "{374DE290-123F-4565-9164-39C4925E467B}")
            folder = Path(os.path.expandvars(value))
            if folder.is_absolute() and "%" not in str(folder):
                return folder
        except (OSError, TypeError):
            pass
    return Path.home() / "Downloads"


def default_download_dir() -> Path:
    return _downloads_folder() / APP_NAME


@dataclass
class Settings:
    download_dir: str = str(default_download_dir())
    quality: str = Quality.BEST.name
    cookies_browser: str = ""  # "", "firefox", "edge", "chrome", "brave", "opera"
    max_parallel: int = 2
    watch_clipboard: bool = True

    @property
    def quality_enum(self) -> Quality:
        return Quality[self.quality] if self.quality in Quality.__members__ else Quality.BEST

    @classmethod
    def load(cls, path: Path) -> Settings:
        """Read settings; missing, broken or unknown keys fall back to defaults."""
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        defaults = cls()
        settings = cls()
        # Keep a value only if it has the same type as the default, so a hand-edited
        # or damaged file can't crash the app or slip odd values into yt-dlp.
        for f in fields(cls):
            value = data.get(f.name)
            if type(value) is type(getattr(defaults, f.name)):
                setattr(settings, f.name, value)
        settings.max_parallel = max(1, min(settings.max_parallel, 6))
        if settings.cookies_browser not in usable_browsers():
            settings.cookies_browser = ""
        return settings

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")  # written aside first, so a crash can't leave half a file
        temp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        os.replace(temp, path)
