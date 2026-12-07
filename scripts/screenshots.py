"""Make the README screenshots: runs real downloads into a temp folder and grabs each page.

    python scripts/screenshots.py            (uses QT_QPA_PLATFORM=offscreen, nothing pops up)
"""

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")  # the offscreen backend doesn't find fonts itself
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from omnisave.core import Quality, Settings  # noqa: E402
from omnisave.ui import theme  # noqa: E402
from omnisave.ui.main_window import MainWindow  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "docs"
OUT.mkdir(exist_ok=True)

QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)  # as in the app (Instagram sign-in)
app = QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(theme.STYLE_SHEET)
data = Path(tempfile.mkdtemp())
Settings(download_dir=str(data / "Downloads"), max_parallel=3).save(data / "settings.json")
win = MainWindow(data_dir=data)
win.resize(1240, 780)
win.show()

downloads = [
    ("https://www.pinterest.com/pin/664281013778109217/", Quality.BEST),
    ("https://www.youtube.com/watch?v=jNQXAC9IVRw", Quality.AUDIO_MP3),
    ("https://www.instagram.com/reel/DggJ6HXJodo/", Quality.BEST),
    ("https://www.youtube.com/watch?v=aqz-KE-bpKQ", Quality.P1080),
]
for url, q in downloads:
    win.start_download(url, q)

start = time.monotonic()
shot_mid = False


def tick() -> None:
    global shot_mid
    app.processEvents()
    cards = win.downloads.cards()
    elapsed = time.monotonic() - start
    if not shot_mid and any(c.state == "downloading" and c.bar.maximum() > 0 and c.bar.value() > 150 for c in cards):
        win.grab().save(str(OUT / "downloads-progress.png"))
        shot_mid = True
    # The big 1080p video keeps going; stop once the others finished (or after 3 minutes).
    others_done = all(not c.is_active for c in cards[1:])
    if others_done and (shot_mid or elapsed > 60) or elapsed > 180:
        win.downloads.set_url("https://www.tiktok.com/@scout2015/video/6718335390845095173")
        win.toast._timer.stop()
        win.toast.hide()
        app.processEvents()
        win.grab().save(str(OUT / "downloads.png"))
        win._go_to(1)
        win.grab().save(str(OUT / "history.png"))
        win._go_to(2)
        # Show the usual folder, not this temp folder (it would put the user's name in the README).
        win.settings_page.folder_label.setText(r"C:\Users\you\Downloads\OmniSave")
        win.grab().save(str(OUT / "settings.png"))
        for c in cards:
            print(c.state, c.title.text()[:50], c.status.text())
        win.close()
        app.quit()


timer = QTimer(interval=200, timeout=tick)
timer.start()
app.exec()
