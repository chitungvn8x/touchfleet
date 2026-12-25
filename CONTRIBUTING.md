# Contributing

Bug reports, fixes and translations are welcome, in English or Vietnamese.

## Set up

```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

Tests need Windows but no phone. Some of them briefly open windows. To try the app without sending anything to your phones, run `start.bat --mock`.

## Where things are

| Path | What it does |
| --- | --- |
| `src/core/device_manager.py` | Finds phones on all local adb servers, reads screen size and touchscreen |
| `src/core/scrcpy_manager.py` | Starts scrcpy and docks its window into the app |
| `src/core/input_capture.py` | Mouse and keyboard hooks, finger touches on the Master |
| `src/core/touch_decoder.py` | Turns `getevent` output into gestures |
| `src/core/gesture_normalizer.py` | Maps coordinates between screens |
| `src/core/input_dispatcher.py` | Sends input to the right phones |
| `src/core/device_actions.py` | One-off commands: apps, files, install, reboot |
| `src/ui/phone_layout.py` | Pure geometry of the side-by-side layout |
| `src/ui/main_window.py` | The window; `device_card.py` is one phone in it |

## Things that are easy to break

- **Do not dock the scrcpy window before it is visible.** It appears with the first video frame, and reparenting it earlier crashes scrcpy.
- **Never block the GUI thread.** The mouse and keyboard hooks run on it, so a slow call makes the whole PC's mouse lag. Use `TaskRunner` for adb commands.
- **Never send the Master's own finger touches back to it**, or it loops.

## Pull requests

Keep each one to a single topic, add a test when you change behaviour, and say which phones you tried it on. Do not include real serial numbers, IP addresses or screenshots with personal data.

## Releasing

Update `__version__` in `src/__init__.py` and `CHANGELOG.md`, then push a tag such as `v1.0.0`. GitHub Actions builds the ZIP and creates a draft release to review and publish.
