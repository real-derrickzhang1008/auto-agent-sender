from __future__ import annotations

from typing import Optional, Sequence

from ..models import AgentType, WindowInfo
from ..uia_engine import UIAElementInfo
from .base import BaseAgentAdapter, _normalize

_CODEX_NEW_CHAT_NAMES = {
    "new thread",
    "new chat",
    "new conversation",
    "start new thread",
    "新建对话",
    "新建线程",
    "新线程",
    "新对话",
    "compose",
}

_CODEX_NAV_EXCLUDES = {
    "new thread",
    "new chat",
    "new conversation",
    "start new thread",
    "新建对话",
    "新建线程",
    "新线程",
    "新对话",
    "settings",
    "设置",
    "automations",
    "自动化",
    "skills",
    "技能",
    "plugins",
    "插件",
    "projects",
    "项目",
    "search",
    "搜索",
    "archive",
    "归档",
    "more",
    "更多",
    "更多选项",
    "minimize",
    "maximize",
    "restore",
    "close",
    "最小化",
    "最大化",
    "恢复",
    "关闭",
    "toggle sidebar",
    "切换侧边栏",
}

_CODEX_INPUT_KEYWORDS = (
    "ask codex",
    "message codex",
    "ask anything",
    "follow up",
    "follow-up",
    "message",
    "prompt",
    "chat input",
    "消息输入框",
    "输入消息",
    "发送消息",
    "向 codex 提问",
    "提问",
)


class CodexAdapter(BaseAgentAdapter):
    """Pure desktop UI automation adapter for Codex standalone Windows Desktop App."""

    agent_type = AgentType.CODEX

    def is_target_window(self, win: WindowInfo) -> bool:
        proc = win.process_name.lower()
        # Match main Codex desktop app process only; exclude helper daemons like
        # codex-computer-use-swift or codex-windows-sandbox-service.
        if proc not in ("codex", "codex-desktop"):
            return False
        if win.class_name != "Chrome_WidgetWin_1":
            return False
        if not win.is_minimized and (win.width < 300 or win.height < 200):
            return False
        return True

    def extract_sidebar_conversations(
        self, win_info: UIAElementInfo, nodes: Sequence[UIAElementInfo]
    ) -> list[UIAElementInfo]:
        sidebar_max_x = win_info.left + min(420, max(300, int(win_info.width * 0.30)))
        min_y = win_info.top + 85
        max_y = win_info.bottom - 50

        candidates: list[UIAElementInfo] = []
        for el in nodes:
            if el.control_type not in ("ListItem", "Button", "Hyperlink", "TreeItem", "TabItem"):
                continue
            if not el.has_positive_size() or not el.name:
                continue
            norm = _normalize(el.name)
            if not norm or norm in _CODEX_NAV_EXCLUDES:
                continue
            # Exclude single-character icon buttons or tiny action triggers
            if len(norm) <= 1:
                continue
            if not (win_info.left - 20 <= el.left <= sidebar_max_x):
                continue
            if not (min_y <= el.top <= max_y):
                continue
            if el.width < 80 or el.height < 20 or el.height > 96:
                continue
            candidates.append(el)

        candidates.sort(key=lambda item: (item.top, item.left))
        return candidates

    def locate_new_chat_button(
        self, win_info: UIAElementInfo, nodes: Sequence[UIAElementInfo]
    ) -> Optional[UIAElementInfo]:
        sidebar_max_x = win_info.left + min(460, max(340, int(win_info.width * 0.34)))
        exact_matches: list[UIAElementInfo] = []
        partial_matches: list[UIAElementInfo] = []

        for el in nodes:
            if el.control_type not in ("Button", "Hyperlink", "MenuItem"):
                continue
            if not el.has_positive_size() or not el.is_enabled or not el.name:
                continue
            norm = _normalize(el.name)
            if norm in _CODEX_NEW_CHAT_NAMES:
                exact_matches.append(el)
            elif any(key in norm for key in ("new thread", "new chat", "新建对话", "新建线程", "新线程")):
                partial_matches.append(el)

        pool = exact_matches if exact_matches else partial_matches
        if not pool:
            return None
        # Prefer button in left sidebar near the top
        pool.sort(key=lambda e: (e.left > sidebar_max_x, e.top, e.left))
        return pool[0]

    def locate_chat_input(
        self, win_info: UIAElementInfo, nodes: Sequence[UIAElementInfo]
    ) -> Optional[UIAElementInfo]:
        main_min_x = win_info.left + min(260, int(win_info.width * 0.14))

        named_candidates: list[UIAElementInfo] = []
        for el in nodes:
            if el.control_type not in ("Edit", "ComboBox", "Document"):
                continue
            if not el.has_positive_size() or not el.is_enabled or not el.is_keyboard_focusable:
                continue
            if el.left < main_min_x or el.width < 150:
                continue
            norm = _normalize(el.name)
            if any(kw in norm for kw in _CODEX_INPUT_KEYWORDS):
                named_candidates.append(el)
        if named_candidates:
            named_candidates.sort(key=lambda e: (e.bottom, e.width), reverse=True)
            return named_candidates[0]

        lower_y = win_info.top + int(win_info.height * 0.45)
        fallback_candidates: list[UIAElementInfo] = []
        for el in nodes:
            if el.control_type not in ("Edit", "ComboBox"):
                continue
            if not el.has_positive_size() or not el.is_enabled or not el.is_keyboard_focusable:
                continue
            if el.left >= main_min_x and el.top >= lower_y and el.width >= 220 and el.height <= 360:
                fallback_candidates.append(el)
        if fallback_candidates:
            fallback_candidates.sort(key=lambda e: (e.bottom, e.width), reverse=True)
            return fallback_candidates[0]

        return None
