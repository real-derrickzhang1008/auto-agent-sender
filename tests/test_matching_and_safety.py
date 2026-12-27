from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from auto_agent_sender.adapters.antigravity import AntigravityAdapter
from auto_agent_sender.adapters.base import match_conversation_title, match_window
from auto_agent_sender.adapters.codex import CodexAdapter
from auto_agent_sender.models import AgentType, ScheduledTask, TargetMode, WindowInfo
from auto_agent_sender.uia_engine import UIAElementInfo


def _el(
    name: str,
    control_type: str = "Hyperlink",
    rect: tuple[int, int, int, int] = (10, 260, 310, 304),
    class_name: str = "agy-button absolute inset-0 no-underline",
    focusable: bool = True,
) -> UIAElementInfo:
    return UIAElementInfo(
        name=name,
        control_type=control_type,
        automation_id="",
        class_name=class_name,
        rect=rect,
        is_keyboard_focusable=focusable,
        is_enabled=True,
    )


class TestMatchingAndSafety(unittest.TestCase):
    def test_conversation_matching_exact_and_unique_substring(self) -> None:
        items = [
            _el("开发定时发送本地程序"),
            _el("Resume Update And Customization"),
            _el("GitHub Repository Access Management"),
        ]
        matched, err, _ = match_conversation_title(items, "开发定时发送本地程序")
        self.assertIsNotNone(matched)
        self.assertEqual(err, "")

        matched_sub, err, _ = match_conversation_title(items, "resume update")
        self.assertIsNotNone(matched_sub)
        self.assertEqual(matched_sub.name, "Resume Update And Customization")

    def test_conversation_matching_rejects_ambiguity(self) -> None:
        items = [
            _el("Guardian review - API"),
            _el("Guardian review - UI"),
        ]
        matched, err, detail = match_conversation_title(items, "Guardian review")
        self.assertIsNone(matched)
        self.assertEqual(err, "CONVERSATION_AMBIGUOUS")
        self.assertIn("同时匹配到 2 个对话", detail)

    def test_window_matching_rejects_ambiguity_when_hint_empty(self) -> None:
        wins = [
            WindowInfo(101, 1, "Antigravity", "project-a - Antigravity", "Chrome_WidgetWin_1", False, (0, 0, 1200, 800)),
            WindowInfo(102, 2, "Antigravity", "project-b - Antigravity", "Chrome_WidgetWin_1", False, (0, 0, 1200, 800)),
        ]
        win, err, _ = match_window(wins, "")
        self.assertIsNone(win)
        self.assertEqual(err, "WINDOW_AMBIGUOUS")

        win2, err2, _ = match_window(wins, "project-b")
        self.assertIsNotNone(win2)
        self.assertEqual(win2.hwnd, 102)
        self.assertEqual(err2, "")

    def test_screen_locked_aborts_immediately(self) -> None:
        adapter = AntigravityAdapter(
            lock_checker=lambda: (True, "Windows 会话处于锁屏状态"),
            window_lister=lambda: [],
        )
        task = ScheduledTask(
            name="locked-test",
            agent_type=AgentType.ANTIGRAVITY,
            target_mode=TargetMode.NEW_CONVERSATION,
            message="hello",
            scheduled_at="2026-12-27T23:50:00",
        )
        res = adapter.execute_send(task, dry_run=False)
        self.assertFalse(res.success)
        self.assertEqual(res.error_code, "SCREEN_LOCKED")

    def test_antigravity_adapter_locates_controls_and_dry_run_succeeds(self) -> None:
        win = WindowInfo(
            hwnd=591562,
            pid=28088,
            process_name="Antigravity",
            title="开发定时发送本地程序 - auto - Antigravity",
            class_name="Chrome_WidgetWin_1",
            is_minimized=False,
            rect=(0, 0, 2560, 1380),
        )
        win_el = _el("开发定时发送本地程序 - auto - Antigravity", "Window", (0, 0, 2560, 1380), "")
        nodes = [
            _el("新建对话", "Hyperlink", (10, 57, 310, 102), "agy-button agy-sidebar-raised"),
            _el("插件", "Hyperlink", (10, 154, 310, 199), "agy-button"),
            _el("开发定时发送本地程序", "Hyperlink", (10, 262, 310, 306), "agy-button absolute inset-0 no-underline"),
            _el("DSH", "Hyperlink", (10, 402, 310, 446), "agy-button absolute inset-0 no-underline"),
            _el("消息输入框", "ComboBox", (961, 1253, 1910, 1304), "max-h-[300px] cursor-text", focusable=True),
        ]

        adapter = AntigravityAdapter(
            lock_checker=lambda: (False, ""),
            window_lister=lambda: [win],
            uia_inspector=lambda _hwnd: (win_el, nodes),
        )
        convs = adapter.scan_conversations(win.hwnd)
        self.assertEqual([c.title for c in convs], ["开发定时发送本地程序", "DSH"])

        task = ScheduledTask(
            name="dry-run-check",
            agent_type=AgentType.ANTIGRAVITY,
            target_mode=TargetMode.SPECIFIC_CONVERSATION,
            conversation_title="DSH",
            message="测试内容",
            scheduled_at="2026-12-28T09:00:00",
        )
        res = adapter.execute_send(task, dry_run=True)
        self.assertTrue(res.success)
        self.assertTrue(res.dry_run)
        self.assertEqual(res.matched_conversation, "DSH")

    def test_codex_adapter_filters_helper_processes_and_locates_controls(self) -> None:
        helper_win = WindowInfo(
            1, 32732, "codex-computer-use-swift", "Overlay", "CodexComputerUseSwiftOverlay", False, (0, 0, 500, 100)
        )
        main_win = WindowInfo(
            2, 9064, "Codex", "Codex", "Chrome_WidgetWin_1", False, (0, 0, 1600, 1000)
        )
        win_el = _el("Codex", "Window", (0, 0, 1600, 1000), "")
        nodes = [
            _el("New thread", "Button", (16, 48, 240, 82), ""),
            _el("Settings", "Button", (16, 940, 240, 980), ""),
            _el("Refactor auth middleware", "ListItem", (16, 140, 260, 180), ""),
            _el("Ask Codex anything", "Edit", (400, 880, 1450, 940), "", focusable=True),
        ]
        adapter = CodexAdapter(
            lock_checker=lambda: (False, ""),
            window_lister=lambda: [helper_win, main_win],
            uia_inspector=lambda _hwnd: (win_el, nodes),
        )
        wins = adapter.discover_windows()
        self.assertEqual(len(wins), 1)
        self.assertEqual(wins[0].hwnd, 2)

        convs = adapter.scan_conversations(2)
        self.assertEqual([c.title for c in convs], ["Refactor auth middleware"])
        self.assertIsNotNone(adapter.locate_new_chat_button(win_el, nodes))
        self.assertIsNotNone(adapter.locate_chat_input(win_el, nodes))


if __name__ == "__main__":
    unittest.main()
