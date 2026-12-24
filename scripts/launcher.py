"""What OmniSave.exe runs: the app, or, with --check FOLDER, a quick try-out of the packed program.

The release workflow runs the check before it publishes, because a packed program can miss a file
that is there when the same code runs from its folder.
"""

import sys
import traceback
from pathlib import Path


def check(folder: Path) -> None:
    import yt_dlp
    from PySide6.QtCore import QEventLoop, Qt, QTimer
    from PySide6.QtWidgets import QApplication

    from omnisave.ui.login_dialog import InstagramLoginDialog
    from omnisave.ui.main_window import MainWindow

    if len(list(yt_dlp.extractor.list_extractor_classes())) < 1000:
        raise RuntimeError("the parts of yt-dlp that read the sites are not packed")
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication([])
    window = MainWindow(folder / "data")
    window.show()
    dialog = InstagramLoginDialog(start_url="data:text/html,ready")  # its small browser has files of its own
    loaded, loop = [], QEventLoop()
    dialog._view.loadFinished.connect(lambda ok: (loaded.append(ok), loop.quit()))
    QTimer.singleShot(60_000, loop.quit)
    loop.exec()
    if loaded != [True]:
        raise RuntimeError(f"the sign-in window did not load a page: {loaded}")
    dialog.close()
    window.close()
    app.processEvents()


def download(folder: Path, urls: list[str]) -> int:
    """Try real downloads with the packed program and write what came of them. Sites change and may block a server."""
    from omnisave.core import Downloader

    lines = []
    for url in urls:
        try:
            files = Downloader().download(url, folder).files
            lines.append(f"saved {url}: " + ", ".join(f"{file.suffix} {file.stat().st_size:,} bytes" for file in files))
        except Exception as error:
            lines.append(f"FAILED {url}: {type(error).__name__}: {error}")
    (folder / "downloads.txt").write_text("\n".join(lines), encoding="utf-8")
    return any(line.startswith("FAILED") for line in lines)


def main() -> int:
    if sys.argv[1:2] == ["--try-download"]:
        folder = Path(sys.argv[2])
        folder.mkdir(parents=True, exist_ok=True)
        return download(folder, sys.argv[3:])
    if sys.argv[1:2] != ["--check"]:
        from omnisave.app import main as start

        return start()
    folder = Path(sys.argv[2])
    folder.mkdir(parents=True, exist_ok=True)
    try:
        check(folder)
    except BaseException:  # a packed window has no console, so the reason goes to a file
        (folder / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        return 1
    (folder / "ok.txt").write_text("ok", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
