"""操作界面的窗口，照旧版的样子：左边一框一框的按钮，右边黑底绿字的日志。做事的函数都在 panel.py。"""
import os
import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import (
    QApplication, QFileDialog, QGroupBox, QHBoxLayout, QLabel, QPushButton, QRadioButton, QTextEdit, QVBoxLayout, QWidget,
)

from pilot.base import config
from pilot.base.game_log import GameLog
from pilot.run import panel

PER_ROW = 4
MAP_STYLE = "font-size: 18px; font-weight: bold; padding: 6px 10px; color: %s; border: 1px solid #888; border-radius: 6px;"
LOG_STYLE = "background-color:#1e1e1e; color:#00ff00; font-family:Consolas; font-size:13px;"


class Panel(QWidget):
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
        whole.addWidget(self.log_box, 3)

        self.pick("main")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)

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
        row.addWidget(self._button("🛑 马上停", lambda: panel.stop(self.inst, False)))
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
        panel.tidy(self.inst)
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
        self.timer.stop()
        self.game_log.stop()
        super().closeEvent(event)


def show() -> None:
    app = QApplication(sys.argv)
    window = Panel()
    window.show()
    QTimer.singleShot(0, window.locate_if_lost)
    app.exec()
