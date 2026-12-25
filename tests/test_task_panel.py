# tests/test_task_panel.py
from unittest.mock import patch

from PySide6 import QtWidgets

from src.core import device_actions as da
from src.core.device_actions import PhoneTask
from src.core.scrcpy_manager import AppInfo
from tests.test_layout_and_visibility import make_window, qapp  # noqa: F401  (fixtures)
from tests.test_phone_menu import wait_for

ANDROID_12 = """
  * Recent #0: Task{df #294 type=standard A=10347:com.game U=0 visible=true mode=fullscreen translucent=false sz=1}
    intent={act=android.intent.action.MAIN cat=[android.intent.category.LAUNCHER] flg=0x10200000 cmp=com.game/com.x.Main}
  * Recent #1: Task{1c #292 type=home A=10144:com.launcher U=0 rootTaskId=1 visible=false sz=1}
    intent={cat=[android.intent.category.HOME] flg=0x10000100 cmp=com.launcher/.Home}
  * Recent #2: Task{2c #300 type=standard A=1:com.hidden U=0 visible=false sz=1}
    intent={flg=0x10800000 cmp=com.hidden/.A}
  * Recent #3: Task{3c #290 type=standard A=1:x.y U=0 visible=false sz=0}
    intent={flg=0x10200000 cmp=com.zing.zalo/.Main}
"""
ANDROID_10 = """
  * Recent #0: TaskRecord{a1 #57 A=com.android.chrome U=0 StackId=21 sz=1}
    intent={flg=0x10200000 cmp=com.android.chrome/com.google.android.apps.chrome.Main}
  * Recent #1: TaskRecord{a2 #50 A=launcher U=0 StackId=0 sz=1}
    intent={flg=0x10000100 cmp=com.launcher/.Home}
  * Recent #2: TaskRecord{a3 #40 A=.task U=0 StackId=-1 sz=0}
    intent={flg=0x10200000 cmp=com.old/.Main}
"""
GAME, ZALO = PhoneTask(294, 294, "com.game", True), PhoneTask(290, 290, "com.zing.zalo", False)


def test_parse_tasks_across_android_versions():
    assert da.parse_tasks(ANDROID_12, "com.launcher") == [GAME, ZALO]
    assert da.parse_tasks(ANDROID_10, "com.launcher") == [
        PhoneTask(57, 21, "com.android.chrome", False), PhoneTask(40, None, "com.old", False)]


def test_close_task_force_stops_only_when_needed():
    act = da.DeviceActions("adb", "S1")
    with patch.object(act, "_shell", return_value="") as sh, patch.object(act, "list_tasks", return_value=[ZALO]):
        act.close_task(GAME)
        assert [c[0] for c in sh.call_args_list] == [("am", "stack", "remove", "294")]
    with patch.object(act, "_shell", return_value="") as sh, patch.object(da.time, "sleep"), \
            patch.object(act, "list_tasks", side_effect=[[GAME]] * 4 + [[]]):
        act.close_task(GAME)
        assert ("am", "force-stop", "com.game") in [c[0] for c in sh.call_args_list]


def open_panel(win, qapp, state):
    p = [patch.object(da.DeviceActions, "list_tasks", lambda self: list(state)),
         patch.object(da.DeviceActions, "close_task", lambda self, t: state.remove(t)),
         patch.object(win.scrcpy_manager, "list_apps", return_value=[AppInfo("Zalo", "com.zing.zalo", False)])]
    for x in p:
        x.start()
    panel = win.show_task_panel("a1")
    wait_for(qapp, lambda: panel.items and panel.names)
    return panel, p


def rows(panel, name="taskName"):
    return [b for b in panel.rows.findChildren(QtWidgets.QPushButton, name) if not b.parentWidget().isHidden()]


def test_panel_lists_switches_and_closes(make_window, qapp):
    win = make_window(["a1"])
    state = [GAME, ZALO]
    panel, patches = open_panel(win, qapp, state)
    try:
        wait_for(qapp, lambda: [b.text() for b in rows(panel)] == ["com.game   (đang mở)", "Zalo"])
        rows(panel, "taskClose")[0].click()
        wait_for(qapp, lambda: panel.items == [ZALO])
        wait_for(qapp, lambda: [b.text() for b in rows(panel)] == ["Zalo"])
        with patch.object(da.DeviceActions, "launch_app", autospec=True) as launch:
            rows(panel)[0].click()
            wait_for(qapp, lambda: launch.called)
            assert launch.call_args[0][1] == "com.zing.zalo"
    finally:
        for x in patches:
            x.stop()


def test_close_all_needs_second_click(make_window, qapp):
    win = make_window(["a1"])
    state = [GAME, ZALO]
    panel, patches = open_panel(win, qapp, state)
    try:
        panel.btn_close_all.click()
        qapp.processEvents()
        assert len(state) == 2
        panel.btn_close_all.click()
        wait_for(qapp, lambda: panel.items == [])
        assert state == [] and not panel.lbl_state.isHidden()
        panel.close()
    finally:
        for x in patches:
            x.stop()
