from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from auto_agent_sender.adapters.antigravity import AntigravityAdapter
from auto_agent_sender.models import (
    AgentType,
    ScheduledTask,
    SendResult,
    TargetMode,
    TaskStatus,
)
from auto_agent_sender.scheduler import TaskScheduler
from auto_agent_sender.storage import TaskStorage


class _StubAdapter:
    def __init__(self, success: bool = True, error_code: str = "") -> None:
        self._success = success
        self._error_code = error_code

    def execute_send(self, task: ScheduledTask, dry_run: bool = False) -> SendResult:
        return SendResult(
            success=self._success,
            dry_run=dry_run,
            error_code=self._error_code,
            detail="模拟发送成功" if self._success else "模拟发送失败",
            matched_window="Antigravity",
            matched_conversation=task.conversation_title or "(新建对话)",
            duration_ms=10,
        )


class TestShutdownFeature(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "shutdown_test.db"
        self.storage = TaskStorage(self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_v01_schema_migrates_cleanly(self) -> None:
        legacy_db = Path(self._tmp.name) / "legacy.db"
        conn = sqlite3.connect(str(legacy_db))
        try:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE tasks (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL,
                        agent_type TEXT NOT NULL,
                        target_mode TEXT NOT NULL,
                        window_title_hint TEXT NOT NULL DEFAULT '',
                        conversation_title TEXT NOT NULL DEFAULT '',
                        message TEXT NOT NULL,
                        scheduled_at TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'pending',
                        enabled INTEGER NOT NULL DEFAULT 1,
                        last_error TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        executed_at TEXT
                    )
                    """
                )
                conn.execute(
                    """
                    INSERT INTO tasks (name, agent_type, target_mode, message, scheduled_at, created_at, updated_at)
                    VALUES ('legacy-task', 'antigravity', 'new_conversation', 'hi', '2026-12-30T10:00:00', '2026-12-27T00:00:00', '2026-12-27T00:00:00')
                    """
                )
        finally:
            conn.close()

        migrated = TaskStorage(legacy_db)
        tasks = migrated.list_tasks()
        self.assertEqual(len(tasks), 1)
        self.assertFalse(tasks[0].shutdown_after_complete)
        self.assertEqual(tasks[0].shutdown_delay_seconds, 60)

    def test_subsequent_and_preceding_task_queries(self) -> None:
        t1 = self.storage.create_task(
            ScheduledTask(
                name="task-2100",
                agent_type=AgentType.ANTIGRAVITY,
                target_mode=TargetMode.NEW_CONVERSATION,
                message="m1",
                scheduled_at="2026-12-30T21:00:00",
                shutdown_after_complete=True,
                shutdown_delay_seconds=45,
            )
        )
        t2 = self.storage.create_task(
            ScheduledTask(
                name="task-2200",
                agent_type=AgentType.CODEX,
                target_mode=TargetMode.NEW_CONVERSATION,
                message="m2",
                scheduled_at="2026-12-30T22:00:00",
            )
        )
        # Disabled or completed later tasks should NOT trigger warnings
        self.storage.create_task(
            ScheduledTask(
                name="task-disabled",
                agent_type=AgentType.CODEX,
                target_mode=TargetMode.NEW_CONVERSATION,
                message="m3",
                scheduled_at="2026-12-30T23:00:00",
                enabled=False,
            )
        )
        self.storage.create_task(
            ScheduledTask(
                name="task-completed",
                agent_type=AgentType.CODEX,
                target_mode=TargetMode.NEW_CONVERSATION,
                message="m4",
                scheduled_at="2026-12-30T23:30:00",
                status=TaskStatus.COMPLETED,
            )
        )

        later = self.storage.find_subsequent_pending_tasks("2026-12-30T21:00:00", exclude_task_id=t1.id)
        self.assertEqual([t.id for t in later], [t2.id])

        earlier_sd = self.storage.find_preceding_shutdown_tasks("2026-12-30T22:00:00", exclude_task_id=t2.id)
        self.assertEqual([t.id for t in earlier_sd], [t1.id])

    def test_scheduler_triggers_shutdown_only_on_real_success(self) -> None:
        shutdown_calls: list[tuple[int, str]] = []

        def fake_shutdown(delay: int, reason: str) -> tuple[bool, str]:
            shutdown_calls.append((delay, reason))
            return True, f"已安排系统在 {delay} 秒后关机"

        task = self.storage.create_task(
            ScheduledTask(
                name="夜间整理并关机",
                agent_type=AgentType.ANTIGRAVITY,
                target_mode=TargetMode.NEW_CONVERSATION,
                message="整理报告",
                scheduled_at="2026-12-29T20:00:00",
                shutdown_after_complete=True,
                shutdown_delay_seconds=90,
            )
        )

        # 1. Dry-run MUST NOT shut down
        sched_ok = TaskScheduler(
            storage=self.storage,
            adapter_resolver=lambda _a: _StubAdapter(success=True),
            shutdown_handler=fake_shutdown,
        )
        dry_res, _ = sched_ok.run_task_now(task, dry_run=True)
        self.assertTrue(dry_res.success)
        self.assertFalse(dry_res.shutdown_scheduled)
        self.assertEqual(len(shutdown_calls), 0)

        # 2. Failed send (locked screen) MUST NOT shut down
        locked_adapter = AntigravityAdapter(
            lock_checker=lambda: (True, "锁屏"),
            window_lister=lambda: [],
        )
        sched_fail = TaskScheduler(
            storage=self.storage,
            adapter_resolver=lambda _a: locked_adapter,
            shutdown_handler=fake_shutdown,
        )
        fail_res, _ = sched_fail.run_task_now(task, dry_run=False)
        self.assertFalse(fail_res.success)
        self.assertFalse(fail_res.shutdown_scheduled)
        self.assertEqual(len(shutdown_calls), 0)

        # 3. Real scheduled success MUST trigger shutdown with configured delay
        self.storage.set_task_enabled(task.id, True)
        due_results = sched_ok.tick_once(datetime.fromisoformat("2026-12-29T20:05:00"))
        self.assertEqual(len(due_results), 1)
        self.assertTrue(due_results[0].success)
        self.assertTrue(due_results[0].shutdown_scheduled)
        self.assertEqual(due_results[0].shutdown_delay_seconds, 90)
        self.assertEqual(len(shutdown_calls), 1)
        self.assertEqual(shutdown_calls[0][0], 90)

    def test_confirm_shutdown_single_and_double_prompts(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication, QMessageBox
        from auto_agent_sender.ui.task_dialog import confirm_shutdown_settings

        _app = QApplication.instance() or QApplication([])

        class _FakeMsgBox:
            Icon = QMessageBox.Icon
            ButtonRole = QMessageBox.ButtonRole
            scripted_accept: list[bool] = []
            seen_titles: list[str] = []
            seen_texts: list[str] = []

            def __init__(self, _parent=None) -> None:
                self._accept_btn = None
                self._reject_btn = None
                self._clicked = None

            def setIcon(self, _icon) -> None:
                pass

            def setWindowTitle(self, title: str) -> None:
                self.__class__.seen_titles.append(title)

            def setText(self, text: str) -> None:
                self.__class__.seen_texts.append(text)

            def addButton(self, label: str, role) -> str:
                if role == QMessageBox.ButtonRole.AcceptRole:
                    self._accept_btn = label
                else:
                    self._reject_btn = label
                return label

            def setDefaultButton(self, _btn) -> None:
                pass

            def exec(self) -> int:
                should_accept = self.__class__.scripted_accept.pop(0)
                self._clicked = self._accept_btn if should_accept else self._reject_btn
                return 0

            def clickedButton(self):
                return self._clicked

        with patch("auto_agent_sender.ui.task_dialog.QMessageBox", _FakeMsgBox):
            # Case A: Shutdown checked, NO subsequent tasks -> 1 prompt only
            _FakeMsgBox.seen_titles.clear()
            _FakeMsgBox.seen_texts.clear()
            _FakeMsgBox.scripted_accept = [True]
            ok = confirm_shutdown_settings(
                parent=None,
                storage=self.storage,
                scheduled_iso="2026-12-30T21:00:00",
                delay_seconds=60,
                enabled=True,
                shutdown_enabled=True,
            )
            self.assertTrue(ok)
            self.assertEqual(len(_FakeMsgBox.seen_titles), 1)

            # Case B: Add a later pending task -> MUST require TWO confirmations
            self.storage.create_task(
                ScheduledTask(
                    name="后续夜间备份任务",
                    agent_type=AgentType.CODEX,
                    target_mode=TargetMode.NEW_CONVERSATION,
                    message="run backup",
                    scheduled_at="2026-12-30T23:00:00",
                )
            )

            # Reject on 2nd prompt -> returns False
            _FakeMsgBox.seen_titles.clear()
            _FakeMsgBox.seen_texts.clear()
            _FakeMsgBox.scripted_accept = [True, False]
            ok_reject = confirm_shutdown_settings(
                parent=None,
                storage=self.storage,
                scheduled_iso="2026-12-30T21:00:00",
                delay_seconds=60,
                enabled=True,
                shutdown_enabled=True,
            )
            self.assertFalse(ok_reject)
            self.assertEqual(len(_FakeMsgBox.seen_titles), 2)
            self.assertIn("二次确认", _FakeMsgBox.seen_titles[1])
            self.assertIn("后续夜间备份任务", _FakeMsgBox.seen_texts[1])

            # Accept BOTH prompts -> returns True
            _FakeMsgBox.seen_titles.clear()
            _FakeMsgBox.seen_texts.clear()
            _FakeMsgBox.scripted_accept = [True, True]
            ok_accept = confirm_shutdown_settings(
                parent=None,
                storage=self.storage,
                scheduled_iso="2026-12-30T21:00:00",
                delay_seconds=60,
                enabled=True,
                shutdown_enabled=True,
            )
            self.assertTrue(ok_accept)
            self.assertEqual(len(_FakeMsgBox.seen_titles), 2)


if __name__ == "__main__":
    unittest.main()
