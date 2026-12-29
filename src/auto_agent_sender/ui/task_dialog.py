from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import threading
from typing import Optional

from PyQt6.QtCore import QDateTime, QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..adapters import get_adapter
from ..cli_engine import get_cli_runner
from ..models import (
    AgentType,
    CLIConversationItem,
    ExecutionMode,
    ScheduledTask,
    TargetMode,
    TaskStatus,
)
from ..storage import TaskStorage


def _format_task_bullets(tasks: list[ScheduledTask], max_items: int = 5) -> str:
    lines = [
        f"  • {t.scheduled_at.replace('T', ' ')}  [{t.execution_mode.short_label} · {t.agent_type.display_name}] {t.name}"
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
    """Run required single/double confirmation prompts for auto-shutdown tasks."""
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


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class _UIScanSignals(QObject):
    conversations_ready = pyqtSignal(list, int, str)


class _CLIScanSignals(QObject):
    history_ready = pyqtSignal(list, str, str)  # (items, exe_path, error)


class _BaseTaskPage(QWidget):
    """Shared schedule/message/option-cards layout helpers; each mode page keeps completely independent widgets."""

    execution_mode: ExecutionMode

    def _build_common_bottom_fields(self, form: QFormLayout, msg_placeholder: str) -> None:
        # Scheduled DateTime + quick presets
        dt_box = QVBoxLayout()
        self.dt_edit = QDateTimeEdit()
        self.dt_edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.dt_edit.setCalendarPopup(True)
        self.dt_edit.setDateTime(QDateTime(datetime.now() + timedelta(minutes=5)))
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
        self.msg_edit.setFixedHeight(104)
        self.msg_edit.setPlaceholderText(msg_placeholder)
        form.addRow("发送内容：", self.msg_edit)

        # Prominent Option Card 1: Enable task
        self.enable_card = QFrame()
        self.enable_card.setObjectName("OptionCardActive")
        self.enable_card.setMinimumHeight(40)
        en_lay = QHBoxLayout(self.enable_card)
        en_lay.setContentsMargins(12, 7, 12, 7)
        self.enabled_check = QCheckBox("启用此定时任务（到点自动执行一次）")
        self.enabled_check.setChecked(True)
        self.enabled_check.toggled.connect(self._update_option_cards)
        en_lay.addWidget(self.enabled_check)
        en_lay.addStretch()
        form.addRow("任务状态：", self.enable_card)

        # Prominent Option Card 2: Auto-shutdown after complete
        self.shutdown_card = QFrame()
        self.shutdown_card.setObjectName("ShutdownCard")
        sd_vbox = QVBoxLayout(self.shutdown_card)
        sd_vbox.setContentsMargins(12, 8, 12, 8)
        sd_vbox.setSpacing(6)

        shutdown_row = QHBoxLayout()
        self.shutdown_check = QCheckBox("任务完成后自动关机")
        self.shutdown_check.setObjectName("ShutdownCheckBox")
        self.shutdown_check.toggled.connect(self._update_option_cards)
        self.lbl_shutdown_delay = QLabel("延迟倒计时：")
        self.lbl_shutdown_delay.setStyleSheet("font-weight: 500;")
        self.shutdown_delay_spin = QSpinBox()
        self.shutdown_delay_spin.setRange(10, 86400)
        self.shutdown_delay_spin.setValue(60)
        self.shutdown_delay_spin.setSingleStep(10)
        self.shutdown_delay_spin.setSuffix(" 秒")
        self.shutdown_delay_spin.setMinimumWidth(116)
        self.shutdown_delay_spin.setMinimumHeight(34)
        self.shutdown_delay_spin.setToolTip("发送成功后等待多少秒执行 Windows 关机（倒计时期间可随时一键取消）")
        shutdown_row.addWidget(self.shutdown_check)
        shutdown_row.addSpacing(14)
        shutdown_row.addWidget(self.lbl_shutdown_delay)
        shutdown_row.addWidget(self.shutdown_delay_spin)
        shutdown_row.addStretch()
        sd_vbox.addLayout(shutdown_row)

        self.shutdown_hint_label = QLabel(
            "注意：开启后保存时将弹窗确认；若后续存在其他待执行任务还将触发二次确认。发送失败或定位演练不会关机。"
        )
        self.shutdown_hint_label.setWordWrap(True)
        self.shutdown_hint_label.setStyleSheet("color: #B45309; font-size: 12px;")
        sd_vbox.addWidget(self.shutdown_hint_label)
        form.addRow("完成后动作：", self.shutdown_card)

        self._update_option_cards()

    def _apply_offset(self, minutes: int) -> None:
        target = datetime.now() + timedelta(minutes=minutes)
        self.dt_edit.setDateTime(QDateTime(target))

    def _update_option_cards(self) -> None:
        en = self.enabled_check.isChecked()
        self.enable_card.setObjectName("OptionCardActive" if en else "OptionCard")
        _repolish(self.enable_card)

        sd = self.shutdown_check.isChecked()
        self.shutdown_card.setObjectName("ShutdownCardActive" if sd else "ShutdownCard")
        _repolish(self.shutdown_card)
        self.lbl_shutdown_delay.setEnabled(sd)
        self.shutdown_delay_spin.setEnabled(sd)
        self.shutdown_hint_label.setVisible(sd)

    def _populate_common(self, task: ScheduledTask) -> None:
        self.name_edit.setText(task.name)
        try:
            dt = datetime.fromisoformat(task.scheduled_at)
            self.dt_edit.setDateTime(QDateTime(dt))
        except Exception:
            self.dt_edit.setDateTime(QDateTime(datetime.now() + timedelta(minutes=5)))
        self.msg_edit.setPlainText(task.message)
        self.enabled_check.setChecked(task.enabled)
        self.shutdown_check.setChecked(task.shutdown_after_complete)
        self.shutdown_delay_spin.setValue(max(10, int(task.shutdown_delay_seconds)))
        self._update_option_cards()


class DesktopUITaskPage(_BaseTaskPage):
    """Independent tab page for pure Windows Desktop UI Automation tasks."""

    execution_mode = ExecutionMode.DESKTOP_UI

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._signals = _UIScanSignals()
        self._signals.conversations_ready.connect(self._on_conversations_ready)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(12)

        # Distinct Desktop UI Mode Banner
        banner = QFrame()
        banner.setObjectName("ModeBannerUI")
        b_lay = QVBoxLayout(banner)
        b_lay.setContentsMargins(12, 9, 12, 9)
        b_lay.setSpacing(2)
        b_title = QLabel("桌面 UI 模拟模式（操作桌面客户端聊天框）")
        b_title.setStyleSheet("font-weight: 700; color: #1D4ED8; font-size: 13px;")
        b_desc = QLabel(
            "模拟人工切换窗口与粘贴发送，直接显示在 Antigravity / Codex 客户端对话框内；Windows 锁屏时自动中止防误发。"
        )
        b_desc.setWordWrap(True)
        b_desc.setStyleSheet("color: #334155; font-size: 12px;")
        b_lay.addWidget(b_title)
        b_lay.addWidget(b_desc)
        root.addWidget(banner)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(11)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("可选，留空将按目标和内容自动命名")
        form.addRow("任务名称：", self.name_edit)

        self.agent_combo = QComboBox()
        for agent in AgentType:
            self.agent_combo.addItem(f"{agent.display_name} 桌面客户端", agent)
        self.agent_combo.currentIndexChanged.connect(self._on_agent_changed)
        form.addRow("目标客户端：", self.agent_combo)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(20)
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

        conv_row = QHBoxLayout()
        self.conv_combo = QComboBox()
        self.conv_combo.setEditable(True)
        self.conv_combo.lineEdit().setPlaceholderText("点击右侧扫描客户端侧边栏对话，或手动输入对话标题")
        self.btn_scan_conv = QPushButton("扫描桌面对话")
        self.btn_scan_conv.clicked.connect(lambda: self.scan_conversations_async(silent_if_no_window=False))
        conv_row.addWidget(self.conv_combo, 1)
        conv_row.addWidget(self.btn_scan_conv)
        form.addRow("目标对话：", conv_row)

        self.scan_hint_label = QLabel("提示：程序会自动匹配当前打开的客户端窗口，请保持左侧对话栏展开。")
        self.scan_hint_label.setStyleSheet("color: #64748B; font-size: 12px;")
        form.addRow("", self.scan_hint_label)

        self._build_common_bottom_fields(
            form,
            msg_placeholder="请输入要发送到桌面聊天框的文字内容（支持中文与多行换行，发送前后自动保护系统剪贴板）",
        )
        root.addLayout(form)

    def current_agent(self) -> AgentType:
        return self.agent_combo.currentData()

    def _on_agent_changed(self) -> None:
        self.conv_combo.clear()
        self.scan_conversations_async(silent_if_no_window=True)

    def _update_mode_fields(self) -> None:
        is_specific = self.radio_specific.isChecked()
        self.conv_combo.setEnabled(is_specific)
        self.btn_scan_conv.setEnabled(is_specific)

    def populate_from_task(self, task: ScheduledTask) -> None:
        idx = self.agent_combo.findData(task.agent_type)
        if idx >= 0:
            self.agent_combo.setCurrentIndex(idx)
        if task.target_mode == TargetMode.NEW_CONVERSATION:
            self.radio_new.setChecked(True)
        else:
            self.radio_specific.setChecked(True)
        self.conv_combo.setEditText(task.conversation_title)
        self._populate_common(task)
        self._update_mode_fields()

    def scan_conversations_async(self, silent_if_no_window: bool = False) -> None:
        agent = self.current_agent()
        self.btn_scan_conv.setEnabled(False)
        self.scan_hint_label.setText(f"正在自动检测 {agent.display_name} 客户端并扫描侧边栏对话...")

        def _safe_emit(items: list, count: int, err: str) -> None:
            try:
                self._signals.conversations_ready.emit(items, count, err)
            except RuntimeError:
                pass

        def _worker() -> None:
            try:
                adapter = get_adapter(agent)
                wins = adapter.discover_windows()
                if not wins:
                    _safe_emit([], 0, "" if silent_if_no_window else "NO_WINDOW")
                    return
                seen: set[str] = set()
                merged = []
                for w in wins:
                    for item in adapter.scan_conversations(w.hwnd):
                        if item.title not in seen:
                            seen.add(item.title)
                            merged.append(item)
                _safe_emit(merged, len(wins), "")
            except Exception as exc:
                _safe_emit([], 0, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_conversations_ready(self, items: list, win_count: int, error: str) -> None:
        self.btn_scan_conv.setEnabled(self.radio_specific.isChecked())
        prev_text = self.conv_combo.currentText().strip()
        self.conv_combo.clear()
        for item in items:
            self.conv_combo.addItem(item.title)
        if prev_text:
            self.conv_combo.setEditText(prev_text)

        agent_name = self.current_agent().display_name
        if error == "NO_WINDOW":
            self.scan_hint_label.setText(
                f"未检测到运行中的 {agent_name} 桌面窗口，请先打开客户端后再扫描，或手动填写对话标题。"
            )
            QMessageBox.information(
                self,
                "未检测到客户端窗口",
                f"当前未检测到运行中的 {agent_name} 桌面客户端窗口。\n"
                "请先打开对应桌面客户端后再点击「扫描桌面对话」，也可以直接手动输入目标对话标题并保存。",
            )
        elif error:
            self.scan_hint_label.setText(f"扫描对话失败：{error}")
        elif win_count == 0:
            self.scan_hint_label.setText(
                f"当前未检测到运行中的 {agent_name} 桌面窗口（可先手动填写并保存，发送前打开即可）。"
            )
        elif items:
            self.scan_hint_label.setText(
                f"已自动检测到 {win_count} 个 {agent_name} 窗口并扫描到 {len(items)} 个可见对话，可直接下拉选择或手动修改。"
            )
        else:
            self.scan_hint_label.setText(
                f"已检测到 {agent_name} 窗口，但未扫描到可见对话。请确认客户端未最小化且左侧会话栏已展开。"
            )

    def validate(self, parent_dialog: QWidget) -> bool:
        if not self.msg_edit.toPlainText().strip():
            QMessageBox.warning(parent_dialog, "内容不能为空", "请输入需要定时发送的文字内容。")
            return False
        if self.radio_specific.isChecked() and not self.conv_combo.currentText().strip():
            QMessageBox.warning(
                parent_dialog,
                "请指定目标对话",
                "已选择「发送到指定对话」，请从列表选择或手动输入对话标题。",
            )
            return False
        return True

    def build_task(self, editing_task: Optional[ScheduledTask]) -> ScheduledTask:
        agent = self.current_agent()
        mode = TargetMode.SPECIFIC_CONVERSATION if self.radio_specific.isChecked() else TargetMode.NEW_CONVERSATION
        conv_title = self.conv_combo.currentText().strip() if mode == TargetMode.SPECIFIC_CONVERSATION else ""
        message = self.msg_edit.toPlainText().strip()
        scheduled_iso = self.dt_edit.dateTime().toPyDateTime().replace(microsecond=0).isoformat(timespec="seconds")
        enabled = self.enabled_check.isChecked()
        shutdown_after = self.shutdown_check.isChecked()
        shutdown_delay = int(self.shutdown_delay_spin.value())

        name = self.name_edit.text().strip()
        if not name:
            target_label = conv_title[:16] if conv_title else "新建对话"
            snippet = message.replace("\n", " ")[:18]
            name = f"{agent.display_name} · {target_label} · {snippet}"

        return ScheduledTask(
            id=editing_task.id if editing_task is not None else None,
            name=name,
            agent_type=agent,
            execution_mode=ExecutionMode.DESKTOP_UI,
            target_mode=mode,
            window_title_hint="",
            conversation_title=conv_title,
            cli_session_id="",
            working_dir="",
            message=message,
            scheduled_at=scheduled_iso,
            status=TaskStatus.PENDING if enabled else TaskStatus.DISABLED,
            enabled=enabled,
            shutdown_after_complete=shutdown_after,
            shutdown_delay_seconds=shutdown_delay,
            last_error="",
            created_at=editing_task.created_at if editing_task is not None else datetime.now().isoformat(timespec="seconds"),
            executed_at=None if enabled else (editing_task.executed_at if editing_task is not None else None),
        )


class CLITaskPage(_BaseTaskPage):
    """Independent tab page for official Antigravity (`agy`) / Codex (`codex`) CLI tasks."""

    execution_mode = ExecutionMode.CLI

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._history_items: list[CLIConversationItem] = []
        self._bound_session_id: str = ""
        self._bound_session_title: str = ""
        self._bound_display_text: str = ""
        self._signals = _CLIScanSignals()
        self._signals.history_ready.connect(self._on_history_ready)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(12)

        # Distinct CLI Mode Banner
        banner = QFrame()
        banner.setObjectName("ModeBannerCLI")
        b_lay = QVBoxLayout(banner)
        b_lay.setContentsMargins(12, 9, 12, 9)
        b_lay.setSpacing(2)
        b_title = QLabel("CLI 命令行请求模式（官方 agy / codex 无头执行）")
        b_title.setStyleSheet("font-weight: 700; color: #047857; font-size: 13px;")
        b_desc = QLabel(
            "直接调用官方本地 CLI 发送请求，不抢占鼠标焦点、锁屏状态也可自动运行，且支持扫描并续聊 CLI 历史对话。"
        )
        b_desc.setWordWrap(True)
        b_desc.setStyleSheet("color: #334155; font-size: 12px;")
        b_lay.addWidget(b_title)
        b_lay.addWidget(b_desc)
        root.addWidget(banner)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(11)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("可选，留空将按 CLI 目标和内容自动命名")
        form.addRow("任务名称：", self.name_edit)

        # CLI target selector + installation badge
        cli_row = QHBoxLayout()
        self.agent_combo = QComboBox()
        self.agent_combo.addItem("Antigravity CLI (agy)", AgentType.ANTIGRAVITY)
        self.agent_combo.addItem("Codex CLI (codex)", AgentType.CODEX)
        self.agent_combo.currentIndexChanged.connect(self._on_agent_changed)
        self.cli_status_badge = QLabel("检测中...")
        self.cli_status_badge.setObjectName("CLIStatusReady")
        cli_row.addWidget(self.agent_combo, 1)
        cli_row.addWidget(self.cli_status_badge)
        form.addRow("目标 CLI：", cli_row)

        # Session mode radio buttons
        mode_row = QHBoxLayout()
        mode_row.setSpacing(20)
        self.radio_specific = QRadioButton("发送到指定历史对话")
        self.radio_new = QRadioButton("新建 CLI 对话")
        self.radio_specific.setChecked(True)
        self.mode_group = QButtonGroup(self)
        self.mode_group.addButton(self.radio_specific)
        self.mode_group.addButton(self.radio_new)
        self.radio_specific.toggled.connect(self._update_mode_fields)
        mode_row.addWidget(self.radio_specific)
        mode_row.addWidget(self.radio_new)
        mode_row.addStretch()
        form.addRow("会话模式：", mode_row)

        # Target CLI history conversation selector + scan button
        conv_row = QHBoxLayout()
        self.conv_combo = QComboBox()
        self.conv_combo.setEditable(True)
        self.conv_combo.lineEdit().setPlaceholderText("点击右侧扫描 CLI 历史记录，或手动输入对话标题 / 会话 UUID")
        self.conv_combo.activated.connect(self._on_history_item_selected)
        self.btn_scan_history = QPushButton("扫描 CLI 历史记录")
        self.btn_scan_history.clicked.connect(lambda: self.scan_history_async(show_popup_on_error=True))
        conv_row.addWidget(self.conv_combo, 1)
        conv_row.addWidget(self.btn_scan_history)
        form.addRow("目标对话：", conv_row)

        self.history_hint_label = QLabel("提示：Codex CLI 与桌面端共用历史会话；Antigravity CLI 历史独立于桌面 App。")
        self.history_hint_label.setStyleSheet("color: #64748B; font-size: 12px;")
        form.addRow("", self.history_hint_label)

        # Optional working directory
        cwd_row = QHBoxLayout()
        self.cwd_edit = QLineEdit()
        self.cwd_edit.setPlaceholderText("可选，留空时续聊沿用原会话目录 / 新建使用默认目录")
        self.btn_browse_cwd = QPushButton("选择目录")
        self.btn_browse_cwd.clicked.connect(self._browse_cwd)
        cwd_row.addWidget(self.cwd_edit, 1)
        cwd_row.addWidget(self.btn_browse_cwd)
        form.addRow("工作目录：", cwd_row)

        self._build_common_bottom_fields(
            form,
            msg_placeholder="请输入要通过官方 CLI 发送给 Agent 的指令内容（支持中文与多行文本，回复摘要将写入执行日志）",
        )
        root.addLayout(form)

    def current_agent(self) -> AgentType:
        return self.agent_combo.currentData()

    def _on_agent_changed(self) -> None:
        self._bound_session_id = ""
        self._bound_session_title = ""
        self._bound_display_text = ""
        self.conv_combo.clear()
        self.scan_history_async(show_popup_on_error=False)

    def _update_mode_fields(self) -> None:
        is_specific = self.radio_specific.isChecked()
        self.conv_combo.setEnabled(is_specific)
        self.btn_scan_history.setEnabled(is_specific)

    def _browse_cwd(self) -> None:
        start_dir = self.cwd_edit.text().strip() or str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "选择 CLI 工作目录", start_dir)
        if chosen:
            self.cwd_edit.setText(chosen)

    def _on_history_item_selected(self, index: int) -> None:
        data = self.conv_combo.itemData(index)
        if isinstance(data, CLIConversationItem):
            self._bound_session_id = data.session_id
            self._bound_session_title = data.title
            self._bound_display_text = self.conv_combo.itemText(index)
            if data.cwd and not self.cwd_edit.text().strip():
                self.cwd_edit.setText(data.cwd)

    def populate_from_task(self, task: ScheduledTask) -> None:
        idx = self.agent_combo.findData(task.agent_type)
        if idx >= 0:
            self.agent_combo.setCurrentIndex(idx)
        if task.target_mode == TargetMode.NEW_CONVERSATION:
            self.radio_new.setChecked(True)
        else:
            self.radio_specific.setChecked(True)
        self._bound_session_id = task.cli_session_id
        self._bound_session_title = task.conversation_title
        display = (
            f"{task.conversation_title} ({task.cli_session_id[:8]})"
            if task.conversation_title and task.cli_session_id
            else (task.conversation_title or task.cli_session_id)
        )
        self._bound_display_text = display
        self.conv_combo.setEditText(display)
        self.cwd_edit.setText(task.working_dir)
        self._populate_common(task)
        self._update_mode_fields()

    def scan_history_async(self, show_popup_on_error: bool = False) -> None:
        agent = self.current_agent()
        self.btn_scan_history.setEnabled(False)
        self.history_hint_label.setText(f"正在检测 {agent.display_name} CLI 并读取历史对话列表...")

        def _safe_emit(items: list, exe: str, err: str) -> None:
            try:
                self._signals.history_ready.emit(items, exe, err)
            except RuntimeError:
                pass

        def _worker() -> None:
            try:
                runner = get_cli_runner(agent)
                exe = runner.find_executable() or ""
                if not exe:
                    _safe_emit([], "", "CLI_NOT_FOUND" if show_popup_on_error else "")
                    return
                items = runner.list_history(limit=80)
                _safe_emit(items, exe, "")
            except Exception as exc:
                _safe_emit([], "", str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_history_ready(self, items: list, exe_path: str, error: str) -> None:
        self.btn_scan_history.setEnabled(self.radio_specific.isChecked())
        self._history_items = items

        if exe_path:
            self.cli_status_badge.setText(f"已就绪 ({Path(exe_path).name})")
            self.cli_status_badge.setObjectName("CLIStatusReady")
        else:
            self.cli_status_badge.setText("未检测到 CLI")
            self.cli_status_badge.setObjectName("CLIStatusMissing")
        _repolish(self.cli_status_badge)

        prev_text = self.conv_combo.currentText().strip()
        self.conv_combo.blockSignals(True)
        self.conv_combo.clear()
        matched_idx = -1
        for i, item in enumerate(items):
            self.conv_combo.addItem(item.display_label(), item)
            if self._bound_session_id and item.session_id.lower() == self._bound_session_id.lower():
                matched_idx = i
        if matched_idx >= 0:
            self.conv_combo.setCurrentIndex(matched_idx)
            self._bound_display_text = self.conv_combo.itemText(matched_idx)
        elif prev_text:
            self.conv_combo.setEditText(prev_text)
        self.conv_combo.blockSignals(False)

        agent = self.current_agent()
        note = (
            "Codex CLI 与桌面端共用会话历史"
            if agent == AgentType.CODEX
            else "Antigravity CLI 历史记录独立于桌面 App"
        )
        if error == "CLI_NOT_FOUND":
            self.history_hint_label.setText(f"未在本机检测到 {agent.display_name} 官方 CLI 可执行文件。")
            QMessageBox.warning(
                self,
                "未检测到官方 CLI",
                f"未在本机找到 {agent.display_name} CLI。\n"
                "请确认已安装并登录官方 CLI（agy 或 codex）后再使用 CLI 请求模式。",
            )
        elif error:
            self.history_hint_label.setText(f"扫描 CLI 历史失败：{error}")
        elif not exe_path:
            self.history_hint_label.setText(f"未检测到 {agent.display_name} CLI，请先安装并登录官方 CLI。")
        elif items:
            self.history_hint_label.setText(f"已扫描到 {len(items)} 条 CLI 历史对话（按最新排序；{note}）。")
        else:
            self.history_hint_label.setText(f"未扫描到历史记录（可改选「新建 CLI 对话」；{note}）。")

    def validate(self, parent_dialog: QWidget) -> bool:
        if not self.msg_edit.toPlainText().strip():
            QMessageBox.warning(parent_dialog, "内容不能为空", "请输入需要通过 CLI 发送的文字内容。")
            return False
        if self.radio_specific.isChecked() and not self.conv_combo.currentText().strip():
            QMessageBox.warning(
                parent_dialog,
                "请指定历史对话",
                "已选择「发送到指定历史对话」，请从扫描列表选择或输入目标对话标题 / 会话 UUID。",
            )
            return False
        cwd = self.cwd_edit.text().strip()
        if cwd and not Path(cwd).is_dir():
            QMessageBox.warning(parent_dialog, "工作目录不存在", f"指定的工作目录不存在：\n{cwd}")
            return False
        return True

    def build_task(self, editing_task: Optional[ScheduledTask]) -> ScheduledTask:
        agent = self.current_agent()
        mode = TargetMode.SPECIFIC_CONVERSATION if self.radio_specific.isChecked() else TargetMode.NEW_CONVERSATION
        message = self.msg_edit.toPlainText().strip()
        scheduled_iso = self.dt_edit.dateTime().toPyDateTime().replace(microsecond=0).isoformat(timespec="seconds")
        enabled = self.enabled_check.isChecked()
        shutdown_after = self.shutdown_check.isChecked()
        shutdown_delay = int(self.shutdown_delay_spin.value())
        working_dir = self.cwd_edit.text().strip()

        conv_title = ""
        session_id = ""
        if mode == TargetMode.SPECIFIC_CONVERSATION:
            raw_text = self.conv_combo.currentText().strip()
            # Keep bound UUID if user didn't overwrite the selected combo entry
            if self._bound_session_id and raw_text == self._bound_display_text:
                session_id = self._bound_session_id
                conv_title = self._bound_session_title or raw_text
            else:
                # Check if current index matches an item in dropdown
                idx = self.conv_combo.currentIndex()
                item_data = self.conv_combo.itemData(idx) if idx >= 0 else None
                if isinstance(item_data, CLIConversationItem) and self.conv_combo.itemText(idx) == raw_text:
                    session_id = item_data.session_id
                    conv_title = item_data.title
                else:
                    conv_title = raw_text
                    session_id = ""

        name = self.name_edit.text().strip()
        if not name:
            target_label = (conv_title or session_id)[:16] if mode == TargetMode.SPECIFIC_CONVERSATION else "新建CLI对话"
            snippet = message.replace("\n", " ")[:18]
            name = f"[CLI] {agent.display_name} · {target_label} · {snippet}"

        return ScheduledTask(
            id=editing_task.id if editing_task is not None else None,
            name=name,
            agent_type=agent,
            execution_mode=ExecutionMode.CLI,
            target_mode=mode,
            window_title_hint="",
            conversation_title=conv_title,
            cli_session_id=session_id,
            working_dir=working_dir,
            message=message,
            scheduled_at=scheduled_iso,
            status=TaskStatus.PENDING if enabled else TaskStatus.DISABLED,
            enabled=enabled,
            shutdown_after_complete=shutdown_after,
            shutdown_delay_seconds=shutdown_delay,
            last_error="",
            created_at=editing_task.created_at if editing_task is not None else datetime.now().isoformat(timespec="seconds"),
            executed_at=None if enabled else (editing_task.executed_at if editing_task is not None else None),
        )


class TaskDialog(QDialog):
    """Dual-mode task dialog styled like two independent browser tabs (Desktop UI vs Official CLI)."""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        task: Optional[ScheduledTask] = None,
        storage: Optional[TaskStorage] = None,
    ) -> None:
        super().__init__(parent)
        self._editing_task = task
        self._storage = storage
        self._cli_scanned_once = False

        self.setWindowTitle("编辑定时任务" if task else "新建定时任务")
        self.setMinimumWidth(680)
        self._build_ui()

        if task is not None:
            if task.execution_mode == ExecutionMode.CLI:
                self.cli_page.populate_from_task(task)
                self.switch_mode(ExecutionMode.CLI)
            else:
                self.ui_page.populate_from_task(task)
                self.switch_mode(ExecutionMode.DESKTOP_UI)
        else:
            self.switch_mode(ExecutionMode.DESKTOP_UI)

        self.ui_page.scan_conversations_async(silent_if_no_window=True)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top browser-like tab bar
        tab_strip = QWidget()
        tab_strip.setObjectName("BrowserTabStrip")
        strip_lay = QHBoxLayout(tab_strip)
        strip_lay.setContentsMargins(14, 10, 14, 0)
        strip_lay.setSpacing(6)

        self.tab_btn_ui = QPushButton("桌面 UI 模拟")
        self.tab_btn_ui.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tab_btn_ui.clicked.connect(lambda: self.switch_mode(ExecutionMode.DESKTOP_UI))

        self.tab_btn_cli = QPushButton("CLI 命令行请求")
        self.tab_btn_cli.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tab_btn_cli.clicked.connect(lambda: self.switch_mode(ExecutionMode.CLI))

        strip_lay.addWidget(self.tab_btn_ui)
        strip_lay.addWidget(self.tab_btn_cli)
        strip_lay.addStretch()

        hint_lbl = QLabel("两个标签页相互独立，保存时仅提交当前页面")
        hint_lbl.setStyleSheet("color: #64748B; font-size: 12px; padding-bottom: 6px;")
        strip_lay.addWidget(hint_lbl)
        root.addWidget(tab_strip)

        # Independent page host (QStackedWidget)
        page_host = QFrame()
        page_host.setObjectName("BrowserPageHost")
        host_lay = QVBoxLayout(page_host)
        host_lay.setContentsMargins(0, 0, 0, 0)
        host_lay.setSpacing(0)

        self.stack = QStackedWidget()
        self.ui_page = DesktopUITaskPage(self)
        self.cli_page = CLITaskPage(self)
        self.stack.addWidget(self.ui_page)
        self.stack.addWidget(self.cli_page)
        host_lay.addWidget(self.stack)
        root.addWidget(page_host, 1)

        # Bottom action footer
        footer = QFrame()
        footer.setObjectName("DialogFooter")
        f_lay = QHBoxLayout(footer)
        f_lay.setContentsMargins(18, 12, 18, 12)

        self.mode_footer_label = QLabel("")
        self.mode_footer_label.setStyleSheet("font-weight: 600; font-size: 12px;")
        f_lay.addWidget(self.mode_footer_label)
        f_lay.addStretch()

        self.btn_save = QPushButton("保存桌面 UI 任务")
        self.btn_save.setObjectName("PrimaryButton")
        self.btn_save.clicked.connect(self._on_accept)

        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.clicked.connect(self.reject)

        f_lay.addWidget(self.btn_save)
        f_lay.addWidget(self.btn_cancel)
        root.addWidget(footer)

    def current_mode(self) -> ExecutionMode:
        return ExecutionMode.CLI if self.stack.currentWidget() is self.cli_page else ExecutionMode.DESKTOP_UI

    def active_page(self) -> _BaseTaskPage:
        return self.cli_page if self.current_mode() == ExecutionMode.CLI else self.ui_page

    def switch_mode(self, mode: ExecutionMode) -> None:
        if mode == ExecutionMode.CLI:
            self.stack.setCurrentWidget(self.cli_page)
            self.tab_btn_ui.setObjectName("BrowserTabUIInactive")
            self.tab_btn_cli.setObjectName("BrowserTabCLIActive")
            self.btn_save.setText("保存 CLI 任务")
            self.btn_save.setObjectName("CLIPrimaryButton")
            self.mode_footer_label.setText("当前页面：CLI 命令行请求（官方无头执行，支持锁屏后台运行）")
            self.mode_footer_label.setStyleSheet("font-weight: 600; font-size: 12px; color: #047857;")
            if not self._cli_scanned_once:
                self._cli_scanned_once = True
                self.cli_page.scan_history_async(show_popup_on_error=False)
        else:
            self.stack.setCurrentWidget(self.ui_page)
            self.tab_btn_ui.setObjectName("BrowserTabUIActive")
            self.tab_btn_cli.setObjectName("BrowserTabCLIInactive")
            self.btn_save.setText("保存桌面 UI 任务")
            self.btn_save.setObjectName("PrimaryButton")
            self.mode_footer_label.setText("当前页面：桌面 UI 模拟（操作桌面客户端聊天框，锁屏自动中止）")
            self.mode_footer_label.setStyleSheet("font-weight: 600; font-size: 12px; color: #1D4ED8;")

        _repolish(self.tab_btn_ui)
        _repolish(self.tab_btn_cli)
        _repolish(self.btn_save)

    def _on_accept(self) -> None:
        page = self.active_page()
        if not page.validate(self):
            return

        scheduled_iso = page.dt_edit.dateTime().toPyDateTime().replace(microsecond=0).isoformat(timespec="seconds")
        editing_id = self._editing_task.id if self._editing_task is not None else None

        ok = confirm_shutdown_settings(
            parent=self,
            storage=self._storage,
            scheduled_iso=scheduled_iso,
            delay_seconds=page.shutdown_delay_spin.value(),
            enabled=page.enabled_check.isChecked(),
            shutdown_enabled=page.shutdown_check.isChecked(),
            exclude_task_id=editing_id,
        )
        if not ok:
            return

        self.accept()

    def build_task(self) -> ScheduledTask:
        return self.active_page().build_task(self._editing_task)
