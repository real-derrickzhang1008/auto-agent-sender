from __future__ import annotations

from datetime import datetime
import threading
import time
from typing import Callable, Optional

from .adapters import get_adapter
from .adapters.base import BaseAgentAdapter
from .cli_engine import BaseCLIRunner, get_cli_runner
from .models import (
    AgentType,
    ExecutionLog,
    ExecutionMode,
    ScheduledTask,
    SendResult,
    now_iso,
)
from .storage import TaskStorage
from .win32_utils import schedule_system_shutdown


class TaskScheduler:
    """Background single-shot scheduler with serialized execution and strict logging."""

    def __init__(
        self,
        storage: TaskStorage,
        adapter_resolver: Callable[[AgentType], BaseAgentAdapter] = get_adapter,
        cli_runner_resolver: Callable[[AgentType], BaseCLIRunner] = get_cli_runner,
        shutdown_handler: Callable[[int, str], tuple[bool, str]] = schedule_system_shutdown,
        on_task_finished: Optional[Callable[[ScheduledTask, ExecutionLog, SendResult], None]] = None,
        on_state_changed: Optional[Callable[[], None]] = None,
        poll_interval_s: float = 1.0,
    ) -> None:
        self.storage = storage
        self._adapter_resolver = adapter_resolver
        self._cli_runner_resolver = cli_runner_resolver
        self._shutdown_handler = shutdown_handler
        self._on_task_finished = on_task_finished
        self._on_state_changed = on_state_changed
        self.poll_interval_s = poll_interval_s

        self._stop_event = threading.Event()
        self._paused = False
        self._thread: Optional[threading.Thread] = None
        self._exec_lock = threading.Lock()

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._paused

    @property
    def is_paused(self) -> bool:
        return self._paused

    def start(self) -> None:
        self.storage.recover_stale_running_tasks()
        if self._thread is not None and self._thread.is_alive():
            self._paused = False
            return
        self._stop_event.clear()
        self._paused = False
        self._thread = threading.Thread(target=self._run_loop, name="TaskScheduler", daemon=True)
        self._thread.start()

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            if not self._paused:
                try:
                    self.tick_once()
                except Exception:
                    pass
            self._stop_event.wait(self.poll_interval_s)

    def tick_once(self, current_dt: Optional[datetime] = None) -> list[SendResult]:
        """Check due single-shot tasks and execute them sequentially."""
        now_str = (current_dt or datetime.now()).isoformat(timespec="seconds")
        due_tasks = self.storage.claim_due_tasks(now_str)
        if not due_tasks:
            return []

        if self._on_state_changed:
            self._on_state_changed()

        results: list[SendResult] = []
        for task in due_tasks:
            res = self._execute_claimed_task(task)
            results.append(res)
        return results

    def run_task_now(self, task: ScheduledTask, dry_run: bool = False) -> tuple[SendResult, ExecutionLog]:
        """Run a task immediately via its configured mode (Desktop UI or official CLI)."""
        with self._exec_lock:
            try:
                if task.execution_mode == ExecutionMode.CLI:
                    runner = self._cli_runner_resolver(task.agent_type)
                    result = runner.execute_send(task, dry_run=dry_run)
                else:
                    adapter = self._adapter_resolver(task.agent_type)
                    result = adapter.execute_send(task, dry_run=dry_run)
            except Exception as exc:
                result = SendResult(
                    success=False,
                    dry_run=dry_run,
                    error_code="UNEXPECTED_ERROR",
                    detail=f"执行异常：{exc}",
                )

            if task.shutdown_after_complete:
                if dry_run:
                    result.detail += "（定位演练不触发自动关机）"
                elif result.success:
                    delay = max(10, int(task.shutdown_delay_seconds))
                    ok, shutdown_msg = self._shutdown_handler(
                        delay,
                        f"Auto Agent Sender: 任务「{task.name}」已发送完成，系统将在 {delay} 秒后自动关机",
                    )
                    if ok:
                        result.shutdown_scheduled = True
                        result.shutdown_delay_seconds = delay
                        result.detail += f"；{shutdown_msg}"
                    else:
                        result.detail += f"；但触发自动关机失败：{shutdown_msg}"
                else:
                    result.detail += "（因本次发送未成功，未触发自动关机）"

            preview = task.message.replace("\r", " ").replace("\n", " ")[:120]
            log = ExecutionLog(
                task_id=task.id,
                task_name=task.name,
                agent_type=task.agent_type.value,
                execution_mode=task.execution_mode.value,
                target_mode=task.target_mode.value,
                target_window=result.matched_window or task.window_title_hint,
                target_conversation=result.matched_conversation or task.conversation_title or task.cli_session_id,
                message_preview=preview,
                success=result.success,
                dry_run=dry_run,
                error_code=result.error_code,
                detail=result.detail,
                duration_ms=result.duration_ms,
                executed_at=now_iso(),
            )
            self.storage.add_log(log)

            updated_task = task
            if not dry_run and task.id is not None:
                refreshed = self.storage.mark_task_result(
                    task.id,
                    success=result.success,
                    error_message="" if result.success else result.detail,
                )
                if refreshed is not None:
                    updated_task = refreshed

        if self._on_task_finished:
            self._on_task_finished(updated_task, log, result)
        if self._on_state_changed:
            self._on_state_changed()
        return result, log

    def _execute_claimed_task(self, task: ScheduledTask) -> SendResult:
        result, _ = self.run_task_now(task, dry_run=False)
        time.sleep(0.3)
        return result
