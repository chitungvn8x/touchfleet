# src/main.py
import os
import sys
import shutil

# Ensure project root is always first in sys.path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import argparse
import ctypes

from PySide6 import QtGui, QtWidgets

from src import APP_NAME, __version__
from src.ui.main_window import MainWindow

def get_base_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def get_icon_path() -> str:
    # PyInstaller unpacks bundled data to sys._MEIPASS
    return os.path.join(getattr(sys, "_MEIPASS", PROJECT_ROOT), "assets", "icon.ico")

def get_default_scrcpy() -> str:
    base = get_base_dir()
    candidates = [
        os.path.join(base, "third_party", "scrcpy", "scrcpy.exe"),
        os.path.join(base, "_internal", "third_party", "scrcpy", "scrcpy.exe")
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return candidates[0]

def get_default_adb() -> str:
    env_adb = os.environ.get("ADB")
    if env_adb and os.path.exists(env_adb):
        return env_adb
    base = get_base_dir()
    candidates = [
        os.path.join(base, "third_party", "scrcpy", "adb.exe"),
        os.path.join(base, "_internal", "third_party", "scrcpy", "adb.exe")
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    path_adb = shutil.which("adb")
    if path_adb:
        return path_adb
    return candidates[0]

def parse_args():
    parser = argparse.ArgumentParser(prog=APP_NAME, description="Mirror and control many Android phones at once")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    parser.add_argument("--adb", default=get_default_adb(), help="Path to adb.exe")
    parser.add_argument("--scrcpy", default=get_default_scrcpy(), help="Path to scrcpy.exe")
    parser.add_argument("--mock", action="store_true", help="Show phones but send no taps, keys or menu commands to them")
    return parser.parse_args()

def main():
    args = parse_args()

    # Own taskbar entry and icon, also when started through python.exe
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_NAME)

    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QtGui.QIcon(get_icon_path()))

    window = MainWindow(
        adb_path=args.adb,
        scrcpy_path=args.scrcpy,
        mock_mode=args.mock
    )
    window.show()

    sys.exit(app.exec())

if __name__ == "__main__":
    main()
