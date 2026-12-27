from __future__ import annotations

from typing import Optional, Sequence

from ..models import AgentType, WindowInfo
from ..uia_engine import UIAElementInfo
from .base import BaseAgentAdapter, _normalize

_ANTIGRAVITY_NEW_CHAT_NAMES = {
    "新建对话",
    "new conversation",
    "new chat",
}

_ANTIGRAVITY_NAV_EXCLUDES = {
    "新建对话",
    "new conversation",
    "new chat",
    "插件",
    "plugins",
    "自动化",
    "automations",
    "设置",
    "settings",
    "工作区",
    "workspaces",
    "运行中",
    "空闲",
    "running",
    "idle",
    "创建新项目",
    "自定义边栏",
}

_ANTIGRAVITY_INPUT_KEYWORDS = (
    "消息输入框",
    "message input",
    "chat input",
    "ask anything",
    "输入消息",
    "发送消息",
)


class AntigravityAdapter(BaseAgentAdapter):
    """Pure desktop UI automation adapter for Antigravity Desktop App."""

    agent_type = AgentType.ANTIGRAVITY

    def is_target_window(self, win: WindowInfo) -> bool:
        proc = win.process_name.lower()
        if proc != "antigravity":
            return False
        if win.class_name != "Chrome_WidgetWin_1":
            return False
        if not win.is_minimized and (win.width < 300 or win.height < 200):
            return False
        return True

    def extract_sidebar_conversations(
        self, win_info: UIAElementInfo, nodes: Sequence[UIAElementInfo]
    ) -> list[UIAElementInfo]:
        sidebar_max_x = win_info.left + min(420, max(320, int(win_info.width * 0.28)))
        min_y = win_info.top + 120
        max_y = win_info.bottom - 50

        primary: list[UIAElementInfo] = []
        fallback: list[UIAElementInfo] = []

        for el in nodes:
            if el.control_type not in ("Hyperlink", "ListItem", "Button"):
                continue
            if not el.has_positive_size() or not el.name:
                continue
            norm = _normalize(el.name)
            if norm in _ANTIGRAVITY_NAV_EXCLUDES:
                continue
            if not (win_info.left - 20 <= el.left <= sidebar_max_x):
                continue
            if not (min_y <= el.top <= max_y):
                continue
            if el.width < 90 or el.height < 20 or el.height > 90:
                continue

            # Verified Antigravity sidebar conversation links use Hyperlink + `absolute inset-0 no-underline`
            if el.control_type == "Hyperlink" and "absolute inset-0" in el.class_name:
                primary.append(el)
            elif el.control_type == "Hyperlink" and "agy-button" in el.class_name:
                fallback.append(el)

        chosen = primary if primary else fallback
        chosen.sort(key=lambda item: (item.top, item.left))
        return chosen

    def locate_new_chat_button(
        self, win_info: UIAElementInfo, nodes: Sequence[UIAElementInfo]
    ) -> Optional[UIAElementInfo]:
        sidebar_max_x = win_info.left + min(450, max(340, int(win_info.width * 0.30)))
        for el in nodes:
            if el.control_type not in ("Hyperlink", "Button"):
                continue
            if not el.has_positive_size() or not el.is_enabled:
                continue
            if _normalize(el.name) in _ANTIGRAVITY_NEW_CHAT_NAMES:
                if el.left <= sidebar_max_x:
                    return el
        return None

    def locate_chat_input(
        self, win_info: UIAElementInfo, nodes: Sequence[UIAElementInfo]
    ) -> Optional[UIAElementInfo]:
        main_min_x = win_info.left + min(300, int(win_info.width * 0.14))

        # Priority 1: Explicit ARIA name match (verified: ComboBox Name='消息输入框')
        named_candidates: list[UIAElementInfo] = []
        for el in nodes:
            if el.control_type not in ("ComboBox", "Edit", "Document"):
                continue
            if not el.has_positive_size() or not el.is_enabled or not el.is_keyboard_focusable:
                continue
            if el.left < main_min_x or el.width < 150:
                continue
            norm = _normalize(el.name)
            if any(kw in norm for kw in _ANTIGRAVITY_INPUT_KEYWORDS):
                named_candidates.append(el)
        if named_candidates:
            named_candidates.sort(key=lambda e: (e.bottom, e.width), reverse=True)
            return named_candidates[0]

        # Priority 2: Fallback to focusable composer box near bottom of main canvas
        fallback_candidates: list[UIAElementInfo] = []
        lower_y = win_info.top + int(win_info.height * 0.45)
        for el in nodes:
            if el.control_type not in ("ComboBox", "Edit"):
                continue
            if not el.has_positive_size() or not el.is_enabled or not el.is_keyboard_focusable:
                continue
            if el.left >= main_min_x and el.top >= lower_y and el.width >= 240 and el.height <= 360:
                fallback_candidates.append(el)
        if fallback_candidates:
            fallback_candidates.sort(
                key=lambda e: ("cursor-text" in e.class_name, e.bottom, e.width),
                reverse=True,
            )
            return fallback_candidates[0]

        return None
