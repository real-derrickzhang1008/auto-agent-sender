from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class AgentType(str, Enum):
    ANTIGRAVITY = "antigravity"
    CODEX = "codex"

    @property
    def display_name(self) -> str:
        return {
            AgentType.ANTIGRAVITY: "Antigravity",
            AgentType.CODEX: "Codex",
        }[self]


class ExecutionMode(str, Enum):
    DESKTOP_UI = "desktop_ui"
    CLI = "cli"

    @property
    def display_name(self) -> str:
        return {
            ExecutionMode.DESKTOP_UI: "桌面 UI 模拟",
            ExecutionMode.CLI: "CLI 请求",
        }[self]

    @property
    def short_label(self) -> str:
        return {
            ExecutionMode.DESKTOP_UI: "桌面 UI",
            ExecutionMode.CLI: "CLI",
        }[self]


class TargetMode(str, Enum):
    SPECIFIC_CONVERSATION = "specific_conversation"
    NEW_CONVERSATION = "new_conversation"

    @property
    def display_name(self) -> str:
        return {
            TargetMode.SPECIFIC_CONVERSATION: "发送到指定对话",
            TargetMode.NEW_CONVERSATION: "新建对话",
        }[self]


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    DISABLED = "disabled"

    @property
    def display_name(self) -> str:
        return {
            TaskStatus.PENDING: "待执行",
            TaskStatus.RUNNING: "执行中",
            TaskStatus.COMPLETED: "已完成",
            TaskStatus.FAILED: "失败",
            TaskStatus.DISABLED: "已停用",
        }[self]


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


@dataclass
class ScheduledTask:
    name: str
    agent_type: AgentType
    target_mode: TargetMode
    message: str
    scheduled_at: str
    execution_mode: ExecutionMode = ExecutionMode.DESKTOP_UI
    window_title_hint: str = ""
    conversation_title: str = ""
    cli_session_id: str = ""
    working_dir: str = ""
    status: TaskStatus = TaskStatus.PENDING
    enabled: bool = True
    shutdown_after_complete: bool = False
    shutdown_delay_seconds: int = 60
    last_error: str = ""
    id: Optional[int] = None
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)
    executed_at: Optional[str] = None

    def target_summary(self) -> str:
        if self.target_mode == TargetMode.NEW_CONVERSATION:
            base = "新建 CLI 对话" if self.execution_mode == ExecutionMode.CLI else "新建对话"
        else:
            label = self.conversation_title or self.cli_session_id or "(未填写)"
            if self.execution_mode == ExecutionMode.CLI and self.cli_session_id and self.conversation_title:
                base = f"对话: {self.conversation_title} ({self.cli_session_id[:8]})"
            else:
                base = f"对话: {label}"
        if self.execution_mode == ExecutionMode.DESKTOP_UI and self.window_title_hint:
            return f"{base} [{self.window_title_hint}]"
        return base

    def post_action_summary(self) -> str:
        if self.shutdown_after_complete:
            return f"完成后关机 ({self.shutdown_delay_seconds}s)"
        return "-"


@dataclass
class ExecutionLog:
    task_name: str
    agent_type: str
    target_mode: str
    target_window: str
    target_conversation: str
    message_preview: str
    success: bool
    execution_mode: str = ExecutionMode.DESKTOP_UI.value
    dry_run: bool = False
    error_code: str = ""
    detail: str = ""
    duration_ms: int = 0
    executed_at: str = field(default_factory=now_iso)
    task_id: Optional[int] = None
    id: Optional[int] = None


@dataclass
class WindowInfo:
    hwnd: int
    pid: int
    process_name: str
    title: str
    class_name: str
    is_minimized: bool
    rect: tuple[int, int, int, int]  # (left, top, right, bottom)
    executable_path: str = ""

    @property
    def width(self) -> int:
        return max(0, self.rect[2] - self.rect[0])

    @property
    def height(self) -> int:
        return max(0, self.rect[3] - self.rect[1])


@dataclass
class ConversationItem:
    title: str
    control_type: str
    class_name: str
    rect: tuple[int, int, int, int]


@dataclass
class CLIConversationItem:
    session_id: str
    title: str
    updated_at: str = ""
    cwd: str = ""
    status: str = ""

    def display_label(self) -> str:
        short_id = self.session_id[:8] if self.session_id else ""
        title_text = self.title.strip() or "(无标题)"
        if len(title_text) > 54:
            title_text = title_text[:54] + "…"
        prefix = f"[{self.updated_at}] " if self.updated_at else ""
        suffix = f" ({short_id})" if short_id else ""
        return f"{prefix}{title_text}{suffix}"


@dataclass
class SendResult:
    success: bool
    dry_run: bool = False
    error_code: str = ""
    detail: str = ""
    matched_window: str = ""
    matched_conversation: str = ""
    duration_ms: int = 0
    shutdown_scheduled: bool = False
    shutdown_delay_seconds: int = 0
