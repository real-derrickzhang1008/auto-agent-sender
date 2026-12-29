from __future__ import annotations

from datetime import datetime, timedelta
import threading
from typing import Optional

from PyQt6.QtCore import QDateTime, QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..adapters import get_adapter
from ..models import AgentType, ScheduledTask, TargetMode, TaskStatus, WindowInfo
from ..storage import TaskStorage


def _format_task_bullets(tasks: list[ScheduledTask], max_items: int = 5) -> str:
    lines = [
        f"  • {t.scheduled_at.replace('T', ' ')}  [{t.agent_type.display_name}] {t.name}"
        for t in tasks[:max_items]
    ]
    if len(tasks) > max_items:
        lines.append(f"  • ... 另有 {len(tasks) - max_items} 条任务")
    return "\n".join(lines)


def confirm_shutdown_settings(
    parent: Optional[QWidget],
    storage: Optional[TaskStorage],
    scheduled_iso: str,
    delay_seconds: int,
    enabled: bool,
    shutdown_enabled: bool,
    exclude_task_id: Optional[int] = None,
) -> bool:
    """Run required single/double confirmation prompts for auto-shutdown tasks.

    1. If `shutdown_enabled` is checked: always ask the user to confirm shutdown.
    2. If there are subsequent enabled PENDING tasks at/after `scheduled_iso`:
       require a SECOND explicit confirmation listing those tasks.
    3. If `enabled` is True and an earlier pending task already has shutdown enabled:
       warn the user proactively that the PC may shut down before this task runs.
    """
    sched_display = scheduled_iso.replace("T", " ")

    if shutdown_enabled:
        first_box = QMessageBox(parent)
        first_box.setIcon(QMessageBox.Icon.Warning)
        first_box.setWindowTitle("确认开启「任务完成后关机」")
        first_box.setText(
            f"你已勾选「任务发送成功后自动关机」（延迟 {delay_seconds} 秒）。\n\n"
            f"本任务在 {sched_display} 发送成功后，系统将在 {delay_seconds} 秒倒计时后自动关机"
            "（倒计时期间可一键取消；定位演练或发送失败不会触发关机）。\n\n"
            "请确认届时重要文档均已保存，是否确定开启此关机选项？"
        )
        btn_ok = first_box.addButton("确认开启关机", QMessageBox.ButtonRole.AcceptRole)
        btn_cancel = first_box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        first_box.setDefaultButton(btn_cancel)
        first_box.exec()
        if first_box.clickedButton() != btn_ok:
            return False

        if storage is not None:
            later_tasks = storage.find_subsequent_pending_tasks(
                scheduled_iso, exclude_task_id=exclude_task_id
            )
            if later_tasks:
                second_box = QMessageBox(parent)
                second_box.setIcon(QMessageBox.Icon.Critical)
                second_box.setWindowTitle("二次确认：后续仍有其他待执行定时任务")
                second_box.setText(
                    f"警告：在本任务执行时间（{sched_display}）之后，仍有 {len(later_tasks)} 条已启用的待执行定时任务：\n\n"
                    f"{_format_task_bullets(later_tasks)}\n\n"
                    "若本任务完成后自动关机，上述后续定时任务将全部无法按时执行！\n"
                    "请再次确认：是否仍然坚持开启「任务完成后关机」？"
                )
                btn_force = second_box.addButton("二次确认：仍要关机", QMessageBox.ButtonRole.AcceptRole)
                btn_back = second_box.addButton("返回修改", QMessageBox.ButtonRole.RejectRole)
                second_box.setDefaultButton(btn_back)
                second_box.exec()
                if second_box.clickedButton() != btn_force:
                    return False

    if enabled and storage is not None:
        earlier_shutdowns = storage.find_preceding_shutdown_tasks(
            scheduled_iso, exclude_task_id=exclude_task_id
        )
        if earlier_shutdowns:
            warn_box = QMessageBox(parent)
            warn_box.setIcon(QMessageBox.Icon.Warning)
            warn_box.setWindowTitle("注意：更早时间已有「完成后关机」任务")
            warn_box.setText(
                f"提醒：在本任务计划时间（{sched_display}）之前，已存在 {len(earlier_shutdowns)} 条开启了「完成后关机」的待执行任务：\n\n"
                f"{_format_task_bullets(earlier_shutdowns)}\n\n"
                "电脑可能会在本任务执行前就已被上述任务关机，导致本任务无法触发。\n"
                "确定仍然保存此任务吗？"
            )
            btn_cont = warn_box.addButton("已知晓，继续保存", QMessageBox.ButtonRole.AcceptRole)
            btn_back = warn_box.addButton("返回修改", QMessageBox.ButtonRole.RejectRole)
            warn_box.setDefaultButton(btn_back)
            warn_box.exec()
            if warn_box.clickedButton() != btn_cont:
                return False

    return True


class _ScanSignals(QObject):
    windows_ready = pyqtSignal(list, str)
    conversations_ready = pyqtSignal(list, str)


class TaskDialog(QDialog):
    """Dialog to create or edit a single-shot scheduled send task."""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        task: Optional[ScheduledTask] = None,
        storage: Optional[TaskStorage] = None,
    ) -> None:
        super().__init__(parent)
        self._editing_task = task
        self._storage = storage
        self._windows_cache: list[WindowInfo] = []
        self._signals = _ScanSignals()
        self._signals.windows_ready.connect(self._on_windows_ready)
        self._signals.conversations_ready.connect(self._on_conversations_ready)

        self.setWindowTitle("编辑定时任务" if task else "新建定时任务")
        self.setMinimumWidth(640)
        self._build_ui()
        if task is not None:
            self._populate_from_task(task)
        else:
            default_dt = datetime.now() + timedelta(minutes=5)
            self.dt_edit.setDateTime(QDateTime(default_dt))
        self._update_shutdown_fields()
        self._scan_windows_async()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setSpacing(10)

        # Task name
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("可选，留空将按目标和内容自动命名")
        form.addRow("任务名称：", self.name_edit)

        # Agent selector
        self.agent_combo = QComboBox()
        for agent in AgentType:
            self.agent_combo.addItem(agent.display_name, agent)
        self.agent_combo.currentIndexChanged.connect(self._on_agent_changed)
        form.addRow("目标 Agent：", self.agent_combo)

        # Window selector + scan button
        win_row = QHBoxLayout()
        self.window_combo = QComboBox()
        self.window_combo.setEditable(True)
        self.window_combo.lineEdit().setPlaceholderText("留空自动匹配唯一窗口，或刷新选择 / 输入窗口标题关键词")
        self.btn_refresh_win = QPushButton("刷新窗口")
        self.btn_refresh_win.clicked.connect(self._scan_windows_async)
        win_row.addWidget(self.window_combo, 1)
        win_row.addWidget(self.btn_refresh_win)
        form.addRow("目标窗口：", win_row)

        # Session mode radio buttons
        mode_row = QHBoxLayout()
        self.radio_specific = QRadioButton("发送到指定对话")
        self.radio_new = QRadioButton("新建对话")
        self.radio_specific.setChecked(True)
        self.mode_group = QButtonGroup(self)
        self.mode_group.addButton(self.radio_specific)
        self.mode_group.addButton(self.radio_new)
        self.radio_specific.toggled.connect(self._update_mode_fields)
        mode_row.addWidget(self.radio_specific)
        mode_row.addWidget(self.radio_new)
        mode_row.addStretch()
        form.addRow("会话模式：", mode_row)

        # Conversation selector + scan button
        conv_row = QHBoxLayout()
        self.conv_combo = QComboBox()
        self.conv_combo.setEditable(True)
        self.conv_combo.lineEdit().setPlaceholderText("点击右侧扫描侧边栏对话，或手动输入目标对话标题")
        self.btn_scan_conv = QPushButton("扫描对话列表")
        self.btn_scan_conv.clicked.connect(self._scan_conversations_async)
        conv_row.addWidget(self.conv_combo, 1)
        conv_row.addWidget(self.btn_scan_conv)
        form.addRow("目标对话：", conv_row)

        self.scan_hint_label = QLabel("提示：请确保目标客户端已打开且左侧对话栏处于展开状态。")
        self.scan_hint_label.setStyleSheet("color: #64748B; font-size: 12px;")
        form.addRow("", self.scan_hint_label)

        # Scheduled DateTime + quick presets
        dt_box = QVBoxLayout()
        self.dt_edit = QDateTimeEdit()
        self.dt_edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.dt_edit.setCalendarPopup(True)
        dt_box.addWidget(self.dt_edit)

        preset_row = QHBoxLayout()
        for label, mins in [("+1分钟", 1), ("+5分钟", 5), ("+30分钟", 30), ("+1小时", 60)]:
            btn = QPushButton(label)
            btn.setFixedHeight(26)
            btn.clicked.connect(lambda _checked=False, m=mins: self._apply_offset(m))
            preset_row.addWidget(btn)
        preset_row.addStretch()
        dt_box.addLayout(preset_row)
        form.addRow("执行时间：", dt_box)

        # Message text
        self.msg_edit = QPlainTextEdit()
        self.msg_edit.setMinimumHeight(120)
        self.msg_edit.setPlaceholderText(
            "请输入要发送给 Agent 的文字内容（支持中文与多行换行，发送时自动备份并恢复系统剪贴板）"
        )
        form.addRow("发送内容：", self.msg_edit)

        # Enabled toggle
        self.enabled_check = QCheckBox("启用此定时任务（到点自动执行一次）")
        self.enabled_check.setChecked(True)
        form.addRow("", self.enabled_check)

        # Auto-shutdown after complete option
        shutdown_row = QHBoxLayout()
        self.shutdown_check = QCheckBox("任务完成后自动关机")
        self.shutdown_check.toggled.connect(self._update_shutdown_fields)
        self.lbl_shutdown_delay = QLabel("延迟倒计时：")
        self.shutdown_delay_spin = QSpinBox()
        self.shutdown_delay_spin.setRange(10, 86400)
        self.shutdown_delay_spin.setValue(60)
        self.shutdown_delay_spin.setSuffix(" 秒")
        self.shutdown_delay_spin.setToolTip("发送成功后等待多少秒执行 Windows 关机（倒计时期间可随时一键取消）")
        shutdown_row.addWidget(self.shutdown_check)
        shutdown_row.addSpacing(12)
        shutdown_row.addWidget(self.lbl_shutdown_delay)
        shutdown_row.addWidget(self.shutdown_delay_spin)
        shutdown_row.addStretch()
        form.addRow("完成后动作：", shutdown_row)

        self.shutdown_hint_label = QLabel(
            "注意：开启后保存时将弹窗确认；若后续存在其他待执行任务还将触发二次确认。发送失败或定位演练不会关机。"
        )
        self.shutdown_hint_label.setWordWrap(True)
        self.shutdown_hint_label.setStyleSheet("color: #B45309; font-size: 12px;")
        form.addRow("", self.shutdown_hint_label)

        root.addLayout(form)

        # Safety reminder
        safety = QLabel(
            "安全保护：若到点时系统处于锁屏状态、客户端未启动或无法唯一匹配目标对话，任务将自动中止并报错，绝不盲发。"
        )
        safety.setWordWrap(True)
        safety.setStyleSheet(
            "background-color: #F1F5F9; color: #334155; border-radius: 6px; padding: 8px 10px; font-size: 12px;"
        )
        root.addWidget(safety)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("保存任务")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setObjectName("PrimaryButton")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _apply_offset(self, minutes: int) -> None:
        target = datetime.now() + timedelta(minutes=minutes)
        self.dt_edit.setDateTime(QDateTime(target))

    def _current_agent(self) -> AgentType:
        return self.agent_combo.currentData()

    def _on_agent_changed(self) -> None:
        self.window_combo.clear()
        self.conv_combo.clear()
        self._scan_windows_async()

    def _update_mode_fields(self) -> None:
        is_specific = self.radio_specific.isChecked()
        self.conv_combo.setEnabled(is_specific)
        self.btn_scan_conv.setEnabled(is_specific)

    def _update_shutdown_fields(self) -> None:
        checked = self.shutdown_check.isChecked()
        self.lbl_shutdown_delay.setEnabled(checked)
        self.shutdown_delay_spin.setEnabled(checked)
        self.shutdown_hint_label.setVisible(checked)

    def _populate_from_task(self, task: ScheduledTask) -> None:
        self.name_edit.setText(task.name)
        idx = self.agent_combo.findData(task.agent_type)
        if idx >= 0:
            self.agent_combo.setCurrentIndex(idx)
        self.window_combo.setEditText(task.window_title_hint)
        if task.target_mode == TargetMode.NEW_CONVERSATION:
            self.radio_new.setChecked(True)
        else:
            self.radio_specific.setChecked(True)
        self.conv_combo.setEditText(task.conversation_title)
        try:
            dt = datetime.fromisoformat(task.scheduled_at)
            self.dt_edit.setDateTime(QDateTime(dt))
        except Exception:
            self.dt_edit.setDateTime(QDateTime(datetime.now() + timedelta(minutes=5)))
        self.msg_edit.setPlainText(task.message)
        self.enabled_check.setChecked(task.enabled)
        self.shutdown_check.setChecked(task.shutdown_after_complete)
        self.shutdown_delay_spin.setValue(max(10, int(task.shutdown_delay_seconds)))
        self._update_mode_fields()
        self._update_shutdown_fields()

    def _scan_windows_async(self) -> None:
        agent = self._current_agent()
        self.btn_refresh_win.setEnabled(False)
        self.scan_hint_label.setText(f"正在扫描运行中的 {agent.display_name} 窗口...")

        def _worker() -> None:
            try:
                adapter = get_adapter(agent)
                wins = adapter.discover_windows()
                self._signals.windows_ready.emit(wins, "")
            except Exception as exc:
                self._signals.windows_ready.emit([], str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_windows_ready(self, wins: list[WindowInfo], error: str) -> None:
        self.btn_refresh_win.setEnabled(True)
        self._windows_cache = wins
        prev_text = self.window_combo.currentText().strip()
        self.window_combo.blockSignals(True)
        self.window_combo.clear()
        self.window_combo.addItem("", None)
        for w in wins:
            self.window_combo.addItem(w.title, w.hwnd)
        if prev_text:
            self.window_combo.setEditText(prev_text)
        elif len(wins) == 1:
            self.window_combo.setCurrentIndex(1)
        self.window_combo.blockSignals(False)

        if error:
            self.scan_hint_label.setText(f"扫描窗口失败：{error}")
        elif wins:
            self.scan_hint_label.setText(f"已检测到 {len(wins)} 个 {self._current_agent().display_name} 窗口。")
        else:
            self.scan_hint_label.setText(
                f"当前未检测到运行中的 {self._current_agent().display_name} 桌面窗口（可先保存任务，发送前打开即可）。"
            )

    def _resolve_selected_hwnd(self) -> Optional[int]:
        data = self.window_combo.currentData()
        if isinstance(data, int) and data > 0:
            return data
        text = self.window_combo.currentText().strip().lower()
        if text:
            for w in self._windows_cache:
                if text in w.title.lower():
                    return w.hwnd
        if len(self._windows_cache) == 1:
            return self._windows_cache[0].hwnd
        return None

    def _scan_conversations_async(self) -> None:
        agent = self._current_agent()
        hwnd = self._resolve_selected_hwnd()
        if hwnd is None:
            QMessageBox.information(
                self,
                "未找到目标窗口",
                f"未检测到可用的 {agent.display_name} 桌面窗口。\n"
                "请先打开对应桌面客户端，点击「刷新窗口」后再扫描对话列表，或者直接手动填写对话标题。",
            )
            return

        self.btn_scan_conv.setEnabled(False)
        self.scan_hint_label.setText("正在通过 Windows UI Automation 扫描侧边栏对话列表...")

        def _worker() -> None:
            try:
                adapter = get_adapter(agent)
                items = adapter.scan_conversations(hwnd)
                self._signals.conversations_ready.emit(items, "")
            except Exception as exc:
                self._signals.conversations_ready.emit([], str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_conversations_ready(self, items: list, error: str) -> None:
        self.btn_scan_conv.setEnabled(True)
        prev_text = self.conv_combo.currentText().strip()
        self.conv_combo.clear()
        for item in items:
            self.conv_combo.addItem(item.title)
        if prev_text:
            self.conv_combo.setEditText(prev_text)

        if error:
            self.scan_hint_label.setText(f"扫描对话失败：{error}")
        elif items:
            self.scan_hint_label.setText(f"已扫描到 {len(items)} 个侧边栏可见对话，可直接下拉选择或手动修改。")
        else:
            self.scan_hint_label.setText(
                "未扫描到可见对话。请确认目标客户端未最小化且左侧会话栏已展开，也可直接手动输入对话标题。"
            )

    def _on_accept(self) -> None:
        message = self.msg_edit.toPlainText().strip()
        if not message:
            QMessageBox.warning(self, "内容不能为空", "请输入需要定时发送的文字内容。")
            return

        mode = TargetMode.SPECIFIC_CONVERSATION if self.radio_specific.isChecked() else TargetMode.NEW_CONVERSATION
        conv_title = self.conv_combo.currentText().strip()
        if mode == TargetMode.SPECIFIC_CONVERSATION and not conv_title:
            QMessageBox.warning(self, "请指定目标对话", "已选择「发送到指定对话」，请从列表选择或手动输入对话标题。")
            return

        scheduled_dt = self.dt_edit.dateTime().toPyDateTime().replace(microsecond=0)
        scheduled_iso = scheduled_dt.isoformat(timespec="seconds")
        editing_id = self._editing_task.id if self._editing_task is not None else None

        ok = confirm_shutdown_settings(
            parent=self,
            storage=self._storage,
            scheduled_iso=scheduled_iso,
            delay_seconds=self.shutdown_delay_spin.value(),
            enabled=self.enabled_check.isChecked(),
            shutdown_enabled=self.shutdown_check.isChecked(),
            exclude_task_id=editing_id,
        )
        if not ok:
            return

        self.accept()

    def build_task(self) -> ScheduledTask:
        agent = self._current_agent()
        mode = TargetMode.SPECIFIC_CONVERSATION if self.radio_specific.isChecked() else TargetMode.NEW_CONVERSATION
        window_hint = self.window_combo.currentText().strip()
        conv_title = self.conv_combo.currentText().strip() if mode == TargetMode.SPECIFIC_CONVERSATION else ""
        message = self.msg_edit.toPlainText().strip()
        scheduled_dt = self.dt_edit.dateTime().toPyDateTime().replace(microsecond=0)
        scheduled_iso = scheduled_dt.isoformat(timespec="seconds")
        enabled = self.enabled_check.isChecked()
        shutdown_after = self.shutdown_check.isChecked()
        shutdown_delay = int(self.shutdown_delay_spin.value())

        name = self.name_edit.text().strip()
        if not name:
            target_label = conv_title[:16] if conv_title else "新建对话"
            snippet = message.replace("\n", " ")[:18]
            name = f"{agent.display_name} · {target_label} · {snippet}"

        if self._editing_task is not None:
            return ScheduledTask(
                id=self._editing_task.id,
                name=name,
                agent_type=agent,
                target_mode=mode,
                window_title_hint=window_hint,
                conversation_title=conv_title,
                message=message,
                scheduled_at=scheduled_iso,
                status=TaskStatus.PENDING if enabled else TaskStatus.DISABLED,
                enabled=enabled,
                shutdown_after_complete=shutdown_after,
                shutdown_delay_seconds=shutdown_delay,
                last_error="",
                created_at=self._editing_task.created_at,
                executed_at=None if enabled else self._editing_task.executed_at,
            )

        return ScheduledTask(
            name=name,
            agent_type=agent,
            target_mode=mode,
            window_title_hint=window_hint,
            conversation_title=conv_title,
            message=message,
            scheduled_at=scheduled_iso,
            status=TaskStatus.PENDING if enabled else TaskStatus.DISABLED,
            enabled=enabled,
            shutdown_after_complete=shutdown_after,
            shutdown_delay_seconds=shutdown_delay,
        )
