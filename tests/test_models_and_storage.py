from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from auto_agent_sender.models import AgentType, ExecutionLog, ScheduledTask, TargetMode, TaskStatus
from auto_agent_sender.storage import TaskStorage


class TestStorage(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test.db"
        self.storage = TaskStorage(self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_create_list_update_delete_task(self) -> None:
        task = self.storage.create_task(
            ScheduledTask(
                name="提醒 Antigravity 整理日报",
                agent_type=AgentType.ANTIGRAVITY,
                target_mode=TargetMode.SPECIFIC_CONVERSATION,
                window_title_hint="auto - Antigravity",
                conversation_title="开发定时发送本地程序",
                message="帮我总结今天的改动",
                scheduled_at="2026-12-28T09:00:00",
            )
        )
        self.assertIsNotNone(task.id)
        fetched = self.storage.get_task(task.id)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.agent_type, AgentType.ANTIGRAVITY)
        self.assertEqual(fetched.conversation_title, "开发定时发送本地程序")

        fetched.message = "修改后的内容"
        self.storage.update_task(fetched)
        self.assertEqual(self.storage.get_task(task.id).message, "修改后的内容")

        self.storage.delete_task(task.id)
        self.assertIsNone(self.storage.get_task(task.id))

    def test_atomic_claim_prevents_double_fire(self) -> None:
        self.storage.create_task(
            ScheduledTask(
                name="due-task",
                agent_type=AgentType.CODEX,
                target_mode=TargetMode.NEW_CONVERSATION,
                message="hello codex",
                scheduled_at="2026-12-27T23:00:00",
            )
        )
        self.storage.create_task(
            ScheduledTask(
                name="future-task",
                agent_type=AgentType.CODEX,
                target_mode=TargetMode.NEW_CONVERSATION,
                message="later",
                scheduled_at="2026-12-28T10:00:00",
            )
        )
        first_claim = self.storage.claim_due_tasks("2026-12-27T23:30:00")
        self.assertEqual(len(first_claim), 1)
        self.assertEqual(first_claim[0].name, "due-task")
        self.assertEqual(first_claim[0].status, TaskStatus.RUNNING)

        # Second claim at same time must return empty!
        second_claim = self.storage.claim_due_tasks("2026-12-27T23:30:01")
        self.assertEqual(len(second_claim), 0)

    def test_recover_stale_running_tasks_and_logs(self) -> None:
        t = self.storage.create_task(
            ScheduledTask(
                name="crashed-task",
                agent_type=AgentType.ANTIGRAVITY,
                target_mode=TargetMode.NEW_CONVERSATION,
                message="hi",
                scheduled_at="2026-12-27T23:00:00",
                status=TaskStatus.RUNNING,
            )
        )
        recovered = self.storage.recover_stale_running_tasks()
        self.assertEqual(recovered, 1)
        after = self.storage.get_task(t.id)
        self.assertEqual(after.status, TaskStatus.FAILED)

        self.storage.add_log(
            ExecutionLog(
                task_id=t.id,
                task_name=t.name,
                agent_type=t.agent_type.value,
                target_mode=t.target_mode.value,
                target_window="Antigravity",
                target_conversation="(新建对话)",
                message_preview="hi",
                success=False,
                error_code="SCREEN_LOCKED",
                detail="锁屏中止",
                duration_ms=12,
            )
        )
        logs = self.storage.list_logs()
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0].error_code, "SCREEN_LOCKED")


if __name__ == "__main__":
    unittest.main()
