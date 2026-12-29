from __future__ import annotations

from contextlib import contextmanager
import sqlite3
import threading
from pathlib import Path
from typing import Iterator, Optional

from .models import (
    AgentType,
    ExecutionLog,
    ExecutionMode,
    ScheduledTask,
    TargetMode,
    TaskStatus,
    now_iso,
)


class TaskStorage:
    """Thread-safe local SQLite storage for scheduled tasks and execution logs."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    agent_type TEXT NOT NULL,
                    execution_mode TEXT NOT NULL DEFAULT 'desktop_ui',
                    target_mode TEXT NOT NULL,
                    window_title_hint TEXT NOT NULL DEFAULT '',
                    conversation_title TEXT NOT NULL DEFAULT '',
                    cli_session_id TEXT NOT NULL DEFAULT '',
                    working_dir TEXT NOT NULL DEFAULT '',
                    message TEXT NOT NULL,
                    scheduled_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    shutdown_after_complete INTEGER NOT NULL DEFAULT 0,
                    shutdown_delay_seconds INTEGER NOT NULL DEFAULT 60,
                    last_error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    executed_at TEXT
                )
                """
            )
            # Seamless schema migration for v0.1 / v0.2 databases
            task_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(tasks)").fetchall()
            }
            migrations_tasks = [
                ("shutdown_after_complete", "INTEGER NOT NULL DEFAULT 0"),
                ("shutdown_delay_seconds", "INTEGER NOT NULL DEFAULT 60"),
                ("execution_mode", "TEXT NOT NULL DEFAULT 'desktop_ui'"),
                ("cli_session_id", "TEXT NOT NULL DEFAULT ''"),
                ("working_dir", "TEXT NOT NULL DEFAULT ''"),
            ]
            for col_name, col_def in migrations_tasks:
                if col_name not in task_cols:
                    conn.execute(f"ALTER TABLE tasks ADD COLUMN {col_name} {col_def}")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS execution_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER,
                    task_name TEXT NOT NULL,
                    agent_type TEXT NOT NULL,
                    execution_mode TEXT NOT NULL DEFAULT 'desktop_ui',
                    target_mode TEXT NOT NULL,
                    target_window TEXT NOT NULL DEFAULT '',
                    target_conversation TEXT NOT NULL DEFAULT '',
                    message_preview TEXT NOT NULL DEFAULT '',
                    success INTEGER NOT NULL,
                    dry_run INTEGER NOT NULL DEFAULT 0,
                    error_code TEXT NOT NULL DEFAULT '',
                    detail TEXT NOT NULL DEFAULT '',
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    executed_at TEXT NOT NULL
                )
                """
            )
            log_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(execution_logs)").fetchall()
            }
            if "execution_mode" not in log_cols:
                conn.execute(
                    "ALTER TABLE execution_logs ADD COLUMN execution_mode TEXT NOT NULL DEFAULT 'desktop_ui'"
                )

            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_tasks_due ON tasks (status, enabled, scheduled_at)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_logs_time ON execution_logs (executed_at DESC)"
            )

    @staticmethod
    def _row_to_task(row: sqlite3.Row) -> ScheduledTask:
        keys = row.keys()
        raw_mode = row["execution_mode"] if "execution_mode" in keys else ExecutionMode.DESKTOP_UI.value
        try:
            exec_mode = ExecutionMode(raw_mode)
        except ValueError:
            exec_mode = ExecutionMode.DESKTOP_UI
        return ScheduledTask(
            id=row["id"],
            name=row["name"],
            agent_type=AgentType(row["agent_type"]),
            execution_mode=exec_mode,
            target_mode=TargetMode(row["target_mode"]),
            window_title_hint=row["window_title_hint"],
            conversation_title=row["conversation_title"],
            cli_session_id=row["cli_session_id"] if "cli_session_id" in keys else "",
            working_dir=row["working_dir"] if "working_dir" in keys else "",
            message=row["message"],
            scheduled_at=row["scheduled_at"],
            status=TaskStatus(row["status"]),
            enabled=bool(row["enabled"]),
            shutdown_after_complete=bool(row["shutdown_after_complete"])
            if "shutdown_after_complete" in keys
            else False,
            shutdown_delay_seconds=int(row["shutdown_delay_seconds"])
            if "shutdown_delay_seconds" in keys
            else 60,
            last_error=row["last_error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            executed_at=row["executed_at"],
        )

    @staticmethod
    def _row_to_log(row: sqlite3.Row) -> ExecutionLog:
        keys = row.keys()
        return ExecutionLog(
            id=row["id"],
            task_id=row["task_id"],
            task_name=row["task_name"],
            agent_type=row["agent_type"],
            execution_mode=row["execution_mode"] if "execution_mode" in keys else ExecutionMode.DESKTOP_UI.value,
            target_mode=row["target_mode"],
            target_window=row["target_window"],
            target_conversation=row["target_conversation"],
            message_preview=row["message_preview"],
            success=bool(row["success"]),
            dry_run=bool(row["dry_run"]),
            error_code=row["error_code"],
            detail=row["detail"],
            duration_ms=row["duration_ms"],
            executed_at=row["executed_at"],
        )

    def create_task(self, task: ScheduledTask) -> ScheduledTask:
        ts = now_iso()
        task.created_at = ts
        task.updated_at = ts
        if not task.enabled and task.status == TaskStatus.PENDING:
            task.status = TaskStatus.DISABLED
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO tasks (
                    name, agent_type, execution_mode, target_mode, window_title_hint,
                    conversation_title, cli_session_id, working_dir, message, scheduled_at,
                    status, enabled, shutdown_after_complete, shutdown_delay_seconds,
                    last_error, created_at, updated_at, executed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task.name,
                    task.agent_type.value,
                    task.execution_mode.value,
                    task.target_mode.value,
                    task.window_title_hint,
                    task.conversation_title,
                    task.cli_session_id,
                    task.working_dir,
                    task.message,
                    task.scheduled_at,
                    task.status.value,
                    int(task.enabled),
                    int(task.shutdown_after_complete),
                    int(task.shutdown_delay_seconds),
                    task.last_error,
                    task.created_at,
                    task.updated_at,
                    task.executed_at,
                ),
            )
            task.id = cur.lastrowid
        return task

    def update_task(self, task: ScheduledTask) -> ScheduledTask:
        if task.id is None:
            raise ValueError("Task id is required for update")
        task.updated_at = now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE tasks SET
                    name = ?, agent_type = ?, execution_mode = ?, target_mode = ?,
                    window_title_hint = ?, conversation_title = ?, cli_session_id = ?,
                    working_dir = ?, message = ?, scheduled_at = ?, status = ?, enabled = ?,
                    shutdown_after_complete = ?, shutdown_delay_seconds = ?,
                    last_error = ?, updated_at = ?, executed_at = ?
                WHERE id = ?
                """,
                (
                    task.name,
                    task.agent_type.value,
                    task.execution_mode.value,
                    task.target_mode.value,
                    task.window_title_hint,
                    task.conversation_title,
                    task.cli_session_id,
                    task.working_dir,
                    task.message,
                    task.scheduled_at,
                    task.status.value,
                    int(task.enabled),
                    int(task.shutdown_after_complete),
                    int(task.shutdown_delay_seconds),
                    task.last_error,
                    task.updated_at,
                    task.executed_at,
                    task.id,
                ),
            )
        return task

    def find_subsequent_pending_tasks(
        self, scheduled_at: str, exclude_task_id: Optional[int] = None
    ) -> list[ScheduledTask]:
        """Find enabled PENDING tasks scheduled at or after `scheduled_at`."""
        with self._lock, self._connect() as conn:
            if exclude_task_id is not None:
                rows = conn.execute(
                    """
                    SELECT * FROM tasks
                    WHERE status = ? AND enabled = 1 AND scheduled_at >= ? AND id != ?
                    ORDER BY scheduled_at ASC, id ASC
                    """,
                    (TaskStatus.PENDING.value, scheduled_at, exclude_task_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM tasks
                    WHERE status = ? AND enabled = 1 AND scheduled_at >= ?
                    ORDER BY scheduled_at ASC, id ASC
                    """,
                    (TaskStatus.PENDING.value, scheduled_at),
                ).fetchall()
            return [self._row_to_task(r) for r in rows]

    def find_preceding_shutdown_tasks(
        self, scheduled_at: str, exclude_task_id: Optional[int] = None
    ) -> list[ScheduledTask]:
        """Find enabled PENDING tasks with shutdown enabled scheduled at or before `scheduled_at`."""
        with self._lock, self._connect() as conn:
            if exclude_task_id is not None:
                rows = conn.execute(
                    """
                    SELECT * FROM tasks
                    WHERE status = ? AND enabled = 1 AND shutdown_after_complete = 1
                      AND scheduled_at <= ? AND id != ?
                    ORDER BY scheduled_at ASC, id ASC
                    """,
                    (TaskStatus.PENDING.value, scheduled_at, exclude_task_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM tasks
                    WHERE status = ? AND enabled = 1 AND shutdown_after_complete = 1
                      AND scheduled_at <= ?
                    ORDER BY scheduled_at ASC, id ASC
                    """,
                    (TaskStatus.PENDING.value, scheduled_at),
                ).fetchall()
            return [self._row_to_task(r) for r in rows]

    def get_task(self, task_id: int) -> Optional[ScheduledTask]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            return self._row_to_task(row) if row else None

    def list_tasks(self, status_filter: Optional[TaskStatus] = None) -> list[ScheduledTask]:
        with self._lock, self._connect() as conn:
            if status_filter is not None:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE status = ? ORDER BY scheduled_at ASC, id DESC",
                    (status_filter.value,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'running' THEN 1 WHEN 'disabled' THEN 2 WHEN 'failed' THEN 3 ELSE 4 END, scheduled_at ASC, id DESC"
                ).fetchall()
            return [self._row_to_task(r) for r in rows]

    def delete_task(self, task_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))

    def set_task_enabled(self, task_id: int, enabled: bool) -> Optional[ScheduledTask]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not row:
                return None
            task = self._row_to_task(row)
            task.enabled = enabled
            if not enabled and task.status == TaskStatus.PENDING:
                task.status = TaskStatus.DISABLED
            elif enabled and task.status in (TaskStatus.DISABLED, TaskStatus.FAILED):
                task.status = TaskStatus.PENDING
                task.last_error = ""
            task.updated_at = now_iso()
            conn.execute(
                "UPDATE tasks SET enabled = ?, status = ?, last_error = ?, updated_at = ? WHERE id = ?",
                (int(task.enabled), task.status.value, task.last_error, task.updated_at, task_id),
            )
            return task

    def recover_stale_running_tasks(self) -> int:
        """If the app crashed mid-run, mark stale RUNNING tasks as FAILED instead of re-sending blindly."""
        ts = now_iso()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE tasks
                SET status = ?, last_error = ?, updated_at = ?
                WHERE status = ?
                """,
                (
                    TaskStatus.FAILED.value,
                    "程序上次异常退出时任务正处于执行中，为防止重复发送已自动标记失败",
                    ts,
                    TaskStatus.RUNNING.value,
                ),
            )
            return cur.rowcount

    def claim_due_tasks(self, current_iso: str) -> list[ScheduledTask]:
        """Atomically transition due PENDING+enabled tasks to RUNNING so they cannot fire twice."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM tasks
                WHERE status = ? AND enabled = 1 AND scheduled_at <= ?
                ORDER BY scheduled_at ASC, id ASC
                """,
                (TaskStatus.PENDING.value, current_iso),
            ).fetchall()
            if not rows:
                return []
            ts = now_iso()
            claimed: list[ScheduledTask] = []
            for row in rows:
                cur = conn.execute(
                    "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ? AND status = ?",
                    (TaskStatus.RUNNING.value, ts, row["id"], TaskStatus.PENDING.value),
                )
                if cur.rowcount == 1:
                    task = self._row_to_task(row)
                    task.status = TaskStatus.RUNNING
                    task.updated_at = ts
                    claimed.append(task)
            return claimed

    def mark_task_result(
        self, task_id: int, success: bool, error_message: str = ""
    ) -> Optional[ScheduledTask]:
        ts = now_iso()
        new_status = TaskStatus.COMPLETED if success else TaskStatus.FAILED
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE tasks
                SET status = ?, last_error = ?, executed_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_status.value, "" if success else error_message, ts, ts, task_id),
            )
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            return self._row_to_task(row) if row else None

    def add_log(self, log: ExecutionLog) -> ExecutionLog:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO execution_logs (
                    task_id, task_name, agent_type, execution_mode, target_mode,
                    target_window, target_conversation, message_preview, success,
                    dry_run, error_code, detail, duration_ms, executed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    log.task_id,
                    log.task_name,
                    log.agent_type,
                    log.execution_mode,
                    log.target_mode,
                    log.target_window,
                    log.target_conversation,
                    log.message_preview,
                    int(log.success),
                    int(log.dry_run),
                    log.error_code,
                    log.detail,
                    log.duration_ms,
                    log.executed_at,
                ),
            )
            log.id = cur.lastrowid
        return log

    def list_logs(self, limit: int = 200) -> list[ExecutionLog]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM execution_logs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._row_to_log(r) for r in rows]

    def clear_logs(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM execution_logs")
