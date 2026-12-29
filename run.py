from __future__ import annotations

import ctypes
from pathlib import Path
import sys


def get_app_base_dir() -> Path:
    """Return persistent directory alongside the executable (frozen) or project root (source)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


ROOT_DIR = get_app_base_dir()
if not getattr(sys, "frozen", False):
    SRC_DIR = ROOT_DIR / "src"
    if str(SRC_DIR) not in sys.path:
        sys.path.insert(0, str(SRC_DIR))

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from auto_agent_sender import __version__  # noqa: E402
from auto_agent_sender.scheduler import TaskScheduler  # noqa: E402
from auto_agent_sender.storage import TaskStorage  # noqa: E402
from auto_agent_sender.ui.main_window import MainWindow  # noqa: E402
from auto_agent_sender.ui.theme import build_app_icon, build_light_palette, get_app_stylesheet  # noqa: E402

_MUTEX_NAME = "Global\\AutoAgentSenderSingleInstanceMutex"
_ERROR_ALREADY_EXISTS = 183


def _acquire_single_instance_mutex():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
        return None
    return handle


def _run_self_test(out_file: str = "") -> int:
    """Verify bundled imports, UIA COM init, Win32 lock check, and adapters without launching GUI."""
    import tempfile
    import uiautomation as auto
    from auto_agent_sender.adapters import list_adapters
    from auto_agent_sender.cli_engine import list_cli_runners
    from auto_agent_sender.win32_utils import is_workstation_locked

    locked, _ = is_workstation_locked()
    adapters = list_adapters()
    adapter_names = [a.agent_type.value for a in adapters]
    win_summary: dict[str, int] = {}
    for a in adapters:
        wins = a.discover_windows()
        win_summary[a.agent_type.value] = len(wins)
    cli_summary: dict[str, bool] = {}
    for r in list_cli_runners():
        cli_summary[r.agent_type.value] = bool(r.find_executable())
    with auto.UIAutomationInitializerInThread():
        root = auto.GetRootControl()
        root_ok = root is not None
    with tempfile.TemporaryDirectory() as td:
        st = TaskStorage(Path(td) / "selftest.db")
        _ = st.list_tasks()
    report = (
        f"SELF_TEST_OK version={__version__} frozen={getattr(sys, 'frozen', False)} "
        f"locked={locked} uia_root={root_ok} adapters={adapter_names} "
        f"windows={win_summary} clis={cli_summary}"
    )
    if out_file:
        Path(out_file).write_text(report, encoding="utf-8")
    print(report)
    return 0


def main() -> int:
    for arg in sys.argv[1:]:
        if arg == "--self-test":
            return _run_self_test()
        if arg.startswith("--self-test="):
            return _run_self_test(arg.split("=", 1)[1])

    app = QApplication(sys.argv)
    app.setApplicationName("Auto Agent Sender")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setPalette(build_light_palette())
    app.setStyleSheet(get_app_stylesheet())
    app.setWindowIcon(build_app_icon())

    mutex_handle = _acquire_single_instance_mutex()
    if mutex_handle is None:
        QMessageBox.warning(
            None,
            "程序已在运行",
            "Auto Agent Sender 已经在运行中，请检查右下角系统托盘图标（避免多开导致重复发送）。",
        )
        return 0

    data_db = get_app_base_dir() / "data" / "app.db"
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
