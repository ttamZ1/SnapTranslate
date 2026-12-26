"""Win32 SendInput keyboard & clipboard bridge for Alt+T Instant Translate & Replace."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002

VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_SHIFT = 0x10
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_A = 0x41
VK_C = 0x43
VK_V = 0x56

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

# Define explicit 64-bit safe Win32 prototypes
_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32
_kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
_kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalLock.restype = ctypes.c_void_p
_kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalUnlock.restype = wintypes.BOOL
_user32.GetClipboardData.argtypes = [wintypes.UINT]
_user32.GetClipboardData.restype = wintypes.HANDLE
_user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
_user32.SetClipboardData.restype = wintypes.HANDLE


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


def _key_input(vk: int, key_up: bool = False) -> _INPUT:
    inp = _INPUT()
    inp.type = INPUT_KEYBOARD
    inp.union.ki.wVk = vk
    inp.union.ki.dwFlags = KEYEVENTF_KEYUP if key_up else 0
    return inp


def send_ctrl_key(vk: int) -> None:
    """Send clean Ctrl+<key> chord via Win32 SendInput."""
    arr = (_INPUT * 4)(
        _key_input(VK_CONTROL, False),
        _key_input(vk, False),
        _key_input(vk, True),
        _key_input(VK_CONTROL, True),
    )
    _user32.SendInput(4, ctypes.byref(arr), ctypes.sizeof(_INPUT))


def wait_modifiers_released(timeout_sec: float = 0.35) -> None:
    """Wait briefly until the user releases Alt/Ctrl/Shift from the hotkey chord."""
    deadline = time.perf_counter() + timeout_sec
    vks = (VK_MENU, VK_CONTROL, VK_SHIFT, VK_LWIN, VK_RWIN)
    while time.perf_counter() < deadline:
        if not any(_user32.GetAsyncKeyState(vk) & 0x8000 for vk in vks):
            break
        time.sleep(0.015)
    # Explicitly send Alt key-up safety pulse if user tapped quickly
    if _user32.GetAsyncKeyState(VK_MENU) & 0x8000:
        up = (_INPUT * 1)(_key_input(VK_MENU, True))
        _user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(_INPUT))
    time.sleep(0.025)


def get_clipboard_text() -> str | None:
    for _ in range(6):
        if _user32.OpenClipboard(None):
            try:
                if not _user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                    return ""
                handle = _user32.GetClipboardData(CF_UNICODETEXT)
                if not handle:
                    return ""
                ptr = _kernel32.GlobalLock(handle)
                if not ptr:
                    return ""
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    _kernel32.GlobalUnlock(handle)
            finally:
                _user32.CloseClipboard()
        time.sleep(0.012)
    return None


def set_clipboard_text(text: str) -> bool:
    data = (text + "\x00").encode("utf-16-le")
    for _ in range(6):
        if _user32.OpenClipboard(None):
            try:
                _user32.EmptyClipboard()
                hmem = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
                if not hmem:
                    return False
                ptr = _kernel32.GlobalLock(hmem)
                if not ptr:
                    return False
                try:
                    ctypes.memmove(ptr, data, len(data))
                finally:
                    _kernel32.GlobalUnlock(hmem)
                _user32.SetClipboardData(CF_UNICODETEXT, hmem)
                return True
            finally:
                _user32.CloseClipboard()
        time.sleep(0.012)
    return False


_SENTINEL = "__SNAPTRANSLATE_CLIP_PROBE_9F2A__"


def grab_selected_text_only(restore_immediately: bool = True) -> tuple[str, str | None]:
    """Read ONLY currently highlighted text (tô đen) via Ctrl+C — never sends Ctrl+A.

    Returns (selected_text, original_clipboard_backup).
    """
    orig_clip = get_clipboard_text()
    wait_modifiers_released()

    set_clipboard_text(_SENTINEL)
    send_ctrl_key(VK_C)
    time.sleep(0.075)
    copied = get_clipboard_text()
    if copied and copied != _SENTINEL:
        if restore_immediately and orig_clip is not None:
            set_clipboard_text(orig_clip)
        return copied, orig_clip

    if orig_clip is not None:
        set_clipboard_text(orig_clip)
    return "", orig_clip


def grab_focused_text() -> tuple[str, str | None, bool]:
    """Read selected text (or entire input box if nothing selected) from the active app.

    Returns (captured_text, original_clipboard_backup, selected_all_fallback).
    """
    orig_clip = get_clipboard_text()
    wait_modifiers_released()

    set_clipboard_text(_SENTINEL)
    send_ctrl_key(VK_C)
    time.sleep(0.075)
    copied = get_clipboard_text()
    if copied and copied != _SENTINEL:
        return copied, orig_clip, False

    # Nothing highlighted -> select entire input box (Ctrl+A -> Ctrl+C)
    send_ctrl_key(VK_A)
    time.sleep(0.045)
    send_ctrl_key(VK_C)
    time.sleep(0.085)
    copied_all = get_clipboard_text()
    if copied_all and copied_all != _SENTINEL:
        return copied_all, orig_clip, True

    # Restore clipboard immediately if nothing could be copied
    if orig_clip is not None:
        set_clipboard_text(orig_clip)
    return "", orig_clip, False


def paste_replacement_text(replacement: str, orig_clip: str | None) -> bool:
    """Paste replacement directly into the focused input box and restore previous clipboard."""
    if not set_clipboard_text(replacement):
        return False
    time.sleep(0.025)
    send_ctrl_key(VK_V)

    # Restore original clipboard shortly after target app processes Ctrl+V
    if orig_clip is not None:
        time.sleep(0.32)
        if get_clipboard_text() == replacement:
            set_clipboard_text(orig_clip)
    return True


class FloatingStatusToast(QWidget):
    """Tiny non-focus-stealing status pill near the cursor (never interrupts typing/Enter)."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._text = ""
        self._accent = QColor(56, 189, 248)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def show_toast(self, text: str, duration_ms: int = 1800, is_error: bool = False) -> None:
        self._text = text
        self._accent = QColor(245, 158, 11) if is_error else QColor(56, 189, 248)

        font = QFont("Segoe UI", 9.5, QFont.Weight.DemiBold)
        fm = self.fontMetrics()
        w = max(140, fm.horizontalAdvance(text) + 34)
        h = 32
        self.resize(w, h)

        cursor = QGuiApplication.primaryScreen()
        from PySide6.QtGui import QCursor

        pos = QCursor.pos()
        scr = QGuiApplication.screenAt(pos) or cursor
        avail = scr.availableGeometry()
        x = max(avail.left() + 8, min(pos.x() - w // 2, avail.right() - w - 8))
        y = max(avail.top() + 8, pos.y() - h - 18)
        self.move(x, y)

        self.show()
        self.raise_()
        self.update()
        self._hide_timer.start(duration_ms)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = self.rect().adjusted(1, 1, -2, -2)
        p.setBrush(QColor(15, 23, 42, 238))
        p.setPen(QPen(self._accent, 1.3))
        p.drawRoundedRect(r, 14, 14)

        p.setFont(QFont("Segoe UI", 9.5, QFont.Weight.DemiBold))
        p.setPen(QColor(241, 245, 249))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self._text)
        p.end()
