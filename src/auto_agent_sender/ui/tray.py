from __future__ import annotations

from typing import Callable

from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon, QWidget

from .theme import build_app_icon


class AppTrayIcon(QSystemTrayIcon):
    """System tray controller with show/hide, scheduler toggle, exit, and notifications."""

    def __init__(
        self,
        parent: QWidget,
        on_show: Callable[[], None],
        on_toggle_pause: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        super().__init__(build_app_icon(), parent)
        self._on_show = on_show
        self._on_toggle_pause = on_toggle_pause
        self._on_quit = on_quit

        self.setToolTip("Auto Agent Sender - 本地定时发送助手")

        menu = QMenu(parent)
        self.act_show = QAction("显示主界面", menu)
        self.act_show.triggered.connect(self._on_show)
        menu.addAction(self.act_show)

        self.act_pause = QAction("暂停调度", menu)
        self.act_pause.triggered.connect(self._on_toggle_pause)
        menu.addAction(self.act_pause)

        menu.addSeparator()

        self.act_quit = QAction("退出程序", menu)
        self.act_quit.triggered.connect(self._on_quit)
        menu.addAction(self.act_quit)

        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._on_show()

    def set_paused_state(self, paused: bool) -> None:
        self.act_pause.setText("恢复调度" if paused else "暂停调度")

    def notify(self, title: str, message: str, is_error: bool = False) -> None:
        icon = (
            QSystemTrayIcon.MessageIcon.Warning
            if is_error
            else QSystemTrayIcon.MessageIcon.Information
        )
        self.showMessage(title, message, icon, 6000)
