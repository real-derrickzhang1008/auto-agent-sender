from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon, QWidget

from .theme import build_app_icon


class AppTrayIcon(QSystemTrayIcon):
    """System tray controller with show/hide, scheduler toggle, cancel shutdown, exit, and notifications."""

    def __init__(
        self,
        parent: QWidget,
        on_show: Callable[[], None],
        on_toggle_pause: Callable[[], None],
        on_quit: Callable[[], None],
        on_cancel_shutdown: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(build_app_icon(), parent)
        self._on_show = on_show
        self._on_toggle_pause = on_toggle_pause
        self._on_quit = on_quit
        self._on_cancel_shutdown = on_cancel_shutdown

        self.setToolTip("Auto Agent Sender - 本地定时发送助手")

        menu = QMenu(parent)
        self.act_show = QAction("显示主界面", menu)
        self.act_show.triggered.connect(self._on_show)
        menu.addAction(self.act_show)

        self.act_pause = QAction("暂停调度", menu)
        self.act_pause.triggered.connect(self._on_toggle_pause)
        menu.addAction(self.act_pause)

        if self._on_cancel_shutdown is not None:
            self.act_cancel_shutdown = QAction("取消待执行关机", menu)
            self.act_cancel_shutdown.triggered.connect(self._on_cancel_shutdown)
            menu.addAction(self.act_cancel_shutdown)
        else:
            self.act_cancel_shutdown = None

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
