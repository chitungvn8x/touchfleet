<p align="center"><img src="assets/icon.png" width="112" alt="TouchFleet icon"></p>
<h1 align="center">TouchFleet</h1>
<p align="center">See and control all your Android phones side by side in one Windows window.<br>
<a href="README.vi.md">Tiếng Việt</a></p>

![TouchFleet showing four phones, one of them magnified](docs/screenshot.png)

*Phone screens in this picture are placeholders.*

> The app's interface is currently in Vietnamese only. Translations are welcome.

## Features

- **Live view** of every phone connected over USB, over Wi-Fi, or running in an emulator, powered by [scrcpy](https://github.com/Genymobile/scrcpy).
- **Touch sync**: pick one *Master* and any number of *Slaves*. What you tap, swipe or type on the Master is repeated on the Slaves, scaled to each screen. It works with the PC mouse and with your finger on the Master phone itself.
- **Automatic layout**: phones always sit side by side and the window hugs them. Drag a border and everything scales. The enlarge button makes one phone 30% bigger without covering the others.
- **Arrange phones**: drag a phone by its name onto another one to swap them. The order is remembered.
- **Zoom the content**: the magnifier + and − buttons pinch the phone screen with two fingers.
- **View only**: the eye button blocks everything the PC sends to a phone until you unlock it.
- **Show or hide** any phone, or filter by USB, Wi-Fi and emulator.
- **Right-click menu** on each phone: switch or close apps, recent apps, install APK, import and export files, rename, open settings, reboot, or pause its view to save PC resources.

## Requirements

- Windows 10 or 11, 64-bit
- Android phones with **USB debugging** turned on

No root, and no app to install on the phones.

## Get started

### 1. Prepare each phone

1. Open **Settings → About phone** and tap **Build number** seven times.
2. In **Developer options**, turn on **USB debugging**.
3. Plug the phone in and accept the "Allow USB debugging?" prompt.

Xiaomi, Redmi and POCO phones also need **USB debugging (Security settings)**, otherwise taps are ignored.

### 2. Run TouchFleet

**With the packaged app:** download the ZIP from [Releases](../../releases), extract it, and run `TouchFleet.exe`. The EXE is not code-signed, so Windows SmartScreen may warn you the first time.

**From source:** install [Python 3.10+](https://www.python.org/downloads/) (tick *Add Python to PATH*), then:

```bat
git clone https://github.com/chitungvn8x/touchfleet.git
cd touchfleet
start.bat
```

The first run creates a virtual environment and installs what it needs. scrcpy and adb are included.

### 3. Sync several phones

1. Click **Master** on the phone you want to control.
2. Click **Slave** on each phone that should follow.
3. Click **SYNC** in the toolbar.

Clicking on a Slave always controls only that phone, even while sync is on.

### Phones over Wi-Fi

Plug the phone in once and run the following, then unplug it:

```bat
third_party\scrcpy\adb.exe tcpip 5555
third_party\scrcpy\adb.exe connect PHONE_IP:5555
```

In the packaged app, `adb.exe` is in `_internal\third_party\scrcpy`. After that TouchFleet remembers the phone and connects it again by itself, also after the PC restarts (**Phone** menu > **Tự nối lại phone Wi-Fi**). Most phones need the cable again after the phone itself reboots, and `connect` again if the phone's IP address changes.

## Good to know

- **Sync repeats positions, not intentions.** If a Slave shows a different screen, the tap lands on whatever is there.
- A gesture is sent when you release the mouse button, so dragging is not live.
- The keyboard sends plain ASCII characters only. Accented text is not supported.
- Hidden or paused phones still follow the Master if they are Slaves.
- Split packages (`.apks`, `.xapk`) cannot be installed.
- Imported files go to the phone's `Download` folder. Nothing is overwritten.

## Privacy and safety

- TouchFleet talks only to your phones through adb. It has no account, no telemetry, and no update check.
- It uses system-wide mouse and keyboard hooks, because the video belongs to a separate scrcpy window. Clicks count only on a phone in the TouchFleet window, and keys only while TouchFleet is the active window. The code is in [`input_capture.py`](src/core/input_capture.py).
- Because of those hooks, some antivirus tools may flag the app. You can build it yourself from source.
- Phone names are saved in `%APPDATA%\TouchFleet`. An optional click log exists for tool developers and is **off** by default, see [`input_event_log.py`](src/core/input_event_log.py).
- USB debugging gives a computer full control of the phone. Accept the prompt only on computers you trust.

Use TouchFleet on devices you own or are allowed to control. Some apps and games forbid automated or mirrored input, so check their rules.

## Troubleshooting

| Problem | Try this |
| --- | --- |
| Phone not listed | Run `adb devices`. If it says `unauthorized`, accept the prompt on the phone. If it is missing, change the cable or install the maker's USB driver. |
| Video works, taps do nothing | On Xiaomi, turn on *USB debugging (Security settings)*. |
| A phone stays on `STARTING...` | Unlock the phone. If it does not recover, attach `%TEMP%\TouchFleet\logs\scrcpy_<serial>.log` to an issue. |
| Finger touches on the Master are not synced | Some phones do not expose their touchscreen to adb. Use the PC mouse. |

Phone serial numbers appear in logs. Remove them before posting publicly.

## Development

```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
build.bat
```

`build.bat` creates `dist\TouchFleet\TouchFleet.exe`. See [CONTRIBUTING.md](CONTRIBUTING.md) for how the code is organised.

## License

[MIT](LICENSE). Bundled software keeps its own license, see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
