"""Desktop access that OpenCV's HighGUI does not offer: the only OS-specific
code of the mouse theremin (CLAUDE.md: OS-specific code in one place).

Windows (user32 / winmm through ctypes):
  cursor_pos()         screen position of the mouse pointer (GetCursorPos),
                       inside or outside the window: OpenCV only reports mouse
                       events while the pointer is over its window and has no
                       "left the window" event (docs/plan-faz0-faz1.md, 3.10).
  right_button_down()  physical right button (GetAsyncKeyState), so a release
                       outside the window is not missed.
  work_area()          desktop area without the taskbar
                       (SystemParametersInfoW SPI_GETWORKAREA), to pick a
                       window size that fits.
  timer_resolution_1ms()  timeBeginPeriod(1): otherwise cv2.waitKey(1) waits
                       for the 15.6 ms system tick (as in tools/cam_latency.py).
Elsewhere every function returns None / does nothing; the mouse theremin then
falls back to OpenCV's mouse events (see tools/mouse_theremin.py).

Coordinates: the process is left DPI-unaware, as Python is by default. With
display scaling (125 %, 150 %) Windows then gives this process scaled
("logical") coordinates in every call, GetCursorPos, the work area and the
window rectangle OpenCV reports alike, so they agree with each other. The
mouse theremin draws the computed pointer position so this can be checked by
eye (ear test T1).
"""

from __future__ import annotations

import contextlib
import sys

IS_WINDOWS = sys.platform == "win32"
SPI_GETWORKAREA = 0x0030
VK_RBUTTON = 0x02


def _user32():
    import ctypes
    return ctypes.windll.user32


def cursor_pos() -> tuple[int, int] | None:
    """Pointer position in screen coordinates; None outside Windows or on failure."""
    if not IS_WINDOWS:
        return None
    import ctypes
    from ctypes import wintypes
    pt = wintypes.POINT()
    if not _user32().GetCursorPos(ctypes.byref(pt)):
        return None
    return pt.x, pt.y


def right_button_down() -> bool | None:
    """Physical right mouse button held; None outside Windows."""
    if not IS_WINDOWS:
        return None
    return bool(_user32().GetAsyncKeyState(VK_RBUTTON) & 0x8000)


def work_area() -> tuple[int, int, int, int] | None:
    """(left, top, width, height) of the primary monitor's work area; None outside Windows."""
    if not IS_WINDOWS:
        return None
    import ctypes
    from ctypes import wintypes
    rect = wintypes.RECT()
    if not _user32().SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
        return None
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


@contextlib.contextmanager
def timer_resolution_1ms():
    """timeBeginPeriod(1) for the duration of the block; yields 'OK', 'error N' or 'skipped'."""
    if not IS_WINDOWS:
        yield "skipped"
        return
    import ctypes
    winmm = ctypes.WinDLL("winmm")
    rc = winmm.timeBeginPeriod(1)
    try:
        yield "OK" if rc == 0 else f"error {rc}"
    finally:
        if rc == 0:
            winmm.timeEndPeriod(1)


# Room for the title bar, the window borders and some slack, in the same
# (logical) pixels as the work area: ~31 px caption + 2 x 8 px borders.
FRAME_W = 40
FRAME_H = 80
DEFAULT_SIZE = (1280, 640)
MIN_SIZE = (640, 320)


def default_window_size(area: tuple[int, int, int, int] | None,
                        preferred: tuple[int, int] = DEFAULT_SIZE) -> tuple[int, int]:
    """Largest size up to `preferred` whose window fits the work area.

    Examples: 150 % scaling on a 1920 x 1080 panel is a 1280 x 720 logical
    screen, ~1280 x 672 work area with the taskbar -> 1240 x 592; at 125 %
    (1536 x 816 work area) the preferred 1280 x 640 fits. Rounded down to
    multiples of 8; never below MIN_SIZE.
    """
    w, h = preferred
    if area is not None:
        w = min(w, area[2] - FRAME_W)
        h = min(h, area[3] - FRAME_H)
    w, h = max(MIN_SIZE[0], w // 8 * 8), max(MIN_SIZE[1], h // 8 * 8)
    return w, h
