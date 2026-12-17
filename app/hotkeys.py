"""Native Win32 RegisterHotKey bridge for Qt6 (zero keyboard hook overhead)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter
from PySide6.QtWidgets import QWidget

WM_HOTKEY = 0x0312

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_SPECIAL_VK: dict[str, int] = {
    "SPACE": 0x20,
    "TAB": 0x09,
    "ESC": 0x1B,
    "F1": 0x70,
    "F2": 0x71,
    "F3": 0x72,
    "F4": 0x73,
    "F5": 0x74,
    "F6": 0x75,
    "F7": 0x76,
    "F8": 0x77,
    "F9": 0x78,
    "F10": 0x79,
    "F11": 0x7A,
    "F12": 0x7B,
}


def parse_hotkey(combo: str) -> tuple[int, int]:
    """Parse strings like 'Alt+Q' or 'Ctrl+Shift+D' into (modifiers, vk)."""
    parts = [p.strip().upper() for p in combo.split("+") if p.strip()]
    mods = MOD_NOREPEAT
    vk = 0
    for part in parts:
        if part in ("ALT",):
            mods |= MOD_ALT
        elif part in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif part in ("SHIFT",):
            mods |= MOD_SHIFT
        elif part in ("WIN", "META", "SUPER"):
            mods |= MOD_WIN
        elif part in _SPECIAL_VK:
            vk = _SPECIAL_VK[part]
        elif len(part) == 1 and part.isalnum():
            vk = ord(part)
        else:
            raise ValueError(f"Phím tắt không hợp lệ: {combo}")
    if vk == 0:
        raise ValueError(f"Thiếu phím chính trong phím tắt: {combo}")
    return mods, vk


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


class GlobalHotkeyManager(QAbstractNativeEventFilter):
    """Registers Windows system-wide hotkeys without installing keyboard hooks."""

    def __init__(self) -> None:
        super().__init__()
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._next_id = 100
        # Dedicated hidden native window ensures WM_HOTKEY is never dropped by modal loops
        self._sink = QWidget()
        self._hwnd = int(self._sink.winId())

    def register(self, combo: str, callback: Callable[[], None]) -> tuple[int, bool]:
        mods, vk = parse_hotkey(combo)
        hk_id = self._next_id
        self._next_id += 1
        ok = bool(ctypes.windll.user32.RegisterHotKey(wintypes.HWND(self._hwnd), hk_id, mods, vk))
        if ok:
            self._callbacks[hk_id] = callback
        return hk_id, ok

    def unregister_all(self) -> None:
        for hk_id in list(self._callbacks.keys()):
            ctypes.windll.user32.UnregisterHotKey(wintypes.HWND(self._hwnd), hk_id)
        self._callbacks.clear()

    def nativeEventFilter(self, eventType, message):
        if eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = _MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    cb = self._callbacks.get(int(msg.wParam))
                    if cb is not None:
                        cb()
                        return True, 0
            except Exception:
                pass
        return False, 0
