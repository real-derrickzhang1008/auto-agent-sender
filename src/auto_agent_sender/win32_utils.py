from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import subprocess
import time
from typing import Optional

from .models import WindowInfo

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
wtsapi32 = ctypes.WinDLL("wtsapi32", use_last_error=True)

# Constants
DESKTOP_SWITCHDESKTOP = 0x0100
UOI_NAME = 2
SW_RESTORE = 9
SW_SHOW = 5
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
KEYEVENTF_KEYUP = 0x0002

VK_CONTROL = 0x11
VK_MENU = 0x12
VK_RETURN = 0x0D
VK_V = 0x56
VK_A = 0x41

WTS_CURRENT_SERVER_HANDLE = wintypes.HANDLE(0)
WTS_CURRENT_SESSION = wintypes.DWORD(-1)
WTSSessionInfoEx = 25
WTS_SESSIONSTATE_LOCK = 0
WTS_SESSIONSTATE_UNLOCK = 1


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("_u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("_u", _INPUT_UNION),
    ]


class WTSINFOEX_LEVEL1_W(ctypes.Structure):
    _fields_ = [
        ("SessionId", wintypes.ULONG),
        ("SessionState", wintypes.INT),
        ("SessionFlags", wintypes.LONG),
        ("WinStationName", wintypes.WCHAR * 33),
        ("UserName", wintypes.WCHAR * 21),
        ("DomainName", wintypes.WCHAR * 18),
        ("LogonTime", ctypes.c_int64),
        ("ConnectTime", ctypes.c_int64),
        ("DisconnectTime", ctypes.c_int64),
        ("LastInputTime", ctypes.c_int64),
        ("CurrentTime", ctypes.c_int64),
        ("IncomingBytes", wintypes.ULONG),
        ("OutgoingBytes", wintypes.ULONG),
        ("IncomingFrames", wintypes.ULONG),
        ("OutgoingFrames", wintypes.ULONG),
        ("IncomingCompressedBytes", wintypes.ULONG),
        ("OutgoingCompressedBytes", wintypes.ULONG),
    ]


class _WTSINFOEX_LEVEL_W(ctypes.Union):
    _fields_ = [("WTSInfoExLevel1", WTSINFOEX_LEVEL1_W)]


class WTSINFOEXW(ctypes.Structure):
    _fields_ = [
        ("Level", wintypes.DWORD),
        ("Data", _WTSINFOEX_LEVEL_W),
    ]


# Function signatures
user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
user32.OpenInputDesktop.restype = wintypes.HANDLE
user32.CloseDesktop.argtypes = [wintypes.HANDLE]
user32.CloseDesktop.restype = wintypes.BOOL
user32.GetUserObjectInformationW.argtypes = [
    wintypes.HANDLE,
    wintypes.INT,
    wintypes.LPVOID,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
]
user32.GetUserObjectInformationW.restype = wintypes.BOOL

wtsapi32.WTSQuerySessionInformationW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.INT,
    ctypes.POINTER(wintypes.LPWSTR),
    ctypes.POINTER(wintypes.DWORD),
]
wtsapi32.WTSQuerySessionInformationW.restype = wintypes.BOOL
wtsapi32.WTSFreeMemory.argtypes = [wintypes.LPVOID]
wtsapi32.WTSFreeMemory.restype = None

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = wintypes.LPVOID
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.restype = wintypes.HGLOBAL

user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.argtypes = []
user32.EmptyClipboard.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
user32.IsClipboardFormatAvailable.restype = wintypes.BOOL

user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT


def is_workstation_locked() -> tuple[bool, str]:
    """Return (is_locked, reason) using Windows WTS session flags + active input desktop check."""
    # Check 1: WTSQuerySessionInformationW -> WTSSessionInfoEx (Windows 8/10/11)
    buf = wintypes.LPWSTR()
    bytes_ret = wintypes.DWORD(0)
    try:
        ok = wtsapi32.WTSQuerySessionInformationW(
            WTS_CURRENT_SERVER_HANDLE,
            WTS_CURRENT_SESSION,
            WTSSessionInfoEx,
            ctypes.byref(buf),
            ctypes.byref(bytes_ret),
        )
        if ok and buf and bytes_ret.value >= ctypes.sizeof(WTSINFOEXW):
            info = ctypes.cast(buf, ctypes.POINTER(WTSINFOEXW)).contents
            if info.Level == 1:
                flags = info.Data.WTSInfoExLevel1.SessionFlags
                if flags == WTS_SESSIONSTATE_LOCK:
                    return True, "Windows 会话处于锁屏状态 (WTS_SESSIONSTATE_LOCK)"
    except Exception:
        pass
    finally:
        if buf:
            wtsapi32.WTSFreeMemory(buf)

    # Check 2: Active input desktop name (Winlogon / UAC secure desktop blocks OpenInputDesktop)
    h_desk = user32.OpenInputDesktop(0, False, DESKTOP_SWITCHDESKTOP)
    if not h_desk:
        return True, "无法访问交互桌面（当前可能处于锁屏或 UAC 安全桌面）"
    try:
        needed = wintypes.DWORD(0)
        name_buf = ctypes.create_unicode_buffer(128)
        if user32.GetUserObjectInformationW(
            h_desk, UOI_NAME, name_buf, ctypes.sizeof(name_buf), ctypes.byref(needed)
        ):
            desk_name = name_buf.value
            if desk_name.lower() != "default":
                return True, f"当前活动桌面非用户桌面 ({desk_name})"
    finally:
        user32.CloseDesktop(h_desk)

    return False, ""


def _get_process_info(pid: int) -> tuple[str, str]:
    """Return (process_name_without_ext, full_executable_path)."""
    h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h_proc:
        return "", ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if kernel32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(size)):
            full_path = buf.value
            return os.path.splitext(os.path.basename(full_path))[0], full_path
        return "", ""
    finally:
        kernel32.CloseHandle(h_proc)


def list_top_windows() -> list[WindowInfo]:
    """Enumerate visible top-level windows with titles and process names."""
    results: list[WindowInfo] = []

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        title_buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title_buf, length + 1)
        title = title_buf.value.strip()
        if not title:
            return True

        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, 256)

        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

        rect = RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        is_min = bool(user32.IsIconic(hwnd))
        proc_name, exe_path = _get_process_info(pid.value)

        results.append(
            WindowInfo(
                hwnd=int(hwnd),
                pid=int(pid.value),
                process_name=proc_name,
                title=title,
                class_name=cls_buf.value,
                is_minimized=is_min,
                rect=(rect.left, rect.top, rect.right, rect.bottom),
                executable_path=exe_path,
            )
        )
        return True

    user32.EnumWindows(WNDENUMPROC(_callback), 0)
    return results


def get_foreground_hwnd() -> int:
    return int(user32.GetForegroundWindow())


def get_window_title(hwnd: int) -> str:
    if not user32.IsWindow(hwnd):
        return ""
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value.strip()


def activate_window(hwnd: int, timeout_s: float = 1.8) -> bool:
    """Restore (if minimized) and bring target HWND to foreground, verifying focus."""
    if not user32.IsWindow(hwnd):
        return False

    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
        time.sleep(0.2)
    else:
        user32.ShowWindow(hwnd, SW_SHOW)

    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        fg = user32.GetForegroundWindow()
        if int(fg) == int(hwnd):
            return True

        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        target_tid = user32.GetWindowThreadProcessId(hwnd, None)
        cur_tid = kernel32.GetCurrentThreadId()

        attached_fg = False
        attached_target = False
        try:
            if fg_tid and fg_tid != cur_tid:
                attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
            if target_tid and target_tid != cur_tid:
                attached_target = bool(user32.AttachThreadInput(cur_tid, target_tid, True))

            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached_target:
                user32.AttachThreadInput(cur_tid, target_tid, False)
            if attached_fg:
                user32.AttachThreadInput(cur_tid, fg_tid, False)

        time.sleep(0.12)
        if int(user32.GetForegroundWindow()) == int(hwnd):
            return True

        # Gentle Alt tap to satisfy Windows foreground lock timeout when our app is backgrounded
        _send_key(VK_MENU, key_up=False)
        _send_key(VK_MENU, key_up=True)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.15)

    return int(user32.GetForegroundWindow()) == int(hwnd)


def get_clipboard_text(retries: int = 8) -> Optional[str]:
    for _ in range(retries):
        if user32.OpenClipboard(None):
            try:
                if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                    return None
                handle = user32.GetClipboardData(CF_UNICODETEXT)
                if not handle:
                    return None
                ptr = kernel32.GlobalLock(handle)
                if not ptr:
                    return None
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    kernel32.GlobalUnlock(handle)
            finally:
                user32.CloseClipboard()
        time.sleep(0.03)
    return None


def set_clipboard_text(text: str, retries: int = 10) -> bool:
    data = text.encode("utf-16-le") + b"\x00\x00"
    for _ in range(retries):
        if user32.OpenClipboard(None):
            h_mem = None
            try:
                user32.EmptyClipboard()
                h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
                if not h_mem:
                    return False
                ptr = kernel32.GlobalLock(h_mem)
                if not ptr:
                    kernel32.GlobalFree(h_mem)
                    return False
                try:
                    ctypes.memmove(ptr, data, len(data))
                finally:
                    kernel32.GlobalUnlock(h_mem)
                if not user32.SetClipboardData(CF_UNICODETEXT, h_mem):
                    kernel32.GlobalFree(h_mem)
                    return False
                h_mem = None  # Owned by clipboard now
                return True
            finally:
                user32.CloseClipboard()
                if h_mem:
                    kernel32.GlobalFree(h_mem)
        time.sleep(0.04)
    return False


class ClipboardGuard:
    """Temporarily sets clipboard text and restores previous Unicode text afterwards."""

    def __init__(self, new_text: str, restore_delay_s: float = 0.25) -> None:
        self.new_text = new_text
        self.restore_delay_s = restore_delay_s
        self._previous_text: Optional[str] = None
        self._had_text = False

    def __enter__(self) -> "ClipboardGuard":
        prev = get_clipboard_text()
        if prev is not None:
            self._previous_text = prev
            self._had_text = True
        if not set_clipboard_text(self.new_text):
            raise RuntimeError("无法写入系统剪贴板")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._had_text and self._previous_text is not None:
            time.sleep(self.restore_delay_s)
            set_clipboard_text(self._previous_text)


def _send_inputs(items: list[INPUT]) -> None:
    arr = (INPUT * len(items))(*items)
    user32.SendInput(len(items), arr, ctypes.sizeof(INPUT))


def _send_key(vk: int, key_up: bool = False) -> None:
    inp = INPUT(
        type=INPUT_KEYBOARD,
        ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP if key_up else 0, time=0, dwExtraInfo=0),
    )
    _send_inputs([inp])


def click_screen(x: int, y: int) -> None:
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    down = INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, 0))
    up = INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, 0))
    _send_inputs([down, up])


def send_hotkey_ctrl_v() -> None:
    items = [
        INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_CONTROL, dwFlags=0)),
        INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_V, dwFlags=0)),
        INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_V, dwFlags=KEYEVENTF_KEYUP)),
        INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_CONTROL, dwFlags=KEYEVENTF_KEYUP)),
    ]
    _send_inputs(items)


def send_key_enter() -> None:
    items = [
        INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_RETURN, dwFlags=0)),
        INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_RETURN, dwFlags=KEYEVENTF_KEYUP)),
    ]
    _send_inputs(items)


def schedule_system_shutdown(delay_seconds: int = 60, reason: str = "") -> tuple[bool, str]:
    """Schedule a Windows system shutdown using the official `shutdown.exe` command."""
    delay = max(10, min(86400, int(delay_seconds)))
    comment = (reason or "Auto Agent Sender: 任务已完成，系统将自动关机")[:240]
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            ["shutdown", "/s", "/t", str(delay), "/c", comment],
            capture_output=True,
            text=True,
            creationflags=creation_flags,
            timeout=10,
        )
        if proc.returncode == 0:
            return True, f"已安排系统在 {delay} 秒后关机"
        err = (proc.stderr or proc.stdout or f"退出码 {proc.returncode}").strip()
        return False, err
    except Exception as exc:
        return False, str(exc)


def cancel_system_shutdown() -> tuple[bool, str]:
    """Abort a pending Windows shutdown (`shutdown /a`)."""
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            ["shutdown", "/a"],
            capture_output=True,
            text=True,
            creationflags=creation_flags,
            timeout=10,
        )
        if proc.returncode == 0:
            return True, "已成功取消待执行的系统关机"
        err = (proc.stderr or proc.stdout or f"退出码 {proc.returncode}").strip()
        return False, err
    except Exception as exc:
        return False, str(exc)
