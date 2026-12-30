from __future__ import annotations

import threading
from typing import Optional

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QCloseEvent, QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..adapters import get_adapter
from ..cli_engine import get_cli_runner
from ..models import (
    AgentType,
    ExecutionLog,
    ExecutionMode,
    ScheduledTask,
    SendResult,
    TaskStatus,
    WindowInfo,
)
from ..scheduler import TaskScheduler
from ..storage import TaskStorage
from ..win32_utils import cancel_system_shutdown, is_workstation_locked
from .task_dialog import TaskDialog, confirm_shutdown_settings
from .theme import build_app_icon
from .tray import AppTrayIcon


class ShutdownCountdownDialog(QDialog):
    """Non-blocking always-on-top alert letting the user abort a pending system shutdown."""

    def __init__(
        self,
        task_name: str,
        delay_seconds: int,
        on_cancelled: Optional[callable] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._remaining = max(1, int(delay_seconds))
        self._on_cancelled = on_cancelled

        self.setWindowTitle("系统即将自动关机")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(18, 18, 18, 18)

        title = QLabel(f"任务「{task_name}」已发送完成")
        title.setStyleSheet("font-size: 15px; font-weight: 700; color: #B45309;")
        layout.addWidget(title)

        self.countdown_label = QLabel()
        self.countdown_label.setWordWrap(True)
        self.countdown_label.setStyleSheet("font-size: 13px; color: #0F172A;")
        layout.addWidget(self.countdown_label)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.btn_cancel = QPushButton("立即取消关机")
        self.btn_cancel.setObjectName("DangerButton")
        self.btn_cancel.clicked.connect(self._cancel_now)
        btn_close = QPushButton("隐藏提示（继续倒计时）")
        btn_close.clicked.connect(self.close)
        btn_row.addWidget(btn_close)
        btn_row.addWidget(self.btn_cancel)
        layout.addLayout(btn_row)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)
        self._update_label()
        self._timer.start(1000)

    def _update_label(self) -> None:
        self.countdown_label.setText(
            f"Windows 已进入关机倒计时：约 {self._remaining} 秒后自动关机。\n"
            "如果当前正在使用电脑，请点击下方「立即取消关机」。"
        )

    def _on_tick(self) -> None:
        self._remaining = max(0, self._remaining - 1)
        self._update_label()
        if self._remaining <= 0:
            self._timer.stop()

    def _cancel_now(self) -> None:
        ok, msg = cancel_system_shutdown()
        if ok:
            self._timer.stop()
            if self._on_cancelled:
                self._on_cancelled()
            QMessageBox.information(self, "已取消关机", msg)
            self.accept()
        else:
            QMessageBox.warning(self, "取消关机失败", f"未能取消关机：{msg}")


class _MainSignals(QObject):
    refresh_all = pyqtSignal()
    task_finished = pyqtSignal(object, object, object)
    diag_windows_ready = pyqtSignal(list, str)
    diag_report_ready = pyqtSignal(str)


class TextDetailDialog(QDialog):
    """Modal dialog displaying complete untruncated task error or execution log details."""

    def __init__(self, title: str, content: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(740, 480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self.viewer = QPlainTextEdit()
        self.viewer.setReadOnly(True)
        self.viewer.setPlainText(content)
        layout.addWidget(self.viewer, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_copy = QPushButton("复制全部内容")
        btn_copy.clicked.connect(self._copy_all)
        btn_close = QPushButton("关闭")
        btn_close.setObjectName("PrimaryButton")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_copy)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

    def _copy_all(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self.viewer.toPlainText())
            QMessageBox.information(self, "已复制", "已将完整日志/报错详情复制到剪贴板。")


class MainWindow(QMainWindow):
    def __init__(self, storage: TaskStorage, scheduler: TaskScheduler) -> None:
        super().__init__()
        self.storage = storage
        self.scheduler = scheduler
        self._force_quit = False
        self._notified_tray_hint = False
        self._tasks_cache: list[ScheduledTask] = []
        self._logs_cache: list[ExecutionLog] = []
        self._diag_windows_cache: list[WindowInfo] = []
        self._shutdown_dialog: Optional[ShutdownCountdownDialog] = None

        self._signals = _MainSignals()
        self._signals.refresh_all.connect(self._refresh_tables)
        self._signals.task_finished.connect(self._on_task_finished_ui)
        self._signals.diag_windows_ready.connect(self._on_diag_windows_ready)
        self._signals.diag_report_ready.connect(self._on_diag_report_ready)

        # Wire scheduler callbacks safely to Qt signals
        self.scheduler._on_state_changed = lambda: self._signals.refresh_all.emit()
        self.scheduler._on_task_finished = (
            lambda t, l, r: self._signals.task_finished.emit(t, l, r)
        )

        self.setWindowTitle("Auto Agent Sender — 本地定时发送助手")
        self.setWindowIcon(build_app_icon())
        self.resize(1060, 680)

        self._build_ui()
        self._init_tray()
        self._refresh_tables()
        self._update_scheduler_badge()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header Bar
        header = QWidget()
        header.setObjectName("HeaderBar")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(18, 14, 18, 14)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        lbl_title = QLabel("Auto Agent Sender")
        lbl_title.setObjectName("AppTitle")
        lbl_sub = QLabel("支持桌面 UI 模拟 & 官方 CLI 请求 · 覆盖 Antigravity / Codex · 零封号风险")
        lbl_sub.setObjectName("AppSubtitle")
        title_col.addWidget(lbl_title)
        title_col.addWidget(lbl_sub)
        h_layout.addLayout(title_col)
        h_layout.addStretch()

        self.btn_cancel_shutdown = QPushButton("取消待执行关机")
        self.btn_cancel_shutdown.setObjectName("DangerButton")
        self.btn_cancel_shutdown.setVisible(False)
        self.btn_cancel_shutdown.clicked.connect(self._cancel_pending_shutdown)
        h_layout.addWidget(self.btn_cancel_shutdown)

        self.status_badge = QLabel("调度器运行中")
        self.status_badge.setObjectName("StatusBadgeRunning")
        h_layout.addWidget(self.status_badge)

        self.btn_toggle_sched = QPushButton("暂停调度")
        self.btn_toggle_sched.clicked.connect(self._toggle_scheduler)
        h_layout.addWidget(self.btn_toggle_sched)

        self.btn_new_task = QPushButton("+ 新建定时任务")
        self.btn_new_task.setObjectName("PrimaryButton")
        self.btn_new_task.clicked.connect(self._create_task)
        h_layout.addWidget(self.btn_new_task)

        root.addWidget(header)

        # Content Tabs
        content_wrap = QWidget()
        c_layout = QVBoxLayout(content_wrap)
        c_layout.setContentsMargins(16, 14, 16, 14)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_tasks_tab(), "定时任务")
        self.tabs.addTab(self._build_logs_tab(), "执行日志")
        self.tabs.addTab(self._build_diagnostics_tab(), "客户端诊断")
        c_layout.addWidget(self.tabs)
        root.addWidget(content_wrap, 1)

    def _build_tasks_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        # Filter + Actions toolbar
        bar = QHBoxLayout()
        bar.addWidget(QLabel("状态筛选："))
        self.filter_combo = QComboBox()
        self.filter_combo.addItem("全部任务", None)
        for st in (TaskStatus.PENDING, TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.DISABLED):
            self.filter_combo.addItem(st.display_name, st)
        self.filter_combo.currentIndexChanged.connect(self._refresh_tables)
        bar.addWidget(self.filter_combo)

        self.lbl_task_count = QLabel("")
        self.lbl_task_count.setStyleSheet("color: #64748B; margin-left: 8px;")
        bar.addWidget(self.lbl_task_count)
        bar.addStretch()

        self.btn_edit = QPushButton("编辑")
        self.btn_edit.clicked.connect(self._edit_selected_task)
        self.btn_toggle_enable = QPushButton("启用 / 停用")
        self.btn_toggle_enable.clicked.connect(self._toggle_selected_task)
        self.btn_dry_run = QPushButton("定位演练（不发送）")
        self.btn_dry_run.clicked.connect(lambda: self._run_selected_task(dry_run=True))
        self.btn_run_now = QPushButton("立即发送")
        self.btn_run_now.clicked.connect(lambda: self._run_selected_task(dry_run=False))
        self.btn_view_task_err = QPushButton("查看报错/备注")
        self.btn_view_task_err.clicked.connect(self._view_selected_task_remark)
        self.btn_delete = QPushButton("删除")
        self.btn_delete.setObjectName("DangerButton")
        self.btn_delete.clicked.connect(self._delete_selected_task)

        for b in (
            self.btn_edit,
            self.btn_toggle_enable,
            self.btn_dry_run,
            self.btn_run_now,
            self.btn_view_task_err,
            self.btn_delete,
        ):
            bar.addWidget(b)
        layout.addLayout(bar)

        # Tasks table
        self.tasks_table = QTableWidget(0, 9)
        self.tasks_table.setHorizontalHeaderLabels(
            ["状态", "执行方式", "任务名称", "目标 Agent", "目标会话", "计划执行时间", "完成后动作", "消息摘要", "最近备注 / 错误"]
        )
        self.tasks_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tasks_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tasks_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tasks_table.setAlternatingRowColors(True)
        self.tasks_table.verticalHeader().setVisible(False)
        self.tasks_table.doubleClicked.connect(self._edit_selected_task)
        hdr = self.tasks_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        self.tasks_table.setColumnWidth(2, 165)
        self.tasks_table.setColumnWidth(4, 195)
        layout.addWidget(self.tasks_table, 1)

        return tab

    def _build_logs_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        bar = QHBoxLayout()
        lbl = QLabel("最近 200 条执行记录（单击下方可看完整详情，双击弹出大窗查看/复制）")
        lbl.setStyleSheet("color: #64748B;")
        bar.addWidget(lbl)
        bar.addStretch()

        btn_detail = QPushButton("查看完整详情")
        btn_detail.clicked.connect(self._open_selected_log_dialog)
        btn_copy_log = QPushButton("复制选中详情")
        btn_copy_log.clicked.connect(self._copy_selected_log_detail)
        btn_refresh = QPushButton("刷新")
        btn_refresh.clicked.connect(self._refresh_logs_table)
        btn_clear = QPushButton("清空日志")
        btn_clear.setObjectName("DangerButton")
        btn_clear.clicked.connect(self._clear_logs)
        bar.addWidget(btn_detail)
        bar.addWidget(btn_copy_log)
        bar.addWidget(btn_refresh)
        bar.addWidget(btn_clear)
        layout.addLayout(bar)

        splitter = QSplitter(Qt.Orientation.Vertical)

        self.logs_table = QTableWidget(0, 10)
        self.logs_table.setHorizontalHeaderLabels(
            ["执行时间", "方式", "类型", "结果", "任务名称", "Agent", "匹配目标", "目标对话", "错误码", "详情摘要 / 耗时"]
        )
        self.logs_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.logs_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.logs_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.logs_table.setAlternatingRowColors(True)
        self.logs_table.verticalHeader().setVisible(False)
        self.logs_table.itemSelectionChanged.connect(self._on_log_selection_changed)
        self.logs_table.doubleClicked.connect(self._open_selected_log_dialog)
        hdr = self.logs_table.horizontalHeader()
        for col in (0, 1, 2, 3, 5, 8):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(7, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(9, QHeaderView.ResizeMode.Stretch)
        splitter.addWidget(self.logs_table)

        detail_wrap = QWidget()
        d_lay = QVBoxLayout(detail_wrap)
        d_lay.setContentsMargins(0, 6, 0, 0)
        d_lay.setSpacing(4)
        d_lbl = QLabel("选中记录的完整输出 / 报错详情（可选中复制）：")
        d_lbl.setStyleSheet("color: #475569; font-weight: 600; font-size: 12px;")
        self.log_detail_view = QPlainTextEdit()
        self.log_detail_view.setReadOnly(True)
        self.log_detail_view.setMinimumHeight(110)
        self.log_detail_view.setPlaceholderText("在上方表格中点击任意一条执行记录，此处将展示完整报错原因、命令输出与回复摘要。")
        d_lay.addWidget(d_lbl)
        d_lay.addWidget(self.log_detail_view, 1)
        splitter.addWidget(detail_wrap)

        splitter.setSizes([340, 160])
        layout.addWidget(splitter, 1)

        return tab

    def _build_diagnostics_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("选择客户端："))
        self.diag_agent_combo = QComboBox()
        for agent in AgentType:
            self.diag_agent_combo.addItem(agent.display_name, agent)
        bar.addWidget(self.diag_agent_combo)

        self.btn_diag_scan = QPushButton("扫描运行中窗口")
        self.btn_diag_scan.setObjectName("PrimaryButton")
        self.btn_diag_scan.clicked.connect(self._diag_scan_windows)
        bar.addWidget(self.btn_diag_scan)

        self.btn_diag_cli = QPushButton("检测官方 CLI 与历史记录")
        self.btn_diag_cli.clicked.connect(self._diag_check_cli)
        bar.addWidget(self.btn_diag_cli)

        self.btn_diag_lock = QPushButton("检测当前锁屏状态")
        self.btn_diag_lock.clicked.connect(self._diag_check_lock)
        bar.addWidget(self.btn_diag_lock)
        bar.addStretch()
        layout.addLayout(bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_box = QWidget()
        l_lay = QVBoxLayout(left_box)
        l_lay.setContentsMargins(0, 0, 0, 0)
        l_lay.addWidget(QLabel("检测到的桌面窗口（点击查看 UIA 控件识别报告）："))
        self.diag_win_list = QListWidget()
        self.diag_win_list.currentRowChanged.connect(self._diag_inspect_selected_window)
        l_lay.addWidget(self.diag_win_list)

        right_box = QWidget()
        r_lay = QVBoxLayout(right_box)
        r_lay.setContentsMargins(0, 0, 0, 0)
        r_lay.addWidget(QLabel("实时 UI Automation 控件识别报告："))
        self.diag_output = QPlainTextEdit()
        self.diag_output.setReadOnly(True)
        self.diag_output.setPlaceholderText("点击「扫描运行中窗口」并在左侧选择窗口，即可检查新建对话按钮、聊天输入框与侧边栏可见对话列表。")
        r_lay.addWidget(self.diag_output)

        splitter.addWidget(left_box)
        splitter.addWidget(right_box)
        splitter.setSizes([340, 620])
        layout.addWidget(splitter, 1)

        return tab

    def _init_tray(self) -> None:
        self.tray = AppTrayIcon(
            parent=self,
            on_show=self._restore_from_tray,
            on_toggle_pause=self._toggle_scheduler,
            on_quit=self._quit_application,
            on_cancel_shutdown=self._cancel_pending_shutdown,
        )
        self.tray.show()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_application(self) -> None:
        self._force_quit = True
        self.scheduler.stop()
        self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._force_quit:
            event.accept()
            return
        event.ignore()
        self.hide()
        if not self._notified_tray_hint:
            self._notified_tray_hint = True
            self.tray.notify(
                "已在后台托盘运行",
                "Auto Agent Sender 已最小化到系统托盘，定时任务将继续监控。右键托盘图标可退出。",
            )

    def _toggle_scheduler(self) -> None:
        if self.scheduler.is_paused:
            self.scheduler.resume()
        else:
            self.scheduler.pause()
        self._update_scheduler_badge()

    def _update_scheduler_badge(self) -> None:
        paused = self.scheduler.is_paused
        if paused:
            self.status_badge.setText("调度器已暂停")
            self.status_badge.setObjectName("StatusBadgePaused")
            self.btn_toggle_sched.setText("恢复调度")
        else:
            self.status_badge.setText("调度器运行中")
            self.status_badge.setObjectName("StatusBadgeRunning")
            self.btn_toggle_sched.setText("暂停调度")
        self.status_badge.style().unpolish(self.status_badge)
        self.status_badge.style().polish(self.status_badge)
        self.tray.set_paused_state(paused)

    def _refresh_tables(self) -> None:
        self._refresh_tasks_table()
        self._refresh_logs_table()

    def _refresh_tasks_table(self) -> None:
        status_filter = self.filter_combo.currentData()
        tasks = self.storage.list_tasks(status_filter=status_filter)
        self._tasks_cache = tasks
        self.lbl_task_count.setText(f"共 {len(tasks)} 条")

        self.tasks_table.setRowCount(len(tasks))
        status_colors = {
            TaskStatus.PENDING: QColor("#1D4ED8"),
            TaskStatus.RUNNING: QColor("#D97706"),
            TaskStatus.COMPLETED: QColor("#047857"),
            TaskStatus.FAILED: QColor("#DC2626"),
            TaskStatus.DISABLED: QColor("#64748B"),
        }

        for row, task in enumerate(tasks):
            st_item = QTableWidgetItem(task.status.display_name)
            st_item.setForeground(status_colors.get(task.status, QColor("#0F172A")))
            st_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            msg_preview = task.message.replace("\r", " ").replace("\n", " ")
            if len(msg_preview) > 60:
                msg_preview = msg_preview[:60] + "..."

            remark = task.last_error if task.last_error else (
                f"已执行于 {task.executed_at.replace('T', ' ')}" if task.executed_at else ""
            )
            remark_first_line = remark.splitlines()[0] if remark else ""
            remark_item = QTableWidgetItem(remark_first_line)
            if remark:
                remark_item.setToolTip(remark[:1200])

            mode_item = QTableWidgetItem(task.execution_mode.short_label)
            mode_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            mode_item.setForeground(
                QColor("#047857") if task.execution_mode == ExecutionMode.CLI else QColor("#1D4ED8")
            )

            post_action_item = QTableWidgetItem(task.post_action_summary())
            post_action_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if task.shutdown_after_complete:
                post_action_item.setForeground(QColor("#B45309"))

            values = [
                st_item,
                mode_item,
                QTableWidgetItem(task.name),
                QTableWidgetItem(task.agent_type.display_name),
                QTableWidgetItem(task.target_summary()),
                QTableWidgetItem(task.scheduled_at.replace("T", " ")),
                post_action_item,
                QTableWidgetItem(msg_preview),
                remark_item,
            ]
            for col, item in enumerate(values):
                self.tasks_table.setItem(row, col, item)

    def _refresh_logs_table(self) -> None:
        logs = self.storage.list_logs(limit=200)
        self._logs_cache = logs
        self.logs_table.setRowCount(len(logs))
        for row, log in enumerate(logs):
            res_item = QTableWidgetItem("成功" if log.success else "失败")
            res_item.setForeground(QColor("#047857") if log.success else QColor("#DC2626"))
            res_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            kind_item = QTableWidgetItem("演练" if log.dry_run else "发送")
            kind_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            mode_text = "CLI" if log.execution_mode == ExecutionMode.CLI.value else "桌面 UI"
            mode_item = QTableWidgetItem(mode_text)
            mode_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            mode_item.setForeground(
                QColor("#047857") if log.execution_mode == ExecutionMode.CLI.value else QColor("#1D4ED8")
            )

            first_line = log.detail.splitlines()[0] if log.detail else ""
            detail_item = QTableWidgetItem(f"{first_line} ({log.duration_ms} ms)")
            if log.detail:
                detail_item.setToolTip(log.detail[:1200])

            values = [
                QTableWidgetItem(log.executed_at.replace("T", " ")),
                mode_item,
                kind_item,
                res_item,
                QTableWidgetItem(log.task_name),
                QTableWidgetItem(log.agent_type),
                QTableWidgetItem(log.target_window),
                QTableWidgetItem(log.target_conversation),
                QTableWidgetItem(log.error_code or "-"),
                detail_item,
            ]
            for col, item in enumerate(values):
                self.logs_table.setItem(row, col, item)
        if logs and self.logs_table.currentRow() < 0:
            self.logs_table.selectRow(0)
        elif not logs:
            self.log_detail_view.clear()

    @staticmethod
    def _format_log_detail_text(log: ExecutionLog) -> str:
        mode_text = "CLI 命令行请求" if log.execution_mode == ExecutionMode.CLI.value else "桌面 UI 模拟"
        status_text = "成功" if log.success else "失败"
        kind_text = "定位演练" if log.dry_run else "正式发送"
        return (
            f"执行时间: {log.executed_at.replace('T', ' ')}\n"
            f"任务名称: {log.task_name}\n"
            f"执行方式: {mode_text} | 类型: {kind_text} | 结果: {status_text} | 耗时: {log.duration_ms} ms\n"
            f"目标 Agent: {log.agent_type} | 匹配目标: {log.target_window} | 目标对话: {log.target_conversation}\n"
            f"错误码: {log.error_code or '-'}\n"
            f"消息摘要: {log.message_preview}\n"
            f"{'-' * 64}\n"
            f"{log.detail}"
        )

    def _selected_log(self) -> Optional[ExecutionLog]:
        row = self.logs_table.currentRow()
        if 0 <= row < len(self._logs_cache):
            return self._logs_cache[row]
        return None

    def _on_log_selection_changed(self) -> None:
        log = self._selected_log()
        if log is None:
            self.log_detail_view.clear()
            return
        self.log_detail_view.setPlainText(self._format_log_detail_text(log))

    def _open_selected_log_dialog(self) -> None:
        log = self._selected_log()
        if log is None:
            QMessageBox.information(self, "未选中日志", "请先在执行日志列表中选择一条记录。")
            return
        dlg = TextDetailDialog(
            f"执行日志详情 — {log.task_name}",
            self._format_log_detail_text(log),
            parent=self,
        )
        dlg.exec()

    def _copy_selected_log_detail(self) -> None:
        log = self._selected_log()
        if log is None:
            QMessageBox.information(self, "未选中日志", "请先选择一条执行日志。")
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._format_log_detail_text(log))
            QMessageBox.information(self, "已复制", "已将该条执行日志的完整详情复制到剪贴板。")

    def _view_selected_task_remark(self) -> None:
        task = self._selected_task()
        if task is None:
            QMessageBox.information(self, "未选中任务", "请先在任务列表中选择一条任务。")
            return
        body = (
            f"任务名称: {task.name}\n"
            f"执行方式: {task.execution_mode.display_name} | Agent: {task.agent_type.display_name}\n"
            f"目标会话: {task.target_summary()}\n"
            f"计划时间: {task.scheduled_at.replace('T', ' ')} | 状态: {task.status.display_name}\n"
            f"最近执行: {(task.executed_at or '-').replace('T', ' ')}\n"
            f"{'-' * 64}\n"
            f"{task.last_error or '(当前无报错信息)'}"
        )
        dlg = TextDetailDialog(f"任务状态与报错详情 — {task.name}", body, parent=self)
        dlg.exec()

    def _selected_task(self) -> Optional[ScheduledTask]:
        row = self.tasks_table.currentRow()
        if 0 <= row < len(self._tasks_cache):
            return self._tasks_cache[row]
        return None

    def _create_task(self) -> None:
        dlg = TaskDialog(self, storage=self.storage)
        if dlg.exec() == TaskDialog.DialogCode.Accepted:
            task = dlg.build_task()
            self.storage.create_task(task)
            self._refresh_tables()

    def _edit_selected_task(self) -> None:
        task = self._selected_task()
        if task is None:
            QMessageBox.information(self, "未选中任务", "请先在列表中选择一条定时任务。")
            return
        if task.status == TaskStatus.RUNNING:
            QMessageBox.warning(self, "任务执行中", "当前任务正在执行中，暂不可编辑。")
            return
        dlg = TaskDialog(self, task=task, storage=self.storage)
        if dlg.exec() == TaskDialog.DialogCode.Accepted:
            updated = dlg.build_task()
            self.storage.update_task(updated)
            self._refresh_tables()

    def _toggle_selected_task(self) -> None:
        task = self._selected_task()
        if task is None or task.id is None:
            QMessageBox.information(self, "未选中任务", "请先选择一条任务。")
            return
        if task.status == TaskStatus.RUNNING:
            return
        target_enabled = not task.enabled
        if target_enabled:
            ok = confirm_shutdown_settings(
                parent=self,
                storage=self.storage,
                scheduled_iso=task.scheduled_at,
                delay_seconds=task.shutdown_delay_seconds,
                enabled=True,
                shutdown_enabled=task.shutdown_after_complete,
                exclude_task_id=task.id,
            )
            if not ok:
                return
        self.storage.set_task_enabled(task.id, target_enabled)
        self._refresh_tables()

    def _delete_selected_task(self) -> None:
        task = self._selected_task()
        if task is None or task.id is None:
            QMessageBox.information(self, "未选中任务", "请先选择一条任务。")
            return
        reply = QMessageBox.question(
            self,
            "确认删除",
            f"确定要删除任务「{task.name}」吗？（历史执行日志仍会保留）",
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.storage.delete_task(task.id)
            self._refresh_tables()

    def _run_selected_task(self, dry_run: bool) -> None:
        task = self._selected_task()
        if task is None:
            QMessageBox.information(self, "未选中任务", "请先选择一条任务。")
            return
        if not dry_run:
            shutdown_warn = (
                f"\n\n警告：此任务已开启「完成后自动关机」，发送成功后将在 {task.shutdown_delay_seconds} 秒后关机！"
                if task.shutdown_after_complete
                else ""
            )
            reply = QMessageBox.question(
                self,
                "确认立即发送",
                f"确定立即向 {task.agent_type.display_name}（{task.target_summary()}）发送消息吗？\n\n"
                f"内容预览：{task.message[:120]}{shutdown_warn}",
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        def _worker() -> None:
            self.scheduler.run_task_now(task, dry_run=dry_run)

        threading.Thread(target=_worker, daemon=True).start()

    def _cancel_pending_shutdown(self) -> None:
        ok, msg = cancel_system_shutdown()
        if ok:
            self.btn_cancel_shutdown.setVisible(False)
            if self._shutdown_dialog is not None:
                self._shutdown_dialog.close()
                self._shutdown_dialog = None
            QMessageBox.information(self, "已取消关机", msg)
        else:
            QMessageBox.information(self, "取消关机结果", f"未能取消关机（可能当前没有待执行的关机任务）：\n{msg}")

    def _on_task_finished_ui(
        self, task: ScheduledTask, log: ExecutionLog, result: SendResult
    ) -> None:
        self._refresh_tables()
        prefix = "定位演练" if result.dry_run else "定时发送"
        if result.success:
            if result.shutdown_scheduled:
                self.btn_cancel_shutdown.setVisible(True)
                self.tray.notify(
                    f"发送成功，{result.shutdown_delay_seconds} 秒后自动关机",
                    f"任务「{task.name}」已完成，如需取消请在主界面或托盘右键点击「取消待执行关机」。",
                    is_error=True,
                )
                self._shutdown_dialog = ShutdownCountdownDialog(
                    task_name=task.name,
                    delay_seconds=result.shutdown_delay_seconds,
                    on_cancelled=lambda: self.btn_cancel_shutdown.setVisible(False),
                    parent=self,
                )
                self._shutdown_dialog.show()
                self._shutdown_dialog.raise_()
                self._shutdown_dialog.activateWindow()
            else:
                self.tray.notify(f"{prefix}成功：{task.name}", result.detail, is_error=False)
        else:
            self.tray.notify(
                f"{prefix}中止/失败：{task.name}",
                f"[{result.error_code}] {result.detail}",
                is_error=True,
            )

    def _clear_logs(self) -> None:
        reply = QMessageBox.question(self, "清空日志", "确定清空所有历史执行日志吗？")
        if reply == QMessageBox.StandardButton.Yes:
            self.storage.clear_logs()
            self._refresh_logs_table()

    def _diag_scan_windows(self) -> None:
        agent: AgentType = self.diag_agent_combo.currentData()
        self.btn_diag_scan.setEnabled(False)
        self.diag_output.setPlainText(f"正在扫描运行中的 {agent.display_name} 桌面窗口...")

        def _worker() -> None:
            try:
                wins = get_adapter(agent).discover_windows()
                self._signals.diag_windows_ready.emit(wins, "")
            except Exception as exc:
                self._signals.diag_windows_ready.emit([], str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_diag_windows_ready(self, wins: list[WindowInfo], error: str) -> None:
        self.btn_diag_scan.setEnabled(True)
        self._diag_windows_cache = wins
        self.diag_win_list.clear()
        if error:
            self.diag_output.setPlainText(f"扫描窗口异常：{error}")
            return
        if not wins:
            self.diag_output.setPlainText(
                f"未检测到运行中的 {self.diag_agent_combo.currentText()} 桌面客户端窗口。\n"
                "请先打开对应桌面客户端后再点击扫描。"
            )
            return
        for w in wins:
            state = " [最小化]" if w.is_minimized else ""
            item = QListWidgetItem(f"{w.title}{state}\nHWND={w.hwnd} · PID={w.pid} · {w.width}x{w.height}")
            self.diag_win_list.addItem(item)
        self.diag_win_list.setCurrentRow(0)

    def _diag_inspect_selected_window(self, row: int) -> None:
        if not (0 <= row < len(self._diag_windows_cache)):
            return
        win = self._diag_windows_cache[row]
        agent: AgentType = self.diag_agent_combo.currentData()
        self.diag_output.setPlainText(f"正在读取窗口「{win.title}」的 UIA 控件树...")

        def _worker() -> None:
            try:
                report = get_adapter(agent).diagnose_window(win.hwnd)
                self._signals.diag_report_ready.emit(report)
            except Exception as exc:
                self._signals.diag_report_ready.emit(f"读取 UIA 控件树失败：{exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_diag_report_ready(self, report: str) -> None:
        self.diag_output.setPlainText(report)

    def _diag_check_cli(self) -> None:
        agent: AgentType = self.diag_agent_combo.currentData()
        self.diag_output.setPlainText(f"正在检测 {agent.display_name} 官方 CLI 与历史会话...")

        def _worker() -> None:
            try:
                report = get_cli_runner(agent).diagnose_cli()
                self._signals.diag_report_ready.emit(report)
            except Exception as exc:
                self._signals.diag_report_ready.emit(f"检测 CLI 失败：{exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _diag_check_lock(self) -> None:
        locked, reason = is_workstation_locked()
        if locked:
            QMessageBox.warning(self, "锁屏检测", f"当前检测到锁屏/安全桌面：\n{reason}")
        else:
            QMessageBox.information(self, "锁屏检测", "当前处于正常已解锁交互桌面（Default），允许执行纯桌面 UI 模拟发送。")
