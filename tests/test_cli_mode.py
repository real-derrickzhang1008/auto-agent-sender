from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from auto_agent_sender.cli_engine import (
    AntigravityCLIRunner,
    CodexCLIRunner,
    extract_cli_error_summary,
    match_cli_conversation,
    parse_agy_conversations_output,
)
from auto_agent_sender.models import (
    AgentType,
    CLIConversationItem,
    ExecutionMode,
    ScheduledTask,
    TargetMode,
    TaskStatus,
)
from auto_agent_sender.scheduler import TaskScheduler
from auto_agent_sender.storage import TaskStorage


class TestCLIMode(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.storage = TaskStorage(self.tmp_path / "cli_test.db")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_parse_agy_conversations_newest_first(self) -> None:
        sample = """Saved conversations: 2 (total 3.0 MB)

ID                                    SIZE      MODIFIED          STATUS  TITLE
28aeaba6-752c-40c3-8935-5d38a8fd24fb  1.4 MB    2026-12-26 16:33  idle    旧任务标题
c77dfabb-cc9a-46f7-9f2c-66e2864125ab  2.1 MB    2026-12-29 18:54  active  最新 CLI 任务
"""
        items = parse_agy_conversations_output(sample)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].session_id, "c77dfabb-cc9a-46f7-9f2c-66e2864125ab")
        self.assertEqual(items[0].title, "最新 CLI 任务")
        self.assertEqual(items[1].session_id, "28aeaba6-752c-40c3-8935-5d38a8fd24fb")

    def test_codex_sqlite_and_jsonl_history_filtering(self) -> None:
        codex_home = self.tmp_path / "codex_home"
        codex_home.mkdir()
        db_file = codex_home / "state_5.sqlite"
        conn = sqlite3.connect(str(db_file))
        try:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE threads (
                        id TEXT PRIMARY KEY,
                        name TEXT,
                        title TEXT,
                        cwd TEXT,
                        source TEXT,
                        archived INTEGER,
                        updated_at INTEGER
                    )
                    """
                )
                conn.executemany(
                    "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [
                        ("01a2843b-93d9-79e1-9df3-2ff872aea25a", "梳理声优互动产品需求", "first msg", r"\\?\D:\proj", "vscode", 0, 1798535522),
                        ("01a2c138-d253-78d2-bed2-c8746d756fa4", "Guardian review", "Guardian review", r"\\?\D:\proj", '{"subagent":{"other":"guardian"}}', 0, 1798538061),
                        ("01a20000-0000-7000-8000-000000000001", "已归档会话", "old", r"\\?\D:\proj", "cli", 1, 1798539000),
                    ],
                )
        finally:
            conn.close()

        runner = CodexCLIRunner(codex_home=codex_home)
        items = runner.list_history()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, "梳理声优互动产品需求")
        self.assertEqual(items[0].cwd, r"D:\proj")

        # Test fallback to session_index.jsonl when sqlite is absent
        codex_home2 = self.tmp_path / "codex_home_jsonl"
        codex_home2.mkdir()
        (codex_home2 / "session_index.jsonl").write_text(
            "\n".join(
                [
                    json.dumps({"id": "01a2c109-fe0e-7ac1-aa87-90eafbf0184d", "thread_name": "Guardian review", "updated_at": "2026-12-29T09:03:07Z"}),
                    json.dumps({"id": "01a2c118-fe36-76f3-82a5-f871e0200b65", "thread_name": "真实用户会话", "updated_at": "2026-12-29T09:19:31Z"}),
                ]
            ),
            encoding="utf-8",
        )
        runner2 = CodexCLIRunner(codex_home=codex_home2)
        items2 = runner2.list_history()
        self.assertEqual(len(items2), 1)
        self.assertEqual(items2[0].title, "真实用户会话")

    def test_match_cli_conversation_uuid_and_ambiguity(self) -> None:
        items = [
            CLIConversationItem("11111111-1111-1111-1111-111111111111", "周报整理 - A"),
            CLIConversationItem("22222222-2222-2222-2222-222222222222", "周报整理 - B"),
        ]
        m, err, _ = match_cli_conversation(items, "22222222-2222-2222-2222-222222222222", "")
        self.assertIsNotNone(m)
        self.assertEqual(err, "")
        self.assertEqual(m.title, "周报整理 - B")

        m_amb, err_amb, _ = match_cli_conversation(items, "", "周报整理")
        self.assertIsNone(m_amb)
        self.assertEqual(err_amb, "CONVERSATION_AMBIGUOUS")

    def test_cli_runners_execute_and_scheduler_dispatch(self) -> None:
        captured: list[tuple[list[str], str | None]] = []

        def fake_run(argv, input=None, **_kwargs):
            captured.append((list(argv), input))
            return subprocess.CompletedProcess(argv, 0, stdout="CLI 回复 OK", stderr="")

        codex_runner = CodexCLIRunner(codex_home=self.tmp_path, subprocess_runner=fake_run)
        codex_runner.find_executable = lambda: r"C:\npm\codex.cmd"  # type: ignore[method-assign]
        codex_runner.list_history = lambda limit=80: [  # type: ignore[method-assign]
            CLIConversationItem("01a2843b-93d9-79e1-9df3-2ff872aea25a", "需求评审")
        ]

        agy_runner = AntigravityCLIRunner(subprocess_runner=fake_run)
        agy_runner.find_executable = lambda: r"C:\agy\agy.exe"  # type: ignore[method-assign]
        agy_runner.list_history = lambda limit=80: [  # type: ignore[method-assign]
            CLIConversationItem("c77dfabb-cc9a-46f7-9f2c-66e2864125ab", "离线分析")
        ]

        shutdown_calls: list[int] = []
        scheduler = TaskScheduler(
            storage=self.storage,
            cli_runner_resolver=lambda a: codex_runner if a == AgentType.CODEX else agy_runner,
            shutdown_handler=lambda d, _r: (shutdown_calls.append(d) or True, f"已安排系统在 {d} 秒后关机"),
        )

        t_codex = self.storage.create_task(
            ScheduledTask(
                name="CLI 续聊 Codex",
                agent_type=AgentType.CODEX,
                execution_mode=ExecutionMode.CLI,
                target_mode=TargetMode.SPECIFIC_CONVERSATION,
                conversation_title="需求评审",
                cli_session_id="01a2843b-93d9-79e1-9df3-2ff872aea25a",
                message="继续整理下一章节\n包含多行内容",
                scheduled_at="2026-12-29T18:00:00",
                shutdown_after_complete=True,
                shutdown_delay_seconds=30,
            )
        )
        t_agy = self.storage.create_task(
            ScheduledTask(
                name="CLI 新建 AGY",
                agent_type=AgentType.ANTIGRAVITY,
                execution_mode=ExecutionMode.CLI,
                target_mode=TargetMode.NEW_CONVERSATION,
                message="总结项目进度",
                scheduled_at="2026-12-29T18:01:00",
            )
        )

        # Dry run first
        dry_res, _ = scheduler.run_task_now(t_codex, dry_run=True)
        self.assertTrue(dry_res.success)
        self.assertEqual(len(captured), 0)
        self.assertEqual(len(shutdown_calls), 0)

        # Scheduled real execution
        results = scheduler.tick_once(datetime.fromisoformat("2026-12-29T18:05:00"))
        self.assertEqual(len(results), 2)
        self.assertTrue(all(r.success for r in results))
        self.assertEqual(shutdown_calls, [30])

        # Verify Codex used stdin '-' and resume UUID
        self.assertEqual(
            captured[0][0],
            [r"C:\npm\codex.cmd", "exec", "resume", "--skip-git-repo-check", "01a2843b-93d9-79e1-9df3-2ff872aea25a", "-"],
        )
        self.assertEqual(captured[0][1], "继续整理下一章节\n包含多行内容")

        # Verify Antigravity used --print
        self.assertEqual(captured[1][0], [r"C:\agy\agy.exe", "--print", "总结项目进度"])

        # Verify persisted execution_mode in DB & logs
        self.assertEqual(self.storage.get_task(t_codex.id).execution_mode, ExecutionMode.CLI)
        self.assertEqual(self.storage.get_task(t_agy.id).status, TaskStatus.COMPLETED)
        logs = self.storage.list_logs()
        self.assertTrue(all(l.execution_mode == "cli" for l in logs))

    def test_task_dialog_browser_tabs_are_independent(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        from auto_agent_sender.ui.task_dialog import TaskDialog

        _app = QApplication.instance() or QApplication([])
        dlg = TaskDialog(storage=self.storage)

        # Fill Desktop UI page
        dlg.switch_mode(ExecutionMode.DESKTOP_UI)
        dlg.ui_page.name_edit.setText("UI任务名")
        dlg.ui_page.conv_combo.setEditText("DSH")
        dlg.ui_page.msg_edit.setPlainText("发到桌面窗口")

        # Switch to CLI page and fill completely independent values
        dlg.switch_mode(ExecutionMode.CLI)
        self.assertEqual(dlg.cli_page.name_edit.text(), "")
        self.assertEqual(dlg.cli_page.msg_edit.toPlainText(), "")
        dlg.cli_page.name_edit.setText("CLI任务名")
        dlg.cli_page.radio_new.setChecked(True)
        dlg.cli_page.msg_edit.setPlainText("发到官方CLI")

        cli_task = dlg.build_task()
        self.assertEqual(cli_task.execution_mode, ExecutionMode.CLI)
        self.assertEqual(cli_task.name, "CLI任务名")
        self.assertEqual(cli_task.message, "发到官方CLI")

        # Switch back to Desktop UI page — original UI page state MUST remain untouched!
        dlg.switch_mode(ExecutionMode.DESKTOP_UI)
        ui_task = dlg.build_task()
        self.assertEqual(ui_task.execution_mode, ExecutionMode.DESKTOP_UI)
        self.assertEqual(ui_task.name, "UI任务名")
        self.assertEqual(ui_task.conversation_title, "DSH")
        self.assertEqual(ui_task.message, "发到桌面窗口")

    def test_error_summary_preserves_trailing_usage_limit_error(self) -> None:
        banner_stderr = (
            "OpenAI Codex v0.180.0\n"
            "--------\n"
            "workdir: C:\\Users\\test\\proj\n"
            "model: gpt-6.3-astra\n"
            "provider: openai\n"
            "approval: on-request\n"
            "sandbox: custom permissions\n"
            "reasoning effort: high\n"
            "reasoning summaries: none\n"
            "ERROR: You've hit your usage limit. Please try again later.\n"
        )
        headline, full = extract_cli_error_summary(banner_stderr, "", 1)
        self.assertIn("额度已达上限", headline)
        self.assertIn("You've hit your usage limit", headline)
        self.assertIn("[STDERR]", full)
        self.assertIn("You've hit your usage limit", full)

    def test_codex_thread_store_conflict_falls_back_to_codex_queue(self) -> None:
        calls: list[list[str]] = []

        def fake_run(argv, input=None, **_kwargs):
            calls.append(list(argv))
            if "exec" in argv:
                return subprocess.CompletedProcess(
                    argv,
                    1,
                    stdout="",
                    stderr=(
                        "2026-12-30T00:15:01Z ERROR codex_core::session::session: "
                        "failed to initialize thread persistence: thread-store conflict: "
                        "thread 01a2c118-fe36-76f3-82a5-f871e0200b65 already has an active writer"
                    ),
                )
            # Second call is `codex queue`
            return subprocess.CompletedProcess(argv, 0, stdout="Queued message for thread 01a2c118", stderr="")

        work_dir = self.tmp_path / "proj"
        work_dir.mkdir()
        runner = CodexCLIRunner(codex_home=self.tmp_path, subprocess_runner=fake_run)
        runner.find_executable = lambda: r"C:\codex\bin\codex.exe"  # type: ignore[method-assign]
        runner.list_history = lambda limit=80: [  # type: ignore[method-assign]
            CLIConversationItem("01a2c118-fe36-76f3-82a5-f871e0200b65", "主项目开发", cwd=str(work_dir))
        ]

        task = ScheduledTask(
            name="续聊活跃线程",
            agent_type=AgentType.CODEX,
            execution_mode=ExecutionMode.CLI,
            target_mode=TargetMode.SPECIFIC_CONVERSATION,
            conversation_title="主项目开发",
            cli_session_id="01a2c118-fe36-76f3-82a5-f871e0200b65",
            message="继续开发\n第二行",
            scheduled_at="2026-12-30T09:15:00",
        )
        res = runner.execute_send(task, dry_run=False)
        self.assertTrue(res.success, res.detail)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][:3], [r"C:\codex\bin\codex.exe", "exec", "resume"])
        self.assertEqual(
            calls[1],
            [
                r"C:\codex\bin\codex.exe",
                "queue",
                "--thread",
                "01a2c118-fe36-76f3-82a5-f871e0200b65",
                "--message",
                "继续开发\n第二行",
                "--resume",
                "-C",
                str(work_dir),
            ],
        )
        self.assertIn("codex queue", res.detail)

    def test_codex_thread_store_conflict_reports_clear_error_if_queue_also_fails(self) -> None:
        def fake_run(argv, input=None, **_kwargs):
            if "exec" in argv:
                return subprocess.CompletedProcess(
                    argv, 1, stdout="", stderr="thread-store conflict: thread abc already has an active writer"
                )
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="Error: failed to queue session message")

        runner = CodexCLIRunner(codex_home=self.tmp_path, subprocess_runner=fake_run)
        runner.find_executable = lambda: r"C:\codex\bin\codex.exe"  # type: ignore[method-assign]
        runner.list_history = lambda limit=80: [  # type: ignore[method-assign]
            CLIConversationItem("01a2c118-fe36-76f3-82a5-f871e0200b65", "主项目开发")
        ]
        task = ScheduledTask(
            name="续聊失败测试",
            agent_type=AgentType.CODEX,
            execution_mode=ExecutionMode.CLI,
            target_mode=TargetMode.SPECIFIC_CONVERSATION,
            conversation_title="主项目开发",
            cli_session_id="01a2c118-fe36-76f3-82a5-f871e0200b65",
            message="hi",
            scheduled_at="2026-12-30T09:15:00",
        )
        res = runner.execute_send(task, dry_run=False)
        self.assertFalse(res.success)
        self.assertEqual(res.error_code, "CLI_THREAD_LOCKED")
        self.assertIn("桌面 UI 模拟", res.detail)
        self.assertIn("failed to queue session message", res.detail)

    def test_resolve_native_codex_exe(self) -> None:
        fake_npm = self.tmp_path / "npm"
        native_bin = (
            fake_npm
            / "node_modules"
            / "@openai"
            / "codex"
            / "node_modules"
            / "@openai"
            / "codex-win32-x64"
            / "vendor"
            / "x86_64-pc-windows-msvc"
            / "bin"
            / "codex.exe"
        )
        native_bin.parent.mkdir(parents=True)
        native_bin.write_bytes(b"MZ")
        resolved = CodexCLIRunner._resolve_native_codex_exe(fake_npm)
        self.assertEqual(resolved, str(native_bin))


if __name__ == "__main__":
    unittest.main()
