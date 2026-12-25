# Third-party software

TouchFleet's own code is under the [MIT License](LICENSE). It ships with, or depends on, the software below, which keeps its own license.

## Bundled in `third_party/scrcpy`

Taken from the official [scrcpy](https://github.com/Genymobile/scrcpy) 5.0.1 Windows 64-bit release. The binaries are not modified; two helper scripts from the release (`open_a_terminal_here.bat`, `scrcpy-noconsole.vbs`) are left out.

| Component | Files | License |
| --- | --- | --- |
| scrcpy | `scrcpy.exe`, `scrcpy-server`, `*.png` | Apache-2.0 ([text](third_party/scrcpy/LICENSE.txt)) |
| Android Debug Bridge | `adb.exe`, `AdbWin*.dll` | Apache-2.0 (Android Open Source Project) |
| FFmpeg | `avcodec`, `avformat`, `avutil`, `swresample` DLLs | LGPL-2.1-or-later, source at <https://ffmpeg.org> |
| SDL | `SDL3.dll` | zlib, source at <https://github.com/libsdl-org/SDL> |
| libusb | `libusb-1.0.dll` | LGPL-2.1-or-later, source at <https://github.com/libusb/libusb> |

## Included in the packaged EXE

| Component | License |
| --- | --- |
| [Qt for Python (PySide6)](https://doc.qt.io/qtforpython/) and Qt | LGPL-3.0 |
| [Python](https://www.python.org) | PSF License |
| [PyInstaller](https://pyinstaller.org) bootloader | GPL-2.0 with an exception that allows distributing the built app under any license |

The LGPL libraries are separate DLL files, so you can replace them with your own builds.

TouchFleet is not affiliated with Genymobile, Google or Samsung. Android is a trademark of Google LLC.
