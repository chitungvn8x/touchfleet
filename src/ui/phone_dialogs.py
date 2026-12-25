# src/ui/phone_dialogs.py
"""Helpers for per-phone actions: background tasks, progress toast, and the phone file picker."""
import posixpath
import threading
from typing import Callable, Dict, List, Optional

from PySide6 import QtCore, QtWidgets

from src.core.device_actions import DeviceActions, PhoneTask
from src.ui import theme


class TaskRunner(QtCore.QObject):
    """Runs blocking functions on a thread and delivers the result back on the GUI thread."""
    _finished = QtCore.Signal(object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.closed = False
        self._finished.connect(self._deliver)

    def run(self, func: Callable, on_done: Callable, on_error: Callable):
        def work():
            try:
                callback, value = on_done, func()
            except Exception as e:
                callback, value = on_error, str(e)
            try:
                if not self.closed:
                    self._finished.emit(callback, value)
            except RuntimeError:
                pass  # window is gone
        threading.Thread(target=work, daemon=True).start()

    def _deliver(self, callback, value):
        if not self.closed:
            callback(value)


class Toast(QtWidgets.QLabel):
    """Small message shown over a phone. A separate window, because the video would cover a normal widget."""
    def __init__(self, parent):
        super().__init__(parent, QtCore.Qt.ToolTip | QtCore.Qt.WindowTransparentForInput)
        self.setAttribute(QtCore.Qt.WA_ShowWithoutActivating)
        self.setObjectName("toast")
        self.setWordWrap(True)
        self.setAlignment(QtCore.Qt.AlignCenter)
        self.anchor: Optional[QtWidgets.QWidget] = None
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_over(self, anchor: QtWidgets.QWidget, text: str, timeout_ms: int = 0):
        self.anchor = anchor
        self.setText(text)
        self._timer.stop()
        if timeout_ms:
            self._timer.start(timeout_ms)
        self.follow()
        self.show()

    def follow(self):
        """Keeps the toast near the bottom of its phone."""
        if not self.anchor:
            return
        w = max(120, self.anchor.width() - 24)
        self.setFixedSize(w, max(32, self.heightForWidth(w)))
        self.move(self.anchor.mapToGlobal(QtCore.QPoint((self.anchor.width() - w) // 2,
                                                        self.anchor.height() - self.height() - 12)))


class TaskPanel(QtWidgets.QFrame):
    """Popup listing the apps open on one phone: click a name to switch to it, × to close it."""
    def __init__(self, actions: DeviceActions, names: Dict[str, str], on_error: Callable, parent=None):
        super().__init__(parent, QtCore.Qt.Popup | QtCore.Qt.FramelessWindowHint)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        self.setObjectName("taskPanel")
        self.actions = actions
        self.names = names
        self.on_error = on_error
        self.items: List[PhoneTask] = []
        self.tasks = TaskRunner(self)

        self.lbl_state = QtWidgets.QLabel("Đang tải…")
        self.lbl_state.setAlignment(QtCore.Qt.AlignCenter)
        self.rows = QtWidgets.QWidget()
        self.rows.setObjectName("taskRows")
        self.rows_layout = QtWidgets.QVBoxLayout(self.rows)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(4)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.rows)

        btn_home = self._button("Trang chủ", "home", lambda: self._go(self.actions.press_home))
        btn_native = self._button("Đa nhiệm trên phone", "tasks", lambda: self._go(self.actions.press_app_switch))
        self.btn_close_all = self._button("Đóng tất cả", "close", self._on_close_all)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(4)
        row.addWidget(btn_home)
        row.addWidget(self.btn_close_all, 1)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        layout.addWidget(self.lbl_state)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(btn_native)
        layout.addLayout(row)
        self.setFixedWidth(280)
        self._render()
        self.lbl_state.setText("Đang tải…")
        self.reload()

    def _button(self, text: str, icon_name: str, on_click: Callable) -> QtWidgets.QPushButton:
        btn = QtWidgets.QPushButton(theme.icon(icon_name), text)
        btn.setFixedHeight(28)
        btn.setFocusPolicy(QtCore.Qt.NoFocus)
        btn.clicked.connect(lambda: on_click())
        return btn

    def closeEvent(self, event):
        self.tasks.closed = True
        super().closeEvent(event)

    def reload(self):
        self.tasks.run(self.actions.list_tasks, self.set_items, self._failed)

    def set_names(self, names: Dict[str, str]):
        self.names = names
        if self.items:
            self._render()

    def set_items(self, items: List[PhoneTask]):
        self.items = items
        self._render()

    def _failed(self, err: str):
        self.close()
        self.on_error(err)

    def _go(self, func: Callable):
        """Runs a command that changes what the phone shows, so the panel is done."""
        # The error still has to reach the user after the panel is gone, hence the parent's runner
        self.parent().tasks.run(func, lambda _: None, self.on_error)
        self.close()

    def _render(self):
        while self.rows_layout.count():
            old = self.rows_layout.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        for task in self.items:
            row = QtWidgets.QWidget()
            line = QtWidgets.QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(4)
            name = self.names.get(task.package, task.package)
            btn = QtWidgets.QPushButton(name.replace("&", "&&") + ("   (đang mở)" if task.visible else ""))
            btn.setObjectName("taskName")
            btn.setToolTip(f"Chuyển sang {name}")
            btn.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
            btn.clicked.connect(lambda _=False, t=task: self._go(lambda: self.actions.launch_app(t.package)))
            close = QtWidgets.QPushButton(theme.icon("close"), "")
            close.setObjectName("taskClose")
            close.setToolTip(f"Đóng {name}")
            close.setFixedWidth(34)
            close.clicked.connect(lambda _=False, t=task: self.close_tasks([t]))
            for b in (btn, close):
                b.setFixedHeight(32)
                b.setFocusPolicy(QtCore.Qt.NoFocus)
            line.addWidget(btn, 1)
            line.addWidget(close)
            self.rows_layout.addWidget(row)
        self.btn_close_all.setText("Đóng tất cả")
        self.btn_close_all.setEnabled(bool(self.items))
        self.lbl_state.setText("Không có ứng dụng nào đang mở")
        self.lbl_state.setVisible(not self.items)
        n = min(8, len(self.items))
        self.scroll.setVisible(n > 0)
        self.scroll.setFixedHeight(max(1, n * 36 - 4))
        self.adjustSize()

    def _on_close_all(self):
        if self.btn_close_all.text() == "Đóng tất cả":  # ask once more, right on the button
            self.btn_close_all.setText("Bấm lần nữa để đóng hết")
        else:
            self.close_tasks(list(self.items))

    def close_tasks(self, targets: List[PhoneTask]):
        self.rows.setEnabled(False)
        self.btn_close_all.setEnabled(False)

        def work():
            errors = []
            for t in targets:
                try:
                    self.actions.close_task(t)
                except Exception as e:
                    errors.append(str(e))
            return self.actions.list_tasks(), errors

        def done(result):
            self.rows.setEnabled(True)
            self.set_items(result[0])
            if result[1]:
                self.close()
                self.on_error("\n".join(result[1]))

        self.tasks.run(work, done, self._failed)


class PhoneFileDialog(QtWidgets.QDialog):
    """Browses the phone's shared storage and picks files or folders to export."""
    ROOT = "/sdcard"

    def __init__(self, actions: DeviceActions, phone_name: str, parent=None):
        super().__init__(parent)
        self.actions = actions
        self.path = self.ROOT
        self._request = 0
        self.tasks = TaskRunner(self)
        self.setWindowTitle(f"Xuất tệp từ {phone_name}")
        self.resize(460, 520)

        self.btn_up = QtWidgets.QPushButton("Lên")
        self.btn_up.setFixedHeight(28)
        self.btn_up.setAutoDefault(False)
        self.btn_up.clicked.connect(lambda: self.open_dir(posixpath.dirname(self.path)))
        self.lbl_path = theme.ElidedLabel()
        top = QtWidgets.QHBoxLayout()
        top.addWidget(self.btn_up)
        top.addWidget(self.lbl_path, 1)

        self.list = QtWidgets.QListWidget()
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.list.itemActivated.connect(self._on_activated)
        self.list.itemSelectionChanged.connect(self._update_button)

        self.btn_export = QtWidgets.QPushButton()
        self.btn_export.setFixedHeight(30)
        self.btn_export.setAutoDefault(False)
        self.btn_export.clicked.connect(self.accept)
        btn_cancel = QtWidgets.QPushButton("Hủy")
        btn_cancel.setFixedHeight(30)
        btn_cancel.setAutoDefault(False)
        btn_cancel.clicked.connect(self.reject)
        bottom = QtWidgets.QHBoxLayout()
        bottom.addStretch()
        bottom.addWidget(btn_cancel)
        bottom.addWidget(self.btn_export)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.list, 1)
        layout.addLayout(bottom)
        self.open_dir(self.ROOT)

    def done(self, result):
        self.tasks.closed = True
        super().done(result)

    def open_dir(self, path: str):
        self._request += 1
        request = self._request
        self.path = path
        self.lbl_path.setText(path.replace(self.ROOT, "Bộ nhớ trong", 1))
        self.btn_up.setEnabled(path != self.ROOT)
        self._show_message("Đang tải…")
        self.tasks.run(lambda: self.actions.list_dir(path),
                       lambda entries: self._fill(request, entries),
                       lambda err: request == self._request and self._show_message(f"Không mở được: {err}"))

    def _show_message(self, text: str):
        self.list.clear()
        item = QtWidgets.QListWidgetItem(text)
        item.setFlags(QtCore.Qt.NoItemFlags)
        self.list.addItem(item)
        self._update_button()

    def _fill(self, request: int, entries: list):
        if request != self._request:
            return  # another folder was opened meanwhile
        if not entries:
            self._show_message("Thư mục trống")
            return
        self.list.clear()
        folder, file = theme.icon("folder", theme.AMBER), theme.icon("file", theme.MUTED)
        for name, is_dir in entries:
            item = QtWidgets.QListWidgetItem(folder if is_dir else file, name)
            item.setData(QtCore.Qt.UserRole, (name, is_dir))
            self.list.addItem(item)
        self._update_button()

    def _on_activated(self, item):
        data = item.data(QtCore.Qt.UserRole)
        if data and data[1]:
            self.open_dir(posixpath.join(self.path, data[0]))

    def _update_button(self):
        n = len(self.selected_paths())
        self.btn_export.setText(f"Xuất {n} mục…" if n else "Xuất…")
        self.btn_export.setEnabled(n > 0)

    def selected_paths(self) -> List[str]:
        return [posixpath.join(self.path, i.data(QtCore.Qt.UserRole)[0])
                for i in self.list.selectedItems() if i.data(QtCore.Qt.UserRole)]
