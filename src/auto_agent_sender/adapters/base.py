from __future__ import annotations

from abc import ABC, abstractmethod
import time
from typing import Callable, Optional, Sequence

from ..models import (
    AgentType,
    ConversationItem,
    ScheduledTask,
    SendResult,
    TargetMode,
    WindowInfo,
)
from ..uia_engine import UIAElementInfo, inspect_window_uia
from ..win32_utils import (
    ClipboardGuard,
    activate_window,
    click_screen,
    get_foreground_hwnd,
    is_workstation_locked,
    list_top_windows,
    send_hotkey_ctrl_v,
    send_key_enter,
)


def _normalize(text: str) -> str:
    return " ".join(text.strip().lower().split())


def match_conversation_title(
    candidates: Sequence[UIAElementInfo],
    target_title: str,
) -> tuple[Optional[UIAElementInfo], str, str]:
    """Deterministically match target_title against sidebar conversation elements.

    Returns (matched_element, error_code, detail).
    Never guesses when multiple conversations match ambiguously.
    """
    raw_target = target_title.strip()
    if not raw_target:
        return None, "CONVERSATION_NOT_FOUND", "未指定目标对话标题"

    # 1. Exact string match
    exact = [c for c in candidates if c.name.strip() == raw_target]
    if len(exact) == 1:
        return exact[0], "", ""
    if len(exact) > 1:
        return (
            None,
            "CONVERSATION_AMBIGUOUS",
            f"存在多个同名对话「{raw_target}」（共 {len(exact)} 个），为防止发错已中止",
        )

    # 2. Case-insensitive / whitespace-normalized exact match
    norm_target = _normalize(raw_target)
    norm_exact = [c for c in candidates if _normalize(c.name) == norm_target]
    if len(norm_exact) == 1:
        return norm_exact[0], "", ""
    if len(norm_exact) > 1:
        return (
            None,
            "CONVERSATION_AMBIGUOUS",
            f"存在多个标题相同的对话「{raw_target}」（共 {len(norm_exact)} 个），为防止发错已中止",
        )

    # 3. Unique substring match (either target in item name, or truncated UI name prefix)
    substr = [c for c in candidates if norm_target in _normalize(c.name)]
    if len(substr) == 1:
        return substr[0], "", ""
    if len(substr) > 1:
        names = "、".join(f"「{c.name[:30]}」" for c in substr[:4])
        return (
            None,
            "CONVERSATION_AMBIGUOUS",
            f"关键词「{raw_target}」同时匹配到 {len(substr)} 个对话（{names}），请填写更完整的对话标题",
        )

    return (
        None,
        "CONVERSATION_NOT_FOUND",
        f"未在当前侧边栏找到对话「{raw_target}」（请确认客户端侧边栏已展开且该对话可见）",
    )


def match_window(
    windows: Sequence[WindowInfo],
    title_hint: str,
) -> tuple[Optional[WindowInfo], str, str]:
    """Match a target window by optional title_hint. Refuses to guess if ambiguous."""
    if not windows:
        return None, "WINDOW_NOT_FOUND", "未检测到运行中的目标客户端窗口"

    hint = title_hint.strip()
    if not hint:
        if len(windows) == 1:
            return windows[0], "", ""
        titles = "、".join(f"「{w.title[:30]}」" for w in windows[:4])
        return (
            None,
            "WINDOW_AMBIGUOUS",
            f"同时检测到 {len(windows)} 个客户端窗口（{titles}），请在任务中指定目标窗口",
        )

    exact = [w for w in windows if w.title.strip() == hint]
    if len(exact) == 1:
        return exact[0], "", ""

    norm_hint = _normalize(hint)
    norm_exact = [w for w in windows if _normalize(w.title) == norm_hint]
    if len(norm_exact) == 1:
        return norm_exact[0], "", ""

    substr = [w for w in windows if norm_hint in _normalize(w.title)]
    if len(substr) == 1:
        return substr[0], "", ""
    if len(substr) > 1:
        titles = "、".join(f"「{w.title[:30]}」" for w in substr[:4])
        return (
            None,
            "WINDOW_AMBIGUOUS",
            f"窗口关键词「{hint}」匹配到 {len(substr)} 个窗口（{titles}），请指定更精确的窗口标题",
        )

    return None, "WINDOW_NOT_FOUND", f"未找到标题包含「{hint}」的目标客户端窗口"


class BaseAgentAdapter(ABC):
    """Base adapter for pure desktop UI automation of an Agent desktop client."""

    agent_type: AgentType

    def __init__(
        self,
        lock_checker: Callable[[], tuple[bool, str]] = is_workstation_locked,
        window_lister: Callable[[], list[WindowInfo]] = list_top_windows,
        uia_inspector: Callable[[int], tuple[Optional[UIAElementInfo], list[UIAElementInfo]]] = inspect_window_uia,
    ) -> None:
        self._lock_checker = lock_checker
        self._window_lister = window_lister
        self._uia_inspector = uia_inspector

    @abstractmethod
    def is_target_window(self, win: WindowInfo) -> bool:
        """Return True if the top-level window belongs to this desktop agent client."""

    @abstractmethod
    def extract_sidebar_conversations(
        self, win_info: UIAElementInfo, nodes: Sequence[UIAElementInfo]
    ) -> list[UIAElementInfo]:
        """Extract visible sidebar conversation elements in visual order."""

    @abstractmethod
    def locate_new_chat_button(
        self, win_info: UIAElementInfo, nodes: Sequence[UIAElementInfo]
    ) -> Optional[UIAElementInfo]:
        """Locate the 'New Conversation / New Thread' button."""

    @abstractmethod
    def locate_chat_input(
        self, win_info: UIAElementInfo, nodes: Sequence[UIAElementInfo]
    ) -> Optional[UIAElementInfo]:
        """Locate the active chat composer input element."""

    def discover_windows(self) -> list[WindowInfo]:
        return [w for w in self._window_lister() if self.is_target_window(w)]

    def scan_conversations(self, hwnd: int) -> list[ConversationItem]:
        win_info, nodes = self._uia_inspector(hwnd)
        if win_info is None:
            return []
        elements = self.extract_sidebar_conversations(win_info, nodes)
        seen: set[str] = set()
        items: list[ConversationItem] = []
        for el in elements:
            title = el.name.strip()
            if not title or title in seen:
                continue
            seen.add(title)
            items.append(
                ConversationItem(
                    title=title,
                    control_type=el.control_type,
                    class_name=el.class_name,
                    rect=el.rect,
                )
            )
        return items

    def diagnose_window(self, hwnd: int) -> str:
        """Return a human-readable diagnostic summary of UIA controls for troubleshooting."""
        win_info, nodes = self._uia_inspector(hwnd)
        if win_info is None:
            return "无法读取目标窗口的 UIA 树（窗口可能已关闭或无权限访问）。"
        convs = self.extract_sidebar_conversations(win_info, nodes)
        new_btn = self.locate_new_chat_button(win_info, nodes)
        chat_input = self.locate_chat_input(win_info, nodes)

        lines = [
            f"客户端: {self.agent_type.display_name}",
            f"窗口标题: {win_info.name}",
            f"窗口区域: {win_info.rect} ({win_info.width}x{win_info.height})",
            f"扫描到的 UIA 节点总数: {len(nodes)}",
            f"新建对话按钮: {'已识别 -> [' + new_btn.control_type + '] ' + new_btn.name + ' ' + str(new_btn.rect) if new_btn else '未识别'}",
            f"聊天输入框: {'已识别 -> [' + chat_input.control_type + '] ' + (chat_input.name or '(无名称)') + ' ' + str(chat_input.rect) if chat_input else '未识别'}",
            f"侧边栏可见对话 ({len(convs)} 个):",
        ]
        for idx, c in enumerate(convs[:25], start=1):
            lines.append(f"  {idx}. {c.name}  [{c.control_type} {c.rect}]")
        if not convs:
            lines.append("  (未检测到可见对话，请确认客户端左侧会话边栏已展开)")
        return "\n".join(lines)

    @staticmethod
    def _is_point_in_window(x: int, y: int, win_info: UIAElementInfo) -> bool:
        return (
            win_info.left <= x <= win_info.right
            and win_info.top <= y <= win_info.bottom
        )

    def _click_element_safely(self, el: UIAElementInfo, win_info: UIAElementInfo, hwnd: int) -> bool:
        """Invoke or click an element only after confirming foreground ownership."""
        if get_foreground_hwnd() != hwnd:
            return False

        rect = el.rect
        cx, cy = el.center
        # If the item is scrolled outside the visible viewport, try UIA ScrollIntoView first
        if not self._is_point_in_window(cx, cy, win_info) and el.control is not None:
            try:
                scroll_pat = el.control.GetScrollItemPattern()
                if scroll_pat is not None:
                    scroll_pat.ScrollIntoView()
                    time.sleep(0.18)
                    r = el.control.BoundingRectangle
                    rect = (int(r.left), int(r.top), int(r.right), int(r.bottom))
                    cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
            except Exception:
                pass

        if self._is_point_in_window(cx, cy, win_info):
            click_screen(cx, cy)
            return True
        # Fallback to UIA InvokePattern if offscreen rect couldn't be clicked directly
        if el.control is not None:
            try:
                inv = el.control.GetInvokePattern()
                if inv is not None:
                    inv.Invoke()
                    return True
            except Exception:
                pass
        return False

    def execute_send(self, task: ScheduledTask, dry_run: bool = False) -> SendResult:
        """Execute pure desktop UI send (or dry-run verification) with strict safety checks."""
        started = time.monotonic()

        def _done(
            success: bool,
            error_code: str = "",
            detail: str = "",
            matched_window: str = "",
            matched_conversation: str = "",
        ) -> SendResult:
            return SendResult(
                success=success,
                dry_run=dry_run,
                error_code=error_code,
                detail=detail,
                matched_window=matched_window,
                matched_conversation=matched_conversation,
                duration_ms=int((time.monotonic() - started) * 1000),
            )

        # 0. Strict Lock Screen Guard
        locked, lock_reason = self._lock_checker()
        if locked:
            return _done(
                False,
                error_code="SCREEN_LOCKED",
                detail=f"系统处于锁屏状态，已中止本次任务（{lock_reason}）",
            )

        # 1. Discover & resolve target window
        windows = self.discover_windows()
        target_win, err_code, err_detail = self._resolve_window_for_task(windows, task)
        if target_win is None:
            return _done(False, error_code=err_code, detail=err_detail)

        # 2. Activate window (unless dry_run and already visible/unminimized)
        if not dry_run or target_win.is_minimized:
            if not activate_window(target_win.hwnd):
                return _done(
                    False,
                    error_code="ACTIVATE_FAILED",
                    detail=f"无法将目标窗口置顶激活：「{target_win.title}」",
                    matched_window=target_win.title,
                )
            time.sleep(0.25)

        # 3. Inspect UIA tree
        win_info, nodes = self._uia_inspector(target_win.hwnd)
        if win_info is None or not nodes:
            return _done(
                False,
                error_code="UIA_UNAVAILABLE",
                detail=f"无法读取窗口「{target_win.title}」的界面控件树，请确认窗口未最小化且正常渲染",
                matched_window=target_win.title,
            )

        matched_conv_name = ""

        # 4. Target conversation or new conversation
        if task.target_mode == TargetMode.SPECIFIC_CONVERSATION:
            convs = self.extract_sidebar_conversations(win_info, nodes)
            conv_el, c_err, c_detail = match_conversation_title(convs, task.conversation_title)
            if conv_el is None:
                return _done(
                    False,
                    error_code=c_err,
                    detail=c_detail,
                    matched_window=target_win.title,
                )
            matched_conv_name = conv_el.name

            if dry_run:
                chat_input = self.locate_chat_input(win_info, nodes)
                input_desc = (
                    f"[{chat_input.control_type}] {chat_input.name or '(无名称)'}"
                    if chat_input
                    else "切换对话后待定位"
                )
                return _done(
                    True,
                    detail=(
                        f"定位演练通过（未实际发送）：窗口「{target_win.title}」→ "
                        f"对话「{matched_conv_name}」→ 输入框 {input_desc}"
                    ),
                    matched_window=target_win.title,
                    matched_conversation=matched_conv_name,
                )

            if not self._click_element_safely(conv_el, win_info, target_win.hwnd):
                return _done(
                    False,
                    error_code="FOCUS_LOST",
                    detail="切换目标对话前窗口失去焦点或坐标越界，已中止以防误发",
                    matched_window=target_win.title,
                    matched_conversation=matched_conv_name,
                )
            time.sleep(0.55)
            # Re-inspect UIA after switching conversation to get fresh input box coordinates
            win_info, nodes = self._uia_inspector(target_win.hwnd)
            if win_info is None:
                return _done(
                    False,
                    error_code="UIA_UNAVAILABLE",
                    detail="切换对话后无法重新读取窗口控件树，已中止",
                    matched_window=target_win.title,
                    matched_conversation=matched_conv_name,
                )
        else:
            new_btn = self.locate_new_chat_button(win_info, nodes)
            if new_btn is None:
                return _done(
                    False,
                    error_code="NEW_CHAT_NOT_FOUND",
                    detail=f"未在窗口「{target_win.title}」中找到「新建对话」按钮，已中止",
                    matched_window=target_win.title,
                )
            matched_conv_name = "(新建对话)"

            if dry_run:
                chat_input = self.locate_chat_input(win_info, nodes)
                input_desc = (
                    f"[{chat_input.control_type}] {chat_input.name or '(无名称)'}"
                    if chat_input
                    else "新建对话后待定位"
                )
                return _done(
                    True,
                    detail=(
                        f"定位演练通过（未实际发送）：窗口「{target_win.title}」→ "
                        f"新建按钮「{new_btn.name}」→ 输入框 {input_desc}"
                    ),
                    matched_window=target_win.title,
                    matched_conversation=matched_conv_name,
                )

            if not self._click_element_safely(new_btn, win_info, target_win.hwnd):
                return _done(
                    False,
                    error_code="FOCUS_LOST",
                    detail="点击新建对话前窗口失去焦点，已中止以防误发",
                    matched_window=target_win.title,
                    matched_conversation=matched_conv_name,
                )
            time.sleep(0.65)
            win_info, nodes = self._uia_inspector(target_win.hwnd)
            if win_info is None:
                return _done(
                    False,
                    error_code="UIA_UNAVAILABLE",
                    detail="新建对话后无法重新读取窗口控件树，已中止",
                    matched_window=target_win.title,
                    matched_conversation=matched_conv_name,
                )

        # 5. Locate chat input box
        chat_input = self.locate_chat_input(win_info, nodes)
        if chat_input is None:
            return _done(
                False,
                error_code="INPUT_NOT_FOUND",
                detail=f"未在窗口「{target_win.title}」中定位到聊天输入框，已中止发送",
                matched_window=target_win.title,
                matched_conversation=matched_conv_name,
            )

        # 6. Final lock-screen & foreground verification right before pasting & sending
        locked, lock_reason = self._lock_checker()
        if locked:
            return _done(
                False,
                error_code="SCREEN_LOCKED",
                detail=f"发送前检测到系统锁屏，已中止（{lock_reason}）",
                matched_window=target_win.title,
                matched_conversation=matched_conv_name,
            )

        if get_foreground_hwnd() != target_win.hwnd:
            return _done(
                False,
                error_code="FOCUS_LOST",
                detail="发送前目标窗口失去前台焦点，已中止以防误发到其他窗口",
                matched_window=target_win.title,
                matched_conversation=matched_conv_name,
            )

        # Focus chat input
        if not self._click_element_safely(chat_input, win_info, target_win.hwnd):
            return _done(
                False,
                error_code="FOCUS_LOST",
                detail="聚焦聊天输入框失败，已中止发送",
                matched_window=target_win.title,
                matched_conversation=matched_conv_name,
            )
        time.sleep(0.15)

        if get_foreground_hwnd() != target_win.hwnd:
            return _done(
                False,
                error_code="FOCUS_LOST",
                detail="粘贴前目标窗口失去前台焦点，已中止发送",
                matched_window=target_win.title,
                matched_conversation=matched_conv_name,
            )

        # Paste via ClipboardGuard (preserves Chinese/Unicode & newlines, restores clipboard)
        try:
            with ClipboardGuard(task.message):
                send_hotkey_ctrl_v()
                time.sleep(0.22)
                locked, lock_reason = self._lock_checker()
                if locked or get_foreground_hwnd() != target_win.hwnd:
                    return _done(
                        False,
                        error_code="SCREEN_LOCKED" if locked else "FOCUS_LOST",
                        detail="按下发送回车前状态变更（锁屏或焦点切换），已中止发送",
                        matched_window=target_win.title,
                        matched_conversation=matched_conv_name,
                    )
                send_key_enter()
        except Exception as exc:
            return _done(
                False,
                error_code="INPUT_ERROR",
                detail=f"模拟粘贴/发送时发生错误：{exc}",
                matched_window=target_win.title,
                matched_conversation=matched_conv_name,
            )

        return _done(
            True,
            detail=f"已通过桌面 UI 模拟发送成功（窗口：{target_win.title}，目标：{matched_conv_name}）",
            matched_window=target_win.title,
            matched_conversation=matched_conv_name,
        )

    def _resolve_window_for_task(
        self, windows: Sequence[WindowInfo], task: ScheduledTask
    ) -> tuple[Optional[WindowInfo], str, str]:
        if not windows:
            return (
                None,
                "WINDOW_NOT_FOUND",
                f"未检测到运行中的 {self.agent_type.display_name} 桌面客户端窗口，已中止",
            )

        # If window hint is specified or only 1 window exists, use standard match_window
        if task.window_title_hint.strip() or len(windows) == 1:
            return match_window(windows, task.window_title_hint)

        # Multiple windows without hint: for SPECIFIC_CONVERSATION, try finding a unique window
        # whose sidebar contains the target conversation.
        if task.target_mode == TargetMode.SPECIFIC_CONVERSATION and task.conversation_title.strip():
            matched_windows: list[WindowInfo] = []
            for win in windows:
                if win.is_minimized:
                    continue
                w_info, nodes = self._uia_inspector(win.hwnd)
                if w_info is None:
                    continue
                convs = self.extract_sidebar_conversations(w_info, nodes)
                el, _, _ = match_conversation_title(convs, task.conversation_title)
                if el is not None:
                    matched_windows.append(win)
            if len(matched_windows) == 1:
                return matched_windows[0], "", ""
            if len(matched_windows) > 1:
                return (
                    None,
                    "CONVERSATION_AMBIGUOUS",
                    f"多个窗口同时包含对话「{task.conversation_title}」，请在任务中指定具体窗口",
                )

        return match_window(windows, task.window_title_hint)
