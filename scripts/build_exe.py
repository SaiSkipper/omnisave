"""Build dist/OmniSave/OmniSave.exe with PyInstaller.   python scripts/build_exe.py"""

import sys
from pathlib import Path

import PyInstaller.__main__

ROOT = Path(__file__).resolve().parents[1]
entry = ROOT / "build" / "launcher.py"
entry.parent.mkdir(exist_ok=True)
entry.write_text("from omnisave.app import main\nraise SystemExit(main())\n", encoding="utf-8")

PyInstaller.__main__.run([
    str(entry),
    "--name", "OmniSave",
    "--windowed",
    "--noconfirm",
    "--paths", str(ROOT / "src"),
    "--collect-submodules", "yt_dlp",
    "--exclude-module", "tkinter",
    "--distpath", str(ROOT / "dist"),
    "--workpath", str(ROOT / "build" / "pyinstaller"),
    "--specpath", str(ROOT / "build"),
    *sys.argv[1:],
])
