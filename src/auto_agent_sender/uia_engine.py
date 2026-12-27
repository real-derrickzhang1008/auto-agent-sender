from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any, Optional

import uiautomation as auto


@dataclass
class UIAElementInfo:
    name: str
    control_type: str
    automation_id: str
    class_name: str
    rect: tuple[int, int, int, int]
    is_keyboard_focusable: bool
    is_enabled: bool
    control: Any = None

    @property
    def left(self) -> int:
        return self.rect[0]

    @property
    def top(self) -> int:
        return self.rect[1]

    @property
    def right(self) -> int:
        return self.rect[2]

    @property
    def bottom(self) -> int:
        return self.rect[3]

    @property
    def width(self) -> int:
        return max(0, self.rect[2] - self.rect[0])

    @property
    def height(self) -> int:
        return max(0, self.rect[3] - self.rect[1])

    @property
    def center(self) -> tuple[int, int]:
        return ((self.rect[0] + self.rect[2]) // 2, (self.rect[1] + self.rect[3]) // 2)

    def has_positive_size(self) -> bool:
        return self.width > 0 and self.height > 0


_CONTROL_TYPE_MAP: dict[int, str] = {
    50000: "Button",
    50001: "Calendar",
    50002: "CheckBox",
    50003: "ComboBox",
    50004: "Edit",
    50005: "Hyperlink",
    50006: "Image",
    50007: "ListItem",
    50008: "List",
    50009: "Menu",
    50010: "MenuBar",
    50011: "MenuItem",
    50012: "ProgressBar",
    50013: "RadioButton",
    50014: "ScrollBar",
    50015: "Slider",
    50016: "Spinner",
    50017: "StatusBar",
    50018: "Tab",
    50019: "TabItem",
    50020: "Text",
    50021: "ToolBar",
    50022: "ToolTip",
    50023: "Tree",
    50024: "TreeItem",
    50025: "Custom",
    50026: "Group",
    50027: "Thumb",
    50028: "DataGrid",
    50029: "DataItem",
    50030: "Document",
    50031: "SplitButton",
    50032: "Window",
    50033: "Pane",
    50034: "Header",
    50035: "HeaderItem",
    50036: "Table",
    50037: "TitleBar",
    50038: "Separator",
}

_INTERESTING_CONTROL_TYPES = {
    "Button",
    "ComboBox",
    "Edit",
    "Hyperlink",
    "ListItem",
    "MenuItem",
    "TabItem",
    "TreeItem",
    "Document",
    "Window",
}


def _snapshot_com_element(el: Any, filter_interesting: bool = True) -> Optional[UIAElementInfo]:
    try:
        ct_id = int(el.CurrentControlType)
        ct_name = _CONTROL_TYPE_MAP.get(ct_id, str(ct_id))
        if filter_interesting and ct_name not in _INTERESTING_CONTROL_TYPES:
            return None
        rect = el.CurrentBoundingRectangle
        r = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
        return UIAElementInfo(
            name=(el.CurrentName or "").strip(),
            control_type=ct_name,
            automation_id=(el.CurrentAutomationId or "").strip(),
            class_name=(el.CurrentClassName or "").strip(),
            rect=r,
            is_keyboard_focusable=bool(el.CurrentIsKeyboardFocusable),
            is_enabled=bool(el.CurrentIsEnabled),
            control=auto.Control.CreateControlFromElement(el),
        )
    except Exception:
        return None


_TREE_SCOPE_DESCENDANTS = 4


def _findall_descendants(win_control: Any, max_nodes: int = 3000) -> tuple[int, list[UIAElementInfo]]:
    """Fast native C++ UIA FindAll(Descendants) that handles deep Electron/React DOM trees."""
    from uiautomation import uiautomation as uia_mod

    client = uia_mod._AutomationClient.instance()
    uia = client.IUIAutomation
    true_cond = uia.CreateTrueCondition()
    arr = win_control.Element.FindAll(_TREE_SCOPE_DESCENDANTS, true_cond)
    if arr is None:
        return 0, []
    total = int(arr.Length)
    limit = min(total, max_nodes)
    results: list[UIAElementInfo] = []
    for idx in range(limit):
        try:
            el = arr.GetElement(idx)
        except Exception:
            continue
        snap = _snapshot_com_element(el, filter_interesting=True)
        if snap is not None:
            results.append(snap)
    return total, results


def inspect_window_uia(
    hwnd: int,
    wake_chromium: bool = True,
    wake_wait_s: float = 0.75,
    max_nodes: int = 3000,
) -> tuple[Optional[UIAElementInfo], list[UIAElementInfo]]:
    """Return (window_info, descendants) with native full-depth FindAll + Chromium lazy-UIA wake-up."""
    with auto.UIAutomationInitializerInThread():
        win = auto.ControlFromHandle(int(hwnd))
        if win is None:
            return None, []
        win_info = _snapshot_com_element(win.Element, filter_interesting=False)
        total, nodes = _findall_descendants(win, max_nodes=max_nodes)

        # Electron/Chromium apps lazily initialize their full DOM UIA tree after the first
        # accessibility query on the Document node. Wake and re-query when node count is tiny.
        if wake_chromium and total <= 45:
            try:
                doc = win.DocumentControl(searchDepth=8)
                doc.Exists(maxSearchSeconds=0.4, searchIntervalSeconds=0.1)
            except Exception:
                pass
            time.sleep(wake_wait_s)
            total, nodes = _findall_descendants(win, max_nodes=max_nodes)

        # On multi-monitor / per-monitor DPI setups, Electron's outer Window UIA node can
        # occasionally report (0,0,0,0) while RootWebArea Document holds the true screen rect.
        if win_info is not None and not win_info.has_positive_size():
            for n in nodes:
                if n.control_type == "Document" and n.has_positive_size():
                    win_info.rect = n.rect
                    break

        return win_info, nodes
