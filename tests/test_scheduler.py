from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from auto_agent_sender.adapters.antigravity import AntigravityAdapter
from auto_agent_sender.models import AgentType, ScheduledTask, TargetMode, TaskStatus
from auto_agent_sender.scheduler import TaskScheduler
from auto_agent_sender.storage import TaskStorage


class TestScheduler(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.storage = TaskStorage(Path(self._tmp.name) / "sched.db")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_due_task_aborts_and_logs_on_lock_screen(self) -> None:
        locked_adapter = AntigravityAdapter(
            lock_checker=lambda: (True, "模拟锁屏"),
            window_lister=lambda: [],
        )
        finished_events = []
        scheduler = TaskScheduler(
            storage=self.storage,
            adapter_resolver=lambda _agent: locked_adapter,
            on_task_finished=lambda t, l, r: finished_events.append((t, l, r)),
        )

        task = self.storage.create_task(
            ScheduledTask(
                name="锁屏测试任务",
                agent_type=AgentType.ANTIGRAVITY,
                target_mode=TargetMode.SPECIFIC_CONVERSATION,
                conversation_title="任意对话",
                message="你好",
                scheduled_at="2026-12-27T23:00:00",
            )
        )

        results = scheduler.tick_once(datetime.fromisoformat("2026-12-27T23:05:00"))
        self.assertEqual(len(results), 1)
        self.assertFalse(results[0].success)
        self.assertEqual(results[0].error_code, "SCREEN_LOCKED")

        updated = self.storage.get_task(task.id)
        self.assertEqual(updated.status, TaskStatus.FAILED)
        self.assertIn("锁屏", updated.last_error)

        logs = self.storage.list_logs()
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0].error_code, "SCREEN_LOCKED")
        self.assertEqual(len(finished_events), 1)


if __name__ == "__main__":
    unittest.main()
