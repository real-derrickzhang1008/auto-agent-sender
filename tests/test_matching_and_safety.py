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
            2,
            37104,
            "ChatGPT",
            "ChatGPT",
            "Chrome_WidgetWin_1",
            False,
            (2560, 0, 5120, 1400),
            executable_path=r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1218.6710.0_x64__2p2nqsd0c76g0\app\ChatGPT.exe",
        )
        win_el = _el("ChatGPT", "Window", (2560, 0, 5120, 1400), "")
        nodes = [
            _el("prj-vpn", "Button", (2573, 497, 2961, 548), "group relative cursor-interaction text-sm"),
            _el("prj-vpn 的项目操作", "Button", (2871, 505, 2905, 539), "Button-hF5IbA"),
            _el("在 prj-vpn 中开始新聊天", "Button", (2914, 505, 2948, 539), "Button-hF5IbA"),
            _el("梳理声优互动产品需求", "Button", (2573, 433, 2961, 483), "group relative cursor-interaction text-sm"),
            _el("最近", "Button", (2579, 693, 2938, 735), "group/section-toggle"),
            _el("在项目外开启新聊天", "Button", (2997, 693, 3037, 734), "Button-hF5IbA"),
            _el("梳理声优互动产品需求", "Button", (2573, 745, 2961, 795), "group relative cursor-interaction text-sm"),
            _el("排查Codex连接问题", "Button", (2573, 898, 2961, 948), "group relative cursor-interaction text-sm"),
            _el("和 Codex 一起工作", "Edit", (3468, 1210, 4643, 1277), "ProseMirror", focusable=True),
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
        self.assertEqual([c.title for c in convs], ["梳理声优互动产品需求", "排查Codex连接问题"])
        self.assertIsNotNone(adapter.locate_new_chat_button(win_el, nodes))
        self.assertIsNotNone(adapter.locate_chat_input(win_el, nodes))

        # Cross-section duplicate must resolve cleanly without false CONVERSATION_AMBIGUOUS
        task = ScheduledTask(
            name="codex-dry",
            agent_type=AgentType.CODEX,
            target_mode=TargetMode.SPECIFIC_CONVERSATION,
            conversation_title="梳理声优互动产品需求",
            message="测试",
            scheduled_at="2026-12-28T09:00:00",
        )
        res = adapter.execute_send(task, dry_run=True)
        self.assertTrue(res.success, res.detail)
        self.assertEqual(res.matched_conversation, "梳理声优互动产品需求")

    def test_light_palette_has_high_contrast(self) -> None:
        from PyQt6.QtGui import QPalette
        from auto_agent_sender.ui.theme import build_light_palette

        pal = build_light_palette()
        self.assertNotEqual(
            pal.color(QPalette.ColorRole.Base).name(),
            pal.color(QPalette.ColorRole.Text).name(),
        )
        self.assertNotEqual(
            pal.color(QPalette.ColorRole.Window).name(),
            pal.color(QPalette.ColorRole.WindowText).name(),
        )


if __name__ == "__main__":
    unittest.main()
