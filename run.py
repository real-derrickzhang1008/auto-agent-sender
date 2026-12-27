from __future__ import annotations

import ctypes
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from auto_agent_sender.scheduler import TaskScheduler  # noqa: E402
from auto_agent_sender.storage import TaskStorage  # noqa: E402
from auto_agent_sender.ui.main_window import MainWindow  # noqa: E402
from auto_agent_sender.ui.theme import APP_STYLESHEET, build_app_icon, build_light_palette  # noqa: E402

_MUTEX_NAME = "Global\\AutoAgentSenderSingleInstanceMutex"
_ERROR_ALREADY_EXISTS = 183


def _acquire_single_instance_mutex():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
        return None
    return handle


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Auto Agent Sender")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setPalette(build_light_palette())
    app.setStyleSheet(APP_STYLESHEET)
    app.setWindowIcon(build_app_icon())

    mutex_handle = _acquire_single_instance_mutex()
    if mutex_handle is None:
        QMessageBox.warning(
            None,
            "程序已在运行",
            "Auto Agent Sender 已经在运行中，请检查右下角系统托盘图标（避免多开导致重复发送）。",
        )
        return 0

    data_db = ROOT_DIR / "data" / "app.db"
    storage = TaskStorage(data_db)
    scheduler = TaskScheduler(storage=storage)

    window = MainWindow(storage=storage, scheduler=scheduler)
    scheduler.start()
    window.show()

    exit_code = app.exec()
    scheduler.stop()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
