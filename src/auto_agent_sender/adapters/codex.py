from __future__ import annotations

import re
from typing import Optional, Sequence

from ..models import AgentType, WindowInfo
from ..uia_engine import UIAElementInfo
from .base import BaseAgentAdapter, _normalize

_CODEX_NEW_CHAT_EXACT_NAMES = {
    "在项目外开启新聊天",
    "开始新聊天",
    "新建对话",
    "新建线程",
    "新线程",
    "新对话",
    "new thread",
    "new chat",
    "new conversation",
    "start new thread",
    "start new chat",
    "compose",
}

_CODEX_NAV_EXCLUDES = {
    "在项目外开启新聊天",
    "在资料空间中创建",
    "开始新聊天",
    "新建对话",
    "新建线程",
    "新线程",
    "新对话",
    "new thread",
    "new chat",
    "new conversation",
    "start new thread",
    "start new chat",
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
    "最近",
    "recent",
    "search",
    "搜索",
    "活动视图",
    "聊天侧边栏选项",
    "置顶聊天",
    "归档聊天",
    "pin chat",
    "archive",
    "archive chat",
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
    "隐藏侧边栏",
    "显示侧边栏",
    "toggle sidebar",
    "切换侧边栏",
    "返回",
    "前进",
    "跳转到内容",
    "skip to content",
}

_CODEX_INPUT_KEYWORDS = (
    "和 codex 一起工作",
    "work with codex",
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

_PROJECT_ACTION_PATTERNS = (
    re.compile(r"^(.+?)\s*的项目操作$"),
    re.compile(r"^在\s*(.+?)\s*中开始新聊天$"),
    re.compile(r"^project actions for\s+(.+)$", re.IGNORECASE),
    re.compile(r"^start new (?:chat|thread) in\s+(.+)$", re.IGNORECASE),
)


class CodexAdapter(BaseAgentAdapter):
    """Pure desktop UI automation adapter for OpenAI Codex Windows Desktop App."""

    agent_type = AgentType.CODEX

    def is_target_window(self, win: WindowInfo) -> bool:
        proc = win.process_name.lower()
        exe = win.executable_path.lower()
        # Windows MSIX OpenAI.Codex app ships its main Electron executable as:
        # C:\Program Files\WindowsApps\OpenAI.Codex_*\app\ChatGPT.exe
        is_codex_proc = proc in ("codex", "codex-desktop") or (
            "openai.codex" in exe and proc in ("chatgpt", "codex", "codex-desktop")
        )
        if not is_codex_proc:
            return False
        if win.class_name != "Chrome_WidgetWin_1":
            return False
        if not win.is_minimized and (win.width < 300 or win.height < 200):
            return False
        return True

    @staticmethod
    def _detect_project_headers(nodes: Sequence[UIAElementInfo]) -> set[str]:
        """Identify project folder names in the sidebar so they aren't confused with conversations."""
        project_names: set[str] = set()
        for el in nodes:
            if not el.name:
                continue
            for pat in _PROJECT_ACTION_PATTERNS:
                m = pat.match(el.name.strip())
                if m:
                    project_names.add(_normalize(m.group(1)))
        return project_names

    def extract_sidebar_conversations(
        self, win_info: UIAElementInfo, nodes: Sequence[UIAElementInfo]
    ) -> list[UIAElementInfo]:
        sidebar_max_x = win_info.left + min(480, max(340, int(win_info.width * 0.25)))
        min_y = win_info.top + 80
        project_headers = self._detect_project_headers(nodes)

        primary: list[UIAElementInfo] = []
        fallback: list[UIAElementInfo] = []

        for el in nodes:
            if el.control_type not in ("Button", "ListItem", "Hyperlink", "TreeItem", "TabItem"):
                continue
            if not el.has_positive_size() or not el.name:
                continue
            norm = _normalize(el.name)
            if not norm or len(norm) <= 1 or norm in _CODEX_NAV_EXCLUDES:
                continue
            if norm in project_headers:
                continue
            if norm.startswith(("切换模式", "跳转到用户消息", "在 ")) or norm.endswith(("的项目操作", "中开始新聊天")):
                continue
            if not (win_info.left - 20 <= el.left <= sidebar_max_x):
                continue
            if el.top < min_y:
                continue
            if el.width < 120 or el.height < 24 or el.height > 84:
                continue

            # Verified OpenAI.Codex Windows App sidebar conversation rows use Button with
            # class starting with `group relative cursor-interaction text-sm`
            if el.control_type == "Button" and "cursor-interaction" in el.class_name and "group relative" in el.class_name:
                primary.append(el)
            elif el.control_type in ("ListItem", "Hyperlink", "Button") and "Button-hF5IbA" not in el.class_name:
                fallback.append(el)

        chosen = primary if primary else fallback
        chosen.sort(key=lambda item: (item.top, item.left))

        # Codex shows the same thread in both its Project/Pinned section and the "最近 / Recent"
        # section below. Deduplicate cross-section repeats of the same title while preserving
        # genuinely duplicate titles within the same section (so ambiguity guard still works).
        recent_y: Optional[int] = None
        for el in nodes:
            if el.control_type == "Button" and _normalize(el.name) in ("最近", "recent"):
                if el.left <= sidebar_max_x and el.has_positive_size():
                    recent_y = el.top
                    break

        if recent_y is not None:
            above_titles = {_normalize(el.name) for el in chosen if el.top < recent_y}
            deduped: list[UIAElementInfo] = []
            seen_below_cross: set[str] = set()
            for el in chosen:
                norm = _normalize(el.name)
                if el.top >= recent_y and norm in above_titles and norm not in seen_below_cross:
                    seen_below_cross.add(norm)
                    continue
                deduped.append(el)
            chosen = deduped

        return chosen

    def locate_new_chat_button(
        self, win_info: UIAElementInfo, nodes: Sequence[UIAElementInfo]
    ) -> Optional[UIAElementInfo]:
        sidebar_max_x = win_info.left + min(520, max(360, int(win_info.width * 0.30)))
        exact_matches: list[UIAElementInfo] = []
        partial_matches: list[UIAElementInfo] = []

        for el in nodes:
            if el.control_type not in ("Button", "Hyperlink", "MenuItem"):
                continue
            if not el.has_positive_size() or not el.is_enabled or not el.name:
                continue
            norm = _normalize(el.name)
            if norm in _CODEX_NEW_CHAT_EXACT_NAMES:
                exact_matches.append(el)
            elif any(
                key in norm
                for key in (
                    "开启新聊天",
                    "开始新聊天",
                    "new thread",
                    "new chat",
                    "新建对话",
                    "新建线程",
                    "新线程",
                )
            ):
                partial_matches.append(el)

        pool = exact_matches if exact_matches else partial_matches
        if not pool:
            return None
        pool.sort(key=lambda e: (e.left > sidebar_max_x, e.top, e.left))
        return pool[0]

    def locate_chat_input(
        self, win_info: UIAElementInfo, nodes: Sequence[UIAElementInfo]
    ) -> Optional[UIAElementInfo]:
        main_min_x = win_info.left + min(300, int(win_info.width * 0.14))

        # Priority 1: Verified ProseMirror Edit box or explicit ARIA name match
        named_candidates: list[UIAElementInfo] = []
        for el in nodes:
            if el.control_type not in ("Edit", "ComboBox", "Document"):
                continue
            if not el.has_positive_size() or not el.is_enabled or not el.is_keyboard_focusable:
                continue
            if el.left < main_min_x or el.width < 150:
                continue
            norm = _normalize(el.name)
            is_prosemirror = "prosemirror" in el.class_name.lower()
            if is_prosemirror or any(kw in norm for kw in _CODEX_INPUT_KEYWORDS):
                named_candidates.append(el)
        if named_candidates:
            named_candidates.sort(
                key=lambda e: ("prosemirror" in e.class_name.lower(), e.bottom, e.width),
                reverse=True,
            )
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
