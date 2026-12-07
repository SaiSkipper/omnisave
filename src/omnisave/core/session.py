"""The Instagram sign-in session: cookies captured by the in-app sign-in window.

Why OmniSave has its own sign-in: on Windows, yt-dlp can't read the login of
Chrome, Edge, Brave or Opera (they lock their cookie file while running and
encrypt it with a newer scheme yt-dlp can't open — yt-dlp issue #10927).

Security:
- Only cookies for instagram.com are kept; never the password (it goes to Instagram only).
- On disk the session is encrypted with Windows DPAPI, so only this Windows user can read it.
- It is handed to yt-dlp from memory (``io.StringIO``), never as a plain-text file.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

_HEADER = "# Netscape HTTP Cookie File\n# Written by OmniSave. Do not share this file.\n\n"
_INSTAGRAM = "instagram.com"


@dataclass(frozen=True)
class Cookie:
    domain: str
    name: str
    value: str
    path: str = "/"
    secure: bool = True
    expires: int = 0  # unix time; 0 = session cookie

    @property
    def is_instagram(self) -> bool:
        host = self.domain.lstrip(".").lower()
        return host == _INSTAGRAM or host.endswith("." + _INSTAGRAM)


def _clean(text: str) -> str:
    """Tabs and line breaks would corrupt the tab-separated file format."""
    return "".join(ch for ch in text if ch not in "\t\r\n")


def cookies_to_netscape(cookies: Iterable[Cookie]) -> str:
    """The cookies.txt format yt-dlp reads. Only instagram.com cookies are written."""
    lines = [_HEADER]
    for c in cookies:
        if not c.is_instagram or not c.name:
            continue
        domain = _clean(c.domain)
        lines.append("\t".join([
            domain,
            "TRUE" if domain.startswith(".") else "FALSE",
            _clean(c.path) or "/",
            "TRUE" if c.secure else "FALSE",
            str(int(c.expires or 0)),
            _clean(c.name),
            _clean(c.value),
        ]) + "\n")
    return "".join(lines)


def has_instagram_login(text: str | None) -> bool:
    """True when the cookie text holds a non-empty Instagram ``sessionid``."""
    for line in (text or "").splitlines():
        parts = line.split("\t")
        if len(parts) == 7 and not line.startswith("#"):
            host = parts[0].lstrip(".").lower()
            if (host == _INSTAGRAM or host.endswith("." + _INSTAGRAM)) and parts[5] == "sessionid" and parts[6]:
                return True
    return False


# ------------------------------------------------------------------ encryption at rest
class Protector(Protocol):
    def protect(self, data: bytes) -> bytes: ...
    def unprotect(self, data: bytes) -> bytes: ...


class NoProtector:
    """No encryption (used on non-Windows systems, where the file is made owner-only, and in tests)."""

    def protect(self, data: bytes) -> bytes:
        return data

    def unprotect(self, data: bytes) -> bytes:
        return data


class DpapiProtector:
    """Windows Data Protection API: data can only be decrypted by the same Windows user."""

    _ENTROPY = b"OmniSave instagram session v1"

    def protect(self, data: bytes) -> bytes:
        return self._call("CryptProtectData", data)

    def unprotect(self, data: bytes) -> bytes:
        return self._call("CryptUnprotectData", data)

    def _call(self, function: str, data: bytes) -> bytes:
        import ctypes
        from ctypes import wintypes

        class Blob(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        keep_alive = []  # the buffers must outlive the call, so hold references here

        def blob(raw: bytes) -> Blob:
            buffer = ctypes.create_string_buffer(raw, len(raw))
            keep_alive.append(buffer)
            return Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))

        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        source, entropy, out = blob(data), blob(self._ENTROPY), Blob()
        ok = getattr(crypt32, function)(
            ctypes.byref(source), None, ctypes.byref(entropy), None, None, 0x01, ctypes.byref(out)  # 0x01: no UI
        )
        if not ok:
            raise OSError(ctypes.get_last_error(), f"{function} failed")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def default_protector() -> Protector:
    return DpapiProtector() if sys.platform == "win32" else NoProtector()


class SessionStore:
    """``save`` the session after signing in, ``load`` it for downloads, ``clear`` it to sign out."""

    def __init__(self, path: Path | str, protector: Protector | None = None) -> None:
        self._path = Path(path)
        self._protector = protector or default_protector()

    def load(self) -> str | None:
        """The saved cookie text, or None when signed out or the file can't be read."""
        try:
            text = self._protector.unprotect(self._path.read_bytes()).decode("utf-8")
        except (OSError, UnicodeDecodeError, ValueError):
            return None
        return text if has_instagram_login(text) else None

    def save(self, cookies_text: str) -> None:
        if not has_instagram_login(cookies_text):
            raise ValueError("No Instagram sign-in found in these cookies")
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_bytes(self._protector.protect(cookies_text.encode("utf-8")))
        if sys.platform != "win32":
            os.chmod(tmp, 0o600)
        os.replace(tmp, self._path)

    def clear(self) -> None:
        self._path.unlink(missing_ok=True)
