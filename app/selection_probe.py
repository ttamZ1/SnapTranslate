"""Fast pure-ctypes Windows UI Automation & highlight selection probe for Smart Alt+W.

Detects in ~3-80ms whether the user currently has highlighted text (tô đen) in the
active app, whether that surface is editable (chat input, Word, Notepad, <input>,
contenteditable) or read-only (webpage, Telegram message, PDF), and extracts exact
physical screen bounding boxes of the highlighted lines without extra dependencies.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field
import os
import re

import numpy as np

from app.capture import CaptureRegion, capture_region_image, get_virtual_desktop_bounds
from app.input_replace import get_clipboard_text, grab_selected_text_only

_ole32 = ctypes.windll.ole32
_oleaut32 = ctypes.windll.oleaut32
_user32 = ctypes.windll.user32

_CLSID_CUIAUTOMATION_STR = "{ff48dba4-60ef-4201-aa87-54103eef594e}"
_IID_IUIAUTOMATION_STR = "{30cbe57d-d9d0-452a-ab13-7ac5ac4825ee}"
_IID_TEXTPATTERN_STR = "{32eba289-3583-42c9-9c59-3b6d9a1e9b6a}"

_UIA_TEXT_PATTERN_ID = 10014
_UIA_CONTROL_TYPE_PROP = 30003
_UIA_CLASS_NAME_PROP = 30012
_UIA_IS_TEXT_AVAIL_PROP = 30040
_UIA_IS_VALUE_AVAIL_PROP = 30043
_UIA_VALUE_IS_READONLY_PROP = 30046
_UIA_IS_TEXT_EDIT_AVAIL_PROP = 30119
_UIA_IS_READONLY_ATTR = 40015

_UIA_COMBOBOX_CTRL = 50003
_UIA_EDIT_CTRL = 50004
_UIA_DOCUMENT_CTRL = 50030

_TERMINAL_CLASSES = {
    "ConsoleWindowClass",
    "CASCADIA_HOSTING_WINDOW_CLASS",
    "VirtualConsoleClass",
    "mintty",
    "PuTTY",
}

_EDIT_CLASS_HINTS = ("edit", "richedit", "scintilla", "textbox")


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, text: str) -> "_GUID":
        g = cls()
        hr = _ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
        if hr != 0:
            raise OSError(f"CLSIDFromString({text}) failed: {hr:#x}")
        return g


class _VARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", wintypes.WORD),
        ("r1", wintypes.WORD),
        ("r2", wintypes.WORD),
        ("r3", wintypes.WORD),
        ("val", ctypes.c_uint64),
        ("pad", ctypes.c_uint64),
    ]


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


_CLSID_UIA = _GUID.from_str(_CLSID_CUIAUTOMATION_STR)
_IID_UIA = _GUID.from_str(_IID_IUIAUTOMATION_STR)
_IID_TEXT_PATTERN = _GUID.from_str(_IID_TEXTPATTERN_STR)


@dataclass
class SelectionInfo:
    """Result of probing the foreground Windows application for highlighted text."""

    has_selection: bool = False
    text: str = ""
    is_editable: bool = False
    phys_rects: list[tuple[int, int, int, int]] = field(default_factory=list)
    orig_clip: str | None = None
    used_clipboard: bool = False
    control_type: int = 0
    app_class: str = ""


def _com_call(obj_ptr: ctypes.c_void_p, vtbl_idx: int, restype, *args_spec):
    argtypes = [a for a, _ in args_spec]
    vals = [v for _, v in args_spec]
    vtbl = ctypes.cast(obj_ptr, ctypes.POINTER(ctypes.c_void_p))[0]
    fn_ptr = ctypes.cast(vtbl, ctypes.POINTER(ctypes.c_void_p))[vtbl_idx]
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(fn_ptr)(obj_ptr, *vals)


def _com_release(obj_ptr: ctypes.c_void_p | None) -> None:
    if obj_ptr and obj_ptr.value:
        try:
            _com_call(obj_ptr, 2, ctypes.c_ulong)
        except Exception:
            pass


def _variant_to_py(var: _VARIANT):
    vt = var.vt
    if vt == 8 and var.val:  # VT_BSTR
        return ctypes.wstring_at(var.val)
    if vt == 11:  # VT_BOOL
        return ctypes.c_short(var.val & 0xFFFF).value != 0
    if vt == 3:  # VT_I4
        return ctypes.c_int32(var.val & 0xFFFFFFFF).value
    return None


def _get_uia_prop(elem: ctypes.c_void_p, prop_id: int):
    var = _VARIANT()
    hr = _com_call(
        elem,
        10,  # GetCurrentPropertyValue
        ctypes.c_long,
        (ctypes.c_int, prop_id),
        (ctypes.POINTER(_VARIANT), ctypes.byref(var)),
    )
    try:
        if hr == 0:
            return _variant_to_py(var)
        return None
    finally:
        _oleaut32.VariantClear(ctypes.byref(var))


def _get_hwnd_class(hwnd: int) -> str:
    if not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    n = _user32.GetClassNameW(wintypes.HWND(hwnd), buf, 256)
    return buf.value[:n] if n > 0 else ""


def _get_foreground_info() -> tuple[int, int, str, bool, str]:
    """Return (fg_hwnd, fg_pid, fg_class, has_caret, focus_class)."""
    fg = int(_user32.GetForegroundWindow() or 0)
    if not fg:
        return 0, 0, "", False, ""
    pid = wintypes.DWORD(0)
    tid = _user32.GetWindowThreadProcessId(wintypes.HWND(fg), ctypes.byref(pid))
    fg_class = _get_hwnd_class(fg)

    gti = _GUITHREADINFO()
    gti.cbSize = ctypes.sizeof(_GUITHREADINFO)
    has_caret = False
    focus_class = ""
    if tid and _user32.GetGUIThreadInfo(tid, ctypes.byref(gti)):
        has_caret = bool(gti.hwndCaret)
        if gti.hwndFocus:
            focus_class = _get_hwnd_class(int(gti.hwndFocus))
    return fg, int(pid.value), fg_class, has_caret, focus_class


def _clean_uia_text(raw: str) -> str:
    if not raw:
        return ""
    cleaned = raw.replace("\ufffc", "").replace("\r\n", "\n").replace("\r", "\n")
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _extract_safearray_rects(sa_ptr: ctypes.c_void_p) -> list[tuple[int, int, int, int]]:
    rects: list[tuple[int, int, int, int]] = []
    if not sa_ptr or not sa_ptr.value:
        return rects
    try:
        lb = ctypes.c_long(0)
        ub = ctypes.c_long(-1)
        if _oleaut32.SafeArrayGetLBound(sa_ptr, 1, ctypes.byref(lb)) != 0:
            return rects
        if _oleaut32.SafeArrayGetUBound(sa_ptr, 1, ctypes.byref(ub)) != 0:
            return rects
        count = ub.value - lb.value + 1
        if count < 4:
            return rects
        data_ptr = ctypes.c_void_p()
        if _oleaut32.SafeArrayAccessData(sa_ptr, ctypes.byref(data_ptr)) != 0:
            return rects
        try:
            arr = (ctypes.c_double * count).from_address(data_ptr.value)
            for i in range(0, count - 3, 4):
                x, y, w, h = arr[i], arr[i + 1], arr[i + 2], arr[i + 3]
                if w >= 4.0 and h >= 6.0:
                    rects.append((int(round(x)), int(round(y)), int(round(w)), int(round(h))))
        finally:
            _oleaut32.SafeArrayUnaccessData(sa_ptr)
    finally:
        _oleaut32.SafeArrayDestroy(sa_ptr)
    return rects


def _resolve_editability(
    *,
    control_type: int,
    is_value_avail: bool | None,
    value_is_readonly: bool | None,
    is_text_edit_avail: bool | None,
    range_is_readonly: bool | None,
    has_caret: bool,
    focus_class: str,
    uia_class: str,
) -> bool:
    """Accurately distinguish editable text inputs from read-only webpages/messages."""
    if isinstance(range_is_readonly, bool):
        return not range_is_readonly
    if control_type == _UIA_EDIT_CTRL:
        return value_is_readonly is not True
    if is_text_edit_avail is True:
        return value_is_readonly is not True
    if control_type == _UIA_COMBOBOX_CTRL and is_value_avail is True:
        return value_is_readonly is False
    if is_value_avail is True and value_is_readonly is False:
        return True
    if control_type == _UIA_DOCUMENT_CTRL and value_is_readonly is True and is_text_edit_avail is not True:
        return False

    cls_low = f"{focus_class} {uia_class}".lower()
    if any(h in cls_low for h in _EDIT_CLASS_HINTS):
        return value_is_readonly is not True
    if has_caret and control_type not in (_UIA_DOCUMENT_CTRL,):
        return True
    return False


def _probe_uia_focused(has_caret: bool, focus_class: str) -> tuple[str, list[tuple[int, int, int, int]], bool, int]:
    """Query UI Automation for the focused element's active selection & editability."""
    uia_text = ""
    phys_rects: list[tuple[int, int, int, int]] = []
    control_type = 0
    is_editable = False

    com_inited = False
    uia = ctypes.c_void_p()
    focused = ctypes.c_void_p()
    tp = ctypes.c_void_p()
    arr = ctypes.c_void_p()

    try:
        hr_init = _ole32.CoInitializeEx(None, 0x0)  # COINIT_MULTITHREADED
        com_inited = hr_init in (0, 1)  # S_OK or S_FALSE

        hr_ci = _ole32.CoCreateInstance(
            ctypes.byref(_CLSID_UIA),
            None,
            0x1,  # CLSCTX_INPROC_SERVER
            ctypes.byref(_IID_UIA),
            ctypes.byref(uia),
        )
        if hr_ci != 0 or not uia.value:
            return "", [], has_caret, 0

        hr_f = _com_call(
            uia, 8, ctypes.c_long, (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(focused))
        )
        if hr_f != 0 or not focused.value:
            return "", [], has_caret, 0

        control_type = int(_get_uia_prop(focused, _UIA_CONTROL_TYPE_PROP) or 0)
        uia_class = str(_get_uia_prop(focused, _UIA_CLASS_NAME_PROP) or "")
        is_value_avail = _get_uia_prop(focused, _UIA_IS_VALUE_AVAIL_PROP)
        value_is_readonly = _get_uia_prop(focused, _UIA_VALUE_IS_READONLY_PROP)
        is_text_edit_avail = _get_uia_prop(focused, _UIA_IS_TEXT_EDIT_AVAIL_PROP)
        range_is_readonly: bool | None = None

        hr_tp = _com_call(
            focused,
            14,  # GetCurrentPatternAs
            ctypes.c_long,
            (ctypes.c_int, _UIA_TEXT_PATTERN_ID),
            (ctypes.POINTER(_GUID), ctypes.byref(_IID_TEXT_PATTERN)),
            (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(tp)),
        )
        if hr_tp == 0 and tp.value:
            hr_sel = _com_call(
                tp, 5, ctypes.c_long, (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(arr))
            )
            if hr_sel == 0 and arr.value:
                length = ctypes.c_int(0)
                if _com_call(arr, 3, ctypes.c_long, (ctypes.POINTER(ctypes.c_int), ctypes.byref(length))) == 0:
                    parts: list[str] = []
                    for idx in range(min(length.value, 6)):
                        rng = ctypes.c_void_p()
                        hr_el = _com_call(
                            arr,
                            4,  # GetElement
                            ctypes.c_long,
                            (ctypes.c_int, idx),
                            (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(rng)),
                        )
                        if hr_el != 0 or not rng.value:
                            continue
                        try:
                            bstr = ctypes.c_void_p()
                            hr_t = _com_call(
                                rng,
                                12,  # GetText
                                ctypes.c_long,
                                (ctypes.c_int, 16000),
                                (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(bstr)),
                            )
                            seg = ""
                            if hr_t == 0 and bstr.value:
                                seg = _clean_uia_text(ctypes.wstring_at(bstr.value))
                            if bstr.value:
                                _oleaut32.SysFreeString(bstr)

                            if seg:
                                parts.append(seg)
                                if range_is_readonly is None:
                                    v_ro = _VARIANT()
                                    hr_ro = _com_call(
                                        rng,
                                        9,  # GetAttributeValue
                                        ctypes.c_long,
                                        (ctypes.c_int, _UIA_IS_READONLY_ATTR),
                                        (ctypes.POINTER(_VARIANT), ctypes.byref(v_ro)),
                                    )
                                    try:
                                        if hr_ro == 0 and v_ro.vt == 11:
                                            range_is_readonly = ctypes.c_short(v_ro.val & 0xFFFF).value != 0
                                    finally:
                                        _oleaut32.VariantClear(ctypes.byref(v_ro))

                                sa = ctypes.c_void_p()
                                hr_br = _com_call(
                                    rng,
                                    10,  # GetBoundingRectangles
                                    ctypes.c_long,
                                    (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(sa)),
                                )
                                if hr_br == 0 and sa.value:
                                    phys_rects.extend(_extract_safearray_rects(sa))
                        finally:
                            _com_release(rng)
                    uia_text = "\n".join(parts).strip()

        is_editable = _resolve_editability(
            control_type=control_type,
            is_value_avail=is_value_avail,
            value_is_readonly=value_is_readonly,
            is_text_edit_avail=is_text_edit_avail,
            range_is_readonly=range_is_readonly,
            has_caret=has_caret,
            focus_class=focus_class,
            uia_class=uia_class,
        )
    except Exception:
        is_editable = has_caret
    finally:
        _com_release(arr)
        _com_release(tp)
        _com_release(focused)
        _com_release(uia)
        if com_inited:
            try:
                _ole32.CoUninitialize()
            except Exception:
                pass

    return uia_text, phys_rects, is_editable, control_type


def probe_active_selection(own_pid: int | None = None) -> SelectionInfo:
    """Detect whether text is currently highlighted (tô đen) in the active window.

    - Fast path (~3ms): Windows UI Automation extracts text, exact line rects, and editability
      with zero clipboard disruption.
    - Fallback (~75ms): For apps without UIA TextSelection (e.g. Qt Telegram messages, PDF),
      probes strictly via Ctrl+C (never Ctrl+A), skipping terminals so SIGINT is never sent.
    """
    pid_self = own_pid if own_pid is not None else os.getpid()
    _fg, fg_pid, fg_class, has_caret, focus_class = _get_foreground_info()
    if fg_pid == pid_self:
        return SelectionInfo(has_selection=False, app_class=fg_class)

    uia_text, phys_rects, is_editable, ctrl_type = _probe_uia_focused(has_caret, focus_class)
    if uia_text:
        orig_clip = get_clipboard_text() if is_editable else None
        return SelectionInfo(
            has_selection=True,
            text=uia_text,
            is_editable=is_editable,
            phys_rects=phys_rects,
            orig_clip=orig_clip,
            used_clipboard=False,
            control_type=ctrl_type,
            app_class=fg_class,
        )

    # Never send Ctrl+C to terminal windows (could interrupt a running command!)
    if fg_class in _TERMINAL_CLASSES:
        return SelectionInfo(has_selection=False, control_type=ctrl_type, app_class=fg_class)

    # Fallback: Ctrl+C only (never Ctrl+A!) to detect highlighted text in Qt/PDF/Electron edge cases
    copied, orig_clip = grab_selected_text_only(restore_immediately=not is_editable)
    if copied.strip():
        return SelectionInfo(
            has_selection=True,
            text=copied.strip(),
            is_editable=is_editable,
            phys_rects=[],
            orig_clip=orig_clip,
            used_clipboard=True,
            control_type=ctrl_type,
            app_class=fg_class,
        )

    return SelectionInfo(has_selection=False, control_type=ctrl_type, app_class=fg_class)


def sample_surround_colors(
    phys_rect: tuple[int, int, int, int],
) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """Sample page/bubble background color OUTSIDE a highlighted rect (avoiding selection blue)."""
    default_bg = (15, 23, 42)
    default_fg = (248, 250, 252)
    try:
        x, y, w, h = phys_rect
        bounds = get_virtual_desktop_bounds()
        margin = 14
        sx0 = max(bounds.left, x - margin)
        sy0 = max(bounds.top, y - margin)
        sx1 = min(bounds.left + bounds.width, x + w + margin)
        sy1 = min(bounds.top + bounds.height, y + h + margin)
        if sx1 - sx0 < 12 or sy1 - sy0 < 12:
            return default_bg, default_fg

        img = capture_region_image(CaptureRegion(sx0, sy0, sx1 - sx0, sy1 - sy0))
        arr = np.asarray(img, dtype=np.uint8)
        H, W, _ = arr.shape

        # Collect 4 thin border strips around the outside of the highlighted text
        strips = []
        top_strip = max(2, min(6, (y - sy0) - 2))
        if y - sy0 >= 4:
            strips.append(arr[:top_strip, :, :].reshape(-1, 3))
        bot_start = (y + h) - sy0 + 2
        if bot_start < H - 2:
            strips.append(arr[bot_start:min(H, bot_start + 6), :, :].reshape(-1, 3))
        if x - sx0 >= 4:
            strips.append(arr[:, :max(2, min(5, (x - sx0) - 2)), :].reshape(-1, 3))
        right_start = (x + w) - sx0 + 2
        if right_start < W - 2:
            strips.append(arr[:, right_start:min(W, right_start + 5), :].reshape(-1, 3))

        if not strips:
            return default_bg, default_fg

        border = np.concatenate(strips, axis=0)
        if border.size == 0:
            return default_bg, default_fg

        med = np.median(border, axis=0)
        bg_rgb = (int(med[0]), int(med[1]), int(med[2]))
        luma = 0.299 * bg_rgb[0] + 0.587 * bg_rgb[1] + 0.114 * bg_rgb[2]
        fg_rgb = (15, 23, 42) if luma >= 145.0 else (248, 250, 252)
        return bg_rgb, fg_rgb
    except Exception:
        return default_bg, default_fg


def union_phys_rects(rects: list[tuple[int, int, int, int]]) -> tuple[int, int, int, int] | None:
    """Compute bounding union of physical selection line rects, ignoring wild outliers."""
    valid = [(x, y, w, h) for (x, y, w, h) in rects if w >= 4 and h >= 6]
    if not valid:
        return None
    x0 = min(r[0] for r in valid)
    y0 = min(r[1] for r in valid)
    x1 = max(r[0] + r[2] for r in valid)
    y1 = max(r[1] + r[3] for r in valid)
    return (x0, y0, max(24, x1 - x0), max(18, y1 - y0))
