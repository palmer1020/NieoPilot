"""操作界面的窗口，照旧版的样子：左边一框一框的按钮，右边黑底绿字的日志。做事的函数都在 panel.py。"""
import os
import sys
import threading
import time

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QFileDialog, QGroupBox, QHBoxLayout, QLabel, QPushButton, QRadioButton, QTextEdit, QVBoxLayout, QWidget,
)

from pilot.base import config, hotkey
from pilot.base.capture import FastGrab
from pilot.base.game_log import GameLog
from pilot.base.window import GameWindow
from pilot.run import panel

PER_ROW = 4
PREVIEW_W, PREVIEW_H, PREVIEW_S = 480, 280, 0.5
LAYOUT_MS = 5000
MAP_STYLE = "font-size: 18px; font-weight: bold; padding: 6px 10px; color: %s; border: 1px solid #888; border-radius: 6px;"
LOG_STYLE = "background-color:#1e1e1e; color:#00ff00; font-family:Consolas; font-size:13px;"


class Panel(QWidget):
    frame = pyqtSignal(object)      # 实时画面，None 是没有画面

    def __init__(self):
        super().__init__()
        self.inst, self.shown = "main", None
        # 刚打开时不显示上次留下的日志，正在跑的照常显示
        self.cleared = {inst: ("", 0) if panel.busy(inst) else self._log_end(inst) for inst in panel.NAMES}
        self.modes = []                 # [(按钮, panel.json 里那一项)]
        self.game_log = None
        self.resize(1000, 700)

        left = QVBoxLayout()
        self.lbl_map = QLabel()
        left.addWidget(self.lbl_map)
        for title, items in panel.groups():
            left.addWidget(self._group(title, items))
        left.addLayout(self._bottom_row())
        self.lbl_said = QLabel()
        self.lbl_said.setWordWrap(True)
        left.addWidget(self.lbl_said)
        left.addStretch()

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setStyleSheet(LOG_STYLE)

        whole = QHBoxLayout(self)
        whole.addLayout(left, 2)
        right = QVBoxLayout()
        right.addWidget(self.log_box, 1)
        right.addWidget(self._preview(), 0, Qt.AlignmentFlag.AlignRight)
        whole.addLayout(right, 3)

        self.pick("main")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)
        self.closing = False
        if sys.platform == "win32":
            self.layout_timer = QTimer(self)
            self.layout_timer.timeout.connect(self._guard_layout)
            self.layout_timer.start(LAYOUT_MS)
            threading.Thread(target=self._preview_loop, daemon=True).start()

    def _guard_layout(self) -> None:
        """每 5 秒看一次：界面和游戏不在自己那块屏上最大化，就放回去。"""
        try:
            done = panel.layout(int(self.winId()))
        except Exception as e:
            done = [f"布局检查失败：{e}"]
        if done:
            self.lbl_said.setText("；".join(done))

    def _preview(self) -> QGroupBox:
        box = QGroupBox("游戏画布（实时）")
        rows = QVBoxLayout(box)
        rows.setContentsMargins(4, 4, 4, 4)
        self.lbl_canvas = QLabel("未找到游戏画布")
        self.lbl_canvas.setFixedSize(PREVIEW_W, PREVIEW_H)
        self.lbl_canvas.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_canvas.setStyleSheet("background: #111; color: #888;")
        self.chk_canvas = QCheckBox("显示实时画面")
        self.chk_canvas.setChecked(True)
        rows.addWidget(self.lbl_canvas)
        rows.addWidget(self.chk_canvas)
        self.frame.connect(self._show_frame)
        return box

    def _show_frame(self, a) -> None:
        if a is None:
            self.lbl_canvas.setText("未找到游戏画布")
            return
        a = a.astype("uint8").copy()
        h, w = a.shape[:2]
        image = QImage(a.data, w, h, w * 3, QImage.Format.Format_RGB888)
        self.lbl_canvas.setPixmap(QPixmap.fromImage(image).scaled(
            PREVIEW_W, PREVIEW_H, transformMode=Qt.TransformationMode.SmoothTransformation))

    def _preview_loop(self) -> None:
        import win32gui

        window = GameWindow()
        capture = FastGrab(window)
        while not self.closing:
            time.sleep(PREVIEW_S)
            try:
                if self.closing or not self.chk_canvas.isChecked() or self.isMinimized():
                    continue
                window.hwnd = panel.game_hwnd(self.inst)
                if not window.hwnd:
                    self.frame.emit(None)
                elif not win32gui.IsIconic(window.hwnd):
                    self.frame.emit(capture.grab())
            except Exception:
                pass        # 游戏正在关或者界面正在关，下一轮再看
        capture.close()

    def _group(self, title: str, items: list) -> QGroupBox:
        box = QGroupBox(title)
        rows = QVBoxLayout(box)
        if title == "基础控制":
            rows.addLayout(self._accounts_row())
        for i in range(0, len(items), PER_ROW):
            row = QHBoxLayout()
            for item in items[i:i + PER_ROW]:
                btn = self._button(item["名"], lambda item=item: panel.start(self.inst, item))
                self.modes.append((btn, item))
                row.addWidget(btn)
            row.addStretch()
            rows.addLayout(row)
        return box

    def _accounts_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(QLabel("账号："))
        for inst, name in panel.NAMES.items():
            r = QRadioButton(name)
            r.setChecked(inst == self.inst)
            r.clicked.connect(lambda _=False, inst=inst: self.pick(inst))
            row.addWidget(r)
        row.addStretch()
        row.addWidget(self._button("📁 定位游戏", self.locate))
        return row

    def _bottom_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(self._button("🛑 马上停（Shift+Esc）", lambda: panel.stop(self.inst, False)))
        row.addWidget(self._button("打完这场停", lambda: panel.stop(self.inst, True)))
        row.addWidget(self._button("删停止文件", lambda: panel.clear_stops(self.inst)))
        row.addWidget(self._button("🗑️ 清空日志", self.clear_log))
        return row

    def _button(self, text: str, do) -> QPushButton:
        """点了就做，做完把那句话显示出来。"""
        def clicked():
            self.lbl_said.setText(do())
            self.refresh()

        btn = QPushButton(text)
        btn.clicked.connect(lambda _=False: clicked())
        return btn

    def pick(self, inst: str) -> None:
        """换号。"""
        if self.game_log:
            self.game_log.stop()
        self.inst = inst
        self.game_log = GameLog(lambda: panel.game_log_path(inst), poll_s=0.5)
        self.game_log.start()
        self.lbl_said.setText("")
        self.refresh()

    def locate(self) -> str:
        """弹出选文件夹的框，选对了就记在本机。选错了说明原因再选，取消就算了。"""
        try:
            at, title = config.nieo_dir(), "选择 nieo 文件夹（里面有 NieoGame）"
        except FileNotFoundError:
            at, title = "", "没找到游戏，请选择 nieo 文件夹（里面有 NieoGame）"
        while True:
            picked = QFileDialog.getExistingDirectory(self, title, at)
            if not picked:
                return f"游戏位置没变：{at}" if at else "还没定位游戏，点「定位游戏」再选"
            try:
                return f"游戏位置已记下：{config.save_nieo_dir(picked)}"
            except FileNotFoundError:
                title = "刚才选的里面没有 NieoGame，请重新选 nieo 文件夹"

    def locate_if_lost(self) -> None:
        """刚打开时找不到游戏，就直接弹框让人选。"""
        try:
            config.nieo_dir()
        except FileNotFoundError:
            self.lbl_said.setText(self.locate())

    def clear_log(self) -> str:
        """只清界面上的，文件不动。"""
        self.cleared[self.inst] = self._log_end(self.inst)
        return "日志已清空"

    @staticmethod
    def _log_end(inst: str) -> tuple:
        path = panel.log_path(inst)
        return path, os.path.getsize(path) if path else 0

    def refresh(self) -> None:
        for inst in panel.NAMES:
            panel.tidy(inst)
        now = panel.busy(self.inst)
        self.setWindowTitle(f"Nieo Pilot - {panel.NAMES[self.inst]} - {now or '空闲'}")
        for btn, item in self.modes:
            btn.setEnabled(not now and self.inst in item.get("号", panel.NAMES))
        self._show_map()
        self._show_log()

    def _show_map(self) -> None:
        on = panel.game_log_path(self.inst)
        where = self.game_log.last_map if on else None
        text = where or ("登录页" if on and self.game_log.at_login else "—")
        self.lbl_map.setText(f"🗺 当前地图：{text}")
        self.lbl_map.setStyleSheet(MAP_STYLE % ("#1a7f37" if where else "#666"))

    def _show_log(self) -> None:
        path, size = self.cleared[self.inst]
        text = panel.log_tail(self.inst, size if path == panel.log_path(self.inst) else 0)
        if text == self.shown:
            return
        self.shown = text
        bar = self.log_box.verticalScrollBar()
        at, follow = bar.value(), bar.value() >= bar.maximum() - 4
        self.log_box.setPlainText(text)
        bar.setValue(bar.maximum() if follow else at)

    def closeEvent(self, event) -> None:
        self.closing = True
        self.timer.stop()
        self.game_log.stop()
        super().closeEvent(event)


def show() -> None:
    app = QApplication(sys.argv)
    window = Panel()
    window.show()
    if sys.platform == "win32":
        threading.Thread(target=hotkey.on_shift_esc, args=(panel.stop_all,), daemon=True).start()
    QTimer.singleShot(0, window.locate_if_lost)
    app.exec()
