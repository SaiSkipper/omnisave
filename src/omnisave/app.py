"""Start the OmniSave desktop app:  python -m omnisave"""

import sys


def main() -> int:
    if sys.platform == "win32":
        # Give the app its own taskbar icon instead of Python's.
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OmniSave.App")
    from .ui.main_window import run

    return run()


if __name__ == "__main__":
    raise SystemExit(main())
