"""In-memory multi-monitor DPI-accurate screen region capture (no files saved)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass

import mss
from PIL import Image


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


@dataclass(frozen=True)
class CaptureRegion:
    """Physical pixel coordinates matching Windows desktop & mss."""

    left: int
    top: int
    width: int
    height: int

    @property
    def is_valid(self) -> bool:
        return self.width >= 6 and self.height >= 6


def get_physical_cursor_pos() -> tuple[int, int]:
    """Return exact physical cursor position in Windows virtual desktop coordinates."""
    pt = POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def get_window_physical_rect(hwnd: int) -> CaptureRegion:
    """Return exact physical screen rect of a Win32 HWND."""
    rect = RECT()
    ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    return CaptureRegion(
        left=int(rect.left),
        top=int(rect.top),
        width=max(0, int(rect.right - rect.left)),
        height=max(0, int(rect.bottom - rect.top)),
    )


def get_virtual_desktop_bounds() -> CaptureRegion:
    """Return the physical virtual desktop bounding box across all monitors."""
    user32 = ctypes.windll.user32
    left = int(user32.GetSystemMetrics(76))   # SM_XVIRTUALSCREEN
    top = int(user32.GetSystemMetrics(77))    # SM_YVIRTUALSCREEN
    width = int(user32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
    height = int(user32.GetSystemMetrics(79)) # SM_CYVIRTUALSCREEN
    return CaptureRegion(left=left, top=top, width=width, height=height)


def capture_region_image(region: CaptureRegion) -> Image.Image:
    """Capture a screen region purely into RAM as a PIL RGB Image.

    Uses standard Windows GDI/Desktop API via mss. Respects OS/DRM capture
    protections (WDA_EXCLUDEFROMCAPTURE / HDCP / DRM) and never writes image
    files to disk.
    """
    if not region.is_valid:
        raise ValueError("Vùng chọn quá nhỏ để nhận diện chữ.")

    bounds = get_virtual_desktop_bounds()
    left = max(bounds.left, region.left)
    top = max(bounds.top, region.top)
    right = min(bounds.left + bounds.width, region.left + region.width)
    bottom = min(bounds.top + bounds.height, region.top + region.height)
    width = right - left
    height = bottom - top

    if width < 6 or height < 6:
        raise ValueError("Vùng chọn nằm ngoài màn hình hoặc quá nhỏ.")

    monitor = {"left": left, "top": top, "width": width, "height": height}
    sct_cls = getattr(mss, "MSS", mss.mss)
    with sct_cls() as sct:
        raw = sct.grab(monitor)
        return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")


WDA_EXCLUDEFROMCAPTURE = 0x00000011


def exclude_own_window_from_capture(hwnd: int) -> bool:
    """Exclude our own overlay HWND from screen capture (Win10 2004+/Win11).

    Prevents flicker and self-capture loops in Live In-Place AR mode without
    ever hiding the overlay from the user's screen.
    """
    try:
        return bool(
            ctypes.windll.user32.SetWindowDisplayAffinity(
                wintypes.HWND(hwnd), WDA_EXCLUDEFROMCAPTURE
            )
        )
    except Exception:
        return False


def is_solid_black_frame(image: Image.Image) -> bool:
    """Detect if a captured region is completely black (e.g., DRM/protected window)."""
    thumb = image.resize((32, 32)).convert("L")
    extrema = thumb.getextrema()
    return extrema[1] <= 3
