"""Cam-to-screen latency (Phase 0, decision 4): counter mode and automatic flash mode.

--mode counter (default): ms counter next to the live camera frame. Point the
camera at the window and photograph the screen with a phone:
    latency = live counter - counter visible inside the camera frame

--mode flash: a large area of the window switches black <-> white at random
intervals (default 400-700 ms, so the switches do not phase-lock to a 30 fps
camera). Change time = perf_counter right after imshow + waitKey return.
A calibration (black, white, black) finds the region of the camera frame that
follows the flash area (ROI) and its black / white levels. For each change,
the first camera frame whose normalized ROI brightness crosses 0.5 gives
    latency = frame arrival time - change time
Rising (black -> white) and falling (white -> black) edges are reported
separately; display response times can differ. A short recalibration at the
end reports how far the black / white levels drifted (auto exposure).
The camera preview is shown only during setup and as a still image with the
ROI afterwards: a live preview would itself flash, one latency later, inside
the camera's view.

Both modes measure camera + capture + drawing + display latency together, so
the result is an upper bound for the camera latency (the audio path has no
display). Webcams read rows top to bottom over about one frame time (rolling
shutter), so flash mode prints the ROI's vertical position in the frame.

Camera frames are read in their own thread; the counter is redrawn as fast as
the draw loop runs. In a single loop the counter would only change once per
camera frame (~33 ms steps at 30 fps) and the reading would be that coarse.

Windows timer resolution is ~15.6 ms by default, so cv2.waitKey(1) can block
for ~16 ms. The tool calls winmm.timeBeginPeriod(1) while it runs and
timeEndPeriod(1) on exit, and prints the measured draw-loop interval.

Usage (Windows, venv active):
    python tools\\cam_latency.py --backend dshow
    python tools\\cam_latency.py --backend dshow --mode flash            (camera facing an external monitor)
    python tools\\cam_latency.py --backend dshow --mode flash --mirror   (camera filming the screen in a mirror)
Keys: q or Esc quits; in flash mode Space starts once the flash area is visible in the preview.
Statistics are printed on exit.

Standalone: no imports from src/theremin.
"""

from __future__ import annotations

import argparse
import contextlib
import math
import os
import random
import sys
import threading
import time

import numpy as np

BACKENDS = ("dshow", "msmf", "v4l2")
MSMF_HW_ENV = "OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS"
# Same order as tools/camera_probe.py (see its docstring for the reasons).
SET_ORDER = {
    "dshow": ("FPS", "WIDTH", "HEIGHT", "FOURCC"),
    "msmf": ("WIDTH", "HEIGHT", "FPS", "FOURCC"),
    "v4l2": ("FOURCC", "WIDTH", "HEIGHT", "FPS"),
}
WINDOW = "cam_latency (q / Esc to quit)"
SMALL_WIDTH = 160      # flash mode analyses a downscaled grayscale copy of each frame
ROI_MIN_AREA = 0.002   # ROI must cover at least 0.2 % of the frame
ROI_WARN_AREA = 0.5    # above this, auto exposure is likely to react to the flash


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--backend", choices=BACKENDS, required=True)
    p.add_argument("--device", type=int, default=0)
    p.add_argument("--width", type=int, default=640)
    p.add_argument("--height", type=int, default=480)
    p.add_argument("--fps", type=float, default=30.0, help="requested fps; 0 = do not set")
    p.add_argument("--fourcc", default="MJPG", help="requested FOURCC; empty string = do not set")
    p.add_argument("--msmf-hw-transforms", choices=("on", "off"), default="on",
                   help=f"sets {MSMF_HW_ENV} before cv2 is imported (MSMF only)")
    p.add_argument("--mirror", action="store_true",
                   help="flip the camera frame horizontally (camera filming the screen through a mirror)")
    p.add_argument("--panel-width", type=int, default=520, help="width of the counter panel in pixels")
    p.add_argument("--warmup", type=float, default=1.0,
                   help="seconds excluded from the draw-loop and camera statistics")
    p.add_argument("--mode", choices=("counter", "flash"), default="counter")
    p.add_argument("--flashes", type=int, default=40,
                   help="flash mode: number of black/white changes (about half rising, half falling)")
    p.add_argument("--interval-min", type=float, default=0.4, help="flash mode: shortest gap between changes, s")
    p.add_argument("--interval-max", type=float, default=0.7, help="flash mode: longest gap between changes, s")
    p.add_argument("--calibration", type=float, default=1.0, help="flash mode: seconds per calibration step")
    p.add_argument("--flash-size", type=int, default=480, help="flash mode: side of the flash square, px")
    p.add_argument("--min-contrast", type=float, default=20.0,
                   help="flash mode: minimum white-black difference in the ROI (gray levels 0-255)")
    p.add_argument("--seed", type=int, help="flash mode: random seed for the change intervals")
    args = p.parse_args(argv)
    if len(args.fourcc) not in (0, 4):
        p.error("--fourcc must be 4 characters")
    if not 0 < args.interval_min <= args.interval_max:
        p.error("need 0 < --interval-min <= --interval-max")
    if args.flashes < 2:
        p.error("--flashes must be at least 2")
    return args


def interval_stats(timestamps) -> dict[str, float]:
    """Interval statistics in milliseconds from perf_counter timestamps (s)."""
    t = np.asarray(timestamps, dtype=np.float64)
    if t.size < 2:
        return {"n": 0, "rate_hz": float("nan"), "mean_ms": float("nan"),
                "p95_ms": float("nan"), "max_ms": float("nan")}
    dt_ms = np.diff(t) * 1000.0
    return {
        "n": int(dt_ms.size),
        "rate_hz": dt_ms.size / float(t[-1] - t[0]),
        "mean_ms": float(dt_ms.mean()),
        "p95_ms": float(np.percentile(dt_ms, 95)),
        "max_ms": float(dt_ms.max()),
    }


# --- Windows-specific code, kept in one place ---------------------------------

@contextlib.contextmanager
def timer_resolution_1ms():
    """timeBeginPeriod(1) for the duration of the block; no-op outside Windows."""
    if sys.platform != "win32":
        print("Timer resolution: not Windows, timeBeginPeriod skipped.")
        yield "skipped"
        return
    import ctypes
    winmm = ctypes.WinDLL("winmm")
    rc = winmm.timeBeginPeriod(1)
    status = "OK" if rc == 0 else f"error {rc}"
    print(f"Timer resolution: timeBeginPeriod(1) -> {status}")
    try:
        yield status
    finally:
        if rc == 0:
            winmm.timeEndPeriod(1)


def primary_display_hz() -> int | None:
    """Refresh rate of the primary display (GetDeviceCaps VREFRESH); None outside Windows."""
    if sys.platform != "win32":
        return None
    import ctypes
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    hdc = user32.GetDC(0)
    try:
        hz = gdi32.GetDeviceCaps(hdc, 116)  # VREFRESH
    finally:
        user32.ReleaseDC(0, hdc)
    return hz if hz > 1 else None  # 0 or 1 means "hardware default", unknown


def window_display_hz(title: str) -> tuple[int, str] | None:
    """Refresh rate and device name of the display the window is on.

    FindWindowW (OpenCV uses the window name as its title) -> MonitorFromWindow
    -> GetMonitorInfoW (device name) -> EnumDisplaySettingsW (current mode).
    None outside Windows or when any step fails.
    """
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
                    ("szDevice", wintypes.WCHAR * 32)]

    class DEVMODEW(ctypes.Structure):
        _fields_ = [("dmDeviceName", wintypes.WCHAR * 32), ("dmSpecVersion", wintypes.WORD),
                    ("dmDriverVersion", wintypes.WORD), ("dmSize", wintypes.WORD),
                    ("dmDriverExtra", wintypes.WORD), ("dmFields", wintypes.DWORD),
                    ("dmPositionX", wintypes.LONG), ("dmPositionY", wintypes.LONG),
                    ("dmDisplayOrientation", wintypes.DWORD), ("dmDisplayFixedOutput", wintypes.DWORD),
                    ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short),
                    ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short),
                    ("dmCollate", ctypes.c_short), ("dmFormName", wintypes.WCHAR * 32),
                    ("dmLogPixels", wintypes.WORD), ("dmBitsPerPel", wintypes.DWORD),
                    ("dmPelsWidth", wintypes.DWORD), ("dmPelsHeight", wintypes.DWORD),
                    ("dmDisplayFlags", wintypes.DWORD), ("dmDisplayFrequency", wintypes.DWORD),
                    ("dmICMMethod", wintypes.DWORD), ("dmICMIntent", wintypes.DWORD),
                    ("dmMediaType", wintypes.DWORD), ("dmDitherType", wintypes.DWORD),
                    ("dmReserved1", wintypes.DWORD), ("dmReserved2", wintypes.DWORD),
                    ("dmPanningWidth", wintypes.DWORD), ("dmPanningHeight", wintypes.DWORD)]

    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = wintypes.HWND
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    hwnd = user32.FindWindowW(None, title)
    if not hwnd:
        return None
    monitor = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    info = MONITORINFOEXW()
    info.cbSize = ctypes.sizeof(MONITORINFOEXW)
    if not monitor or not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return None
    mode = DEVMODEW()
    mode.dmSize = ctypes.sizeof(DEVMODEW)
    if not user32.EnumDisplaySettingsW(info.szDevice, -1, ctypes.byref(mode)):  # ENUM_CURRENT_SETTINGS
        return None
    hz = int(mode.dmDisplayFrequency)
    return (hz, info.szDevice) if hz > 1 else None


def report_window_hz(primary_hz: int | None) -> int | None:
    """Print the window's display rate; return it, or the primary rate if unknown."""
    found = window_display_hz(WINDOW)
    if found is None:
        print(f"Window display refresh rate: unknown, using the primary display ({primary_hz or 'unknown'} Hz)")
        return primary_hz
    hz, device = found
    print(f"Window display refresh rate: {hz} Hz ({device})")
    return hz


# --- Camera thread ------------------------------------------------------------

class CameraReader(threading.Thread):
    """Reads frames continuously; the newest frame replaces the previous one."""

    def __init__(self, cap, cv2=None):
        super().__init__(daemon=True)
        self.cap = cap
        self.cv2 = cv2
        self.frame = None          # replaced as a whole; reference assignment is atomic
        self.stamps: list[float] = []
        self.failed = 0
        self.stop = threading.Event()
        self.record = threading.Event()   # flash mode: keep a small gray copy of every frame
        self.recorded: list[tuple[float, np.ndarray]] = []

    def run(self) -> None:
        while not self.stop.is_set():
            ok, frame = self.cap.read()
            if not ok:
                self.failed += 1
                time.sleep(0.005)
                continue
            t = time.perf_counter()
            self.stamps.append(t)
            self.frame = frame
            if self.record.is_set():
                self.recorded.append((t, small_gray(self.cv2, frame)))


def small_gray(cv2, frame: np.ndarray) -> np.ndarray:
    h, w = frame.shape[:2]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, (SMALL_WIDTH, max(1, round(SMALL_WIDTH * h / w))),
                      interpolation=cv2.INTER_AREA)


# --- Flash mode analysis (pure functions, tested without a camera) -----------

class RoiError(RuntimeError):
    pass


def find_roi(black: np.ndarray, white: np.ndarray, min_contrast: float) -> dict:
    """Region of the camera frame that brightens when the flash area turns white.

    black / white: mean grayscale images over the calibration steps. Pixels
    brighter by at least half of the strongest change (and min_contrast)
    are candidates; the largest connected group of them, eroded by one pixel
    to drop partly covered edge pixels, is the ROI.
    """
    import cv2
    diff = white.astype(np.float64) - black.astype(np.float64)
    peak = float(np.percentile(diff, 99.5))
    if peak < min_contrast:
        raise RoiError(f"no region got brighter by {min_contrast:g} gray levels (strongest change "
                       f"{peak:.1f}). The camera does not see the flash area: aim the camera or the mirror.")
    mask = ((diff >= 0.5 * peak) & (diff >= min_contrast)).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n < 2:
        raise RoiError("no connected bright region found; aim the camera or the mirror.")
    best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    roi = (labels == best).astype(np.uint8)
    eroded = cv2.erode(roi, np.ones((3, 3), np.uint8))
    if eroded.any():
        roi = eroded
    roi = roi.astype(bool)
    area = float(roi.mean())
    if area < ROI_MIN_AREA:
        raise RoiError(f"bright region too small ({area * 100:.2f} % of the frame); "
                       "bring the screen or the mirror closer so the flash area looks bigger.")
    contrast = float(np.median(diff[roi]))
    if contrast < min_contrast:
        raise RoiError(f"contrast in the region is {contrast:.1f} gray levels, below {min_contrast:g}.")
    rows = np.flatnonzero(roi.any(axis=1))
    cols = np.flatnonzero(roi.any(axis=0))
    h = roi.shape[0]
    return {
        "mask": roi, "area": area, "contrast": contrast,
        "bbox": (int(cols[0]), int(rows[0]), int(cols[-1] - cols[0] + 1), int(rows[-1] - rows[0] + 1)),
        "top_pct": 100.0 * rows[0] / h, "bottom_pct": 100.0 * (rows[-1] + 1) / h,
    }


def roi_levels(frames, mask: np.ndarray) -> np.ndarray:
    return np.array([float(f[mask].mean()) for f in frames])


def detect_edges(changes, frame_t, level, end_t: float) -> list[dict]:
    """Latency of every change.

    changes: list of (change_time, direction) with direction +1 (to white) or
    -1 (to black). frame_t / level: frame arrival times and ROI brightness
    normalized to black = 0, white = 1. A change is measured by the first frame
    after it that crosses 0.5 in its direction, before the next change. It is
    skipped (latency None) when the last frame before the change was not yet
    on the old side, i.e. the previous change had not settled.
    """
    frame_t = np.asarray(frame_t, dtype=np.float64)
    level = np.asarray(level, dtype=np.float64)
    out = []
    for i, (t_c, d) in enumerate(changes):
        t_next = changes[i + 1][0] if i + 1 < len(changes) else end_t
        before = np.flatnonzero(frame_t <= t_c)
        settled = bool(before.size) and ((level[before[-1]] < 0.5) if d > 0 else (level[before[-1]] > 0.5))
        after = np.flatnonzero((frame_t > t_c) & (frame_t < t_next))
        crossed = after[level[after] > 0.5] if d > 0 else after[level[after] < 0.5]
        latency = float(frame_t[crossed[0]] - t_c) if settled and crossed.size else None
        out.append({"time": t_c, "direction": d, "latency": latency,
                    "reason": None if latency is not None else ("not settled" if not settled else "no crossing")})
    return out


def edge_stats(latencies_s) -> dict[str, float]:
    a = np.asarray([x for x in latencies_s if x is not None], dtype=np.float64) * 1000.0
    if a.size == 0:
        return {"n": 0, "mean_ms": math.nan, "p50_ms": math.nan, "min_ms": math.nan,
                "max_ms": math.nan, "std_ms": math.nan}
    return {"n": int(a.size), "mean_ms": float(a.mean()), "p50_ms": float(np.median(a)),
            "min_ms": float(a.min()), "max_ms": float(a.max()), "std_ms": float(a.std())}


def change_intervals(n: int, lo: float, hi: float, seed: int | None) -> list[float]:
    rng = random.Random(seed)
    return [rng.uniform(lo, hi) for _ in range(n)]


def open_camera(cv2, args):
    api = {"dshow": cv2.CAP_DSHOW, "msmf": cv2.CAP_MSMF, "v4l2": cv2.CAP_V4L2}[args.backend]
    cap = cv2.VideoCapture(args.device, api)
    if not cap.isOpened():
        return None
    props = {
        "FPS": (cv2.CAP_PROP_FPS, args.fps if args.fps > 0 else None),
        "WIDTH": (cv2.CAP_PROP_FRAME_WIDTH, args.width),
        "HEIGHT": (cv2.CAP_PROP_FRAME_HEIGHT, args.height),
        "FOURCC": (cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*args.fourcc) if args.fourcc else None),
    }
    for name in SET_ORDER[args.backend]:
        prop, value = props[name]
        if value is not None:
            cap.set(prop, value)
    return cap


def run_counter(cv2, args, reader, timer_status, display_hz):
    draw_stamps: list[float] = []
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.namedWindow(WINDOW, cv2.WINDOW_AUTOSIZE)
    t_start = time.perf_counter()
    while True:
        frame = reader.frame
        if frame is None:
            if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                break
            continue
        h = frame.shape[0]
        canvas = np.zeros((h, args.panel_width + frame.shape[1], 3), dtype=np.uint8)
        canvas[:, args.panel_width:] = frame[:, ::-1] if args.mirror else frame

        now = time.perf_counter()
        counter_ms = int((now - t_start) * 1000.0) % 1_000_000
        cv2.putText(canvas, f"{counter_ms:06d}", (10, h // 2), font, 2.6,
                    (255, 255, 255), 6, cv2.LINE_AA)
        cv2.putText(canvas, "ms", (10, h // 2 + 50), font, 1.0,
                    (200, 200, 200), 2, cv2.LINE_AA)
        cv2.imshow(WINDOW, canvas)
        draw_stamps.append(now)
        if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
            break
        if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
            break
    window_hz = report_window_hz(display_hz)  # window still open: where the counter was shown
    return draw_stamps, t_start, window_hz


class FlashWindow:
    """Flash square on the left, preview panel on the right."""

    def __init__(self, cv2, args, frame_shape):
        self.cv2 = cv2
        self.args = args
        self.size = args.flash_size
        fh, fw = frame_shape[:2]
        self.pw = max(1, round(self.size * fw / fh))
        self.panel = np.full((self.size, self.pw, 3), 40, dtype=np.uint8)
        self.draw_stamps: list[float] = []
        self.last_key = 255
        cv2.namedWindow(WINDOW, cv2.WINDOW_AUTOSIZE)

    def preview(self, frame, roi_mask=None, text=None):
        cv2 = self.cv2
        img = cv2.resize(frame, (self.pw, self.size), interpolation=cv2.INTER_AREA)
        if roi_mask is not None:
            m = cv2.resize(roi_mask.astype(np.uint8), (self.pw, self.size), interpolation=cv2.INTER_NEAREST)
            contours, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            cv2.drawContours(img, contours, -1, (0, 0, 255), 2)
        if self.args.mirror:
            img = np.ascontiguousarray(img[:, ::-1])
        if text:
            cv2.putText(img, text, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 1, cv2.LINE_AA)
        self.panel = img

    def show(self, white: bool) -> float:
        """Draw, then return perf_counter right after imshow + waitKey (the change time)."""
        canvas = np.empty((self.size, self.size + self.pw, 3), dtype=np.uint8)
        canvas[:, :self.size] = 255 if white else 0
        canvas[:, self.size:] = self.panel
        self.cv2.imshow(WINDOW, canvas)
        self.last_key = self.cv2.waitKey(1) & 0xFF
        t = time.perf_counter()
        self.draw_stamps.append(t)
        if self.last_key in (ord("q"), 27):
            raise KeyboardInterrupt
        return t

    def hold(self, seconds: float) -> None:
        """Keep the window responsive without redrawing it."""
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            key = self.cv2.waitKey(1) & 0xFF
            self.draw_stamps.append(time.perf_counter())
            if key in (ord("q"), 27):
                raise KeyboardInterrupt


def frames_between(recorded, t0: float, t1: float):
    return [g for t, g in recorded if t0 <= t < t1]


def run_flash(cv2, args, reader, timer_status, display_hz) -> int:
    while reader.frame is None:
        time.sleep(0.01)
    win = FlashWindow(cv2, args, reader.frame.shape)

    # 1. Setup: white square, live preview, wait for Space.
    print("Setup: make the white square visible in the preview (external monitor or mirror), then press Space.")
    while True:
        win.preview(reader.frame, text="Space: start   q: quit")
        win.show(True)
        if win.last_key == ord(" "):
            display_hz = report_window_hz(display_hz)  # after the window was moved to its display
            break
        if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
            raise KeyboardInterrupt
    win.panel = np.full_like(win.panel, 40)
    cv2.putText(win.panel, "measuring (preview off)", (8, 24), cv2.FONT_HERSHEY_SIMPLEX,
                0.55, (200, 200, 200), 1, cv2.LINE_AA)
    reader.record.set()

    def calibrate(states):
        """Show each state for --calibration s; return mean images of the second half of each step."""
        means = []
        for white in states:
            t0 = win.show(white)
            win.hold(args.calibration)
            t1 = time.perf_counter()
            frames = frames_between(reader.recorded, t0 + 0.5 * (t1 - t0), t1)
            if not frames:
                raise RoiError("no camera frames during calibration.")
            means.append(np.mean(frames, axis=0))
        return means

    # 2. Calibration and ROI.
    b1, w1, b2 = calibrate([False, True, False])
    black_img = (b1 + b2) / 2
    roi = find_roi(black_img, w1, args.min_contrast)
    black0 = float(black_img[roi["mask"]].mean())
    white0 = float(w1[roi["mask"]].mean())
    x, y, w, h = roi["bbox"]
    scale = reader.frame.shape[1] / SMALL_WIDTH
    print(f"ROI: {roi['area'] * 100:.1f} % of the frame, bbox x={x * scale:.0f} y={y * scale:.0f} "
          f"w={w * scale:.0f} h={h * scale:.0f} px, rows {roi['top_pct']:.0f}-{roi['bottom_pct']:.0f} % "
          f"of the frame height; levels black {black0:.1f}, white {white0:.1f} (contrast {white0 - black0:.1f})")
    if roi["area"] > ROI_WARN_AREA:
        print("WARNING: the flash area covers more than half of the camera frame; auto exposure may react "
              "to it. Move the screen or the mirror farther away.")
    win.preview(reader.frame, roi["mask"], text="ROI (still image)")

    # 3. Flashes.
    changes: list[tuple[float, int]] = []
    state = False
    for gap in change_intervals(args.flashes, args.interval_min, args.interval_max, args.seed):
        state = not state
        changes.append((win.show(state), +1 if state else -1))
        win.hold(gap)
    t_end_flashes = time.perf_counter()

    # 4. Recalibration: level drift.
    b_end, w_end = calibrate([False, True])
    reader.record.clear()
    black1 = float(b_end[roi["mask"]].mean())
    white1 = float(w_end[roi["mask"]].mean())
    span = white0 - black0
    drift = (100 * (black1 - black0) / span, 100 * (white1 - white0) / span)

    # 5. Analysis.
    rec = [(t, g) for t, g in reader.recorded if changes[0][0] - 1.0 <= t < t_end_flashes]
    frame_t = np.array([t for t, _ in rec])
    level = (roi_levels([g for _, g in rec], roi["mask"]) - black0) / span
    results = detect_edges(changes, frame_t, level, t_end_flashes)
    rising = edge_stats([r["latency"] for r in results if r["direction"] > 0])
    falling = edge_stats([r["latency"] for r in results if r["direction"] < 0])
    n_rise = sum(1 for r in results if r["direction"] > 0)
    n_fall = len(results) - n_rise
    skipped = [r for r in results if r["latency"] is None]

    print("\nFlash latency (frame arrival - change time)")
    for name, st, n_all in (("rising  (black->white)", rising, n_rise), ("falling (white->black)", falling, n_fall)):
        print(f"  {name}: n {st['n']}/{n_all}, mean {st['mean_ms']:.1f} ms, p50 {st['p50_ms']:.1f}, "
              f"min {st['min_ms']:.1f}, max {st['max_ms']:.1f}, std {st['std_ms']:.1f}")
    if skipped:
        reasons = {}
        for r in skipped:
            reasons[r["reason"]] = reasons.get(r["reason"], 0) + 1
        print("  skipped: " + ", ".join(f"{k} {v}" for k, v in reasons.items()))
    print(f"Level drift over the run (% of contrast): black {drift[0]:+.1f}, white {drift[1]:+.1f}")
    if max(abs(drift[0]), abs(drift[1])) > 10:
        print("WARNING: levels drifted more than 10 % of the contrast; the 0.5 threshold moved with them.")

    _print_common_stats(win.draw_stamps, reader, changes[0][0], display_hz, "waitKey interval: resolution of the change times")
    roi_rows = f"{roi['top_pct']:.0f}-{roi['bottom_pct']:.0f}"
    hw = args.msmf_hw_transforms if args.backend == "msmf" else "-"
    size = f"{args.width}x{args.height} {args.fps:g}"
    print("\nRows for docs/olcumler.md (fill in the note column):")
    for name, st, n_all in (("rising", rising, n_rise), ("falling", falling, n_fall)):
        print(f"| {args.backend.upper()} | {hw} | {size} | {display_hz or ''} | {name} | {st['n']}/{n_all} | "
              f"{st['mean_ms']:.1f} | {st['p50_ms']:.1f} | {st['min_ms']:.1f} | {st['max_ms']:.1f} | "
              f"{st['std_ms']:.1f} | {roi_rows} | {drift[0]:+.1f} / {drift[1]:+.1f} | {timer_status} | |")
    return 0


def _print_common_stats(draw_stamps, reader, t_cut, display_hz, draw_label):
    draw = interval_stats([t for t in draw_stamps if t >= t_cut])
    cam = interval_stats([t for t in reader.stamps if t >= t_cut])
    print(f"\nDraw loop ({draw_label})")
    print(f"  intervals {draw['n']}, rate {draw['rate_hz']:.1f} Hz, "
          f"mean {draw['mean_ms']:.2f} ms, p95 {draw['p95_ms']:.2f} ms, max {draw['max_ms']:.2f} ms")
    print("Camera frames (arrival interval in the reader thread)")
    print(f"  intervals {cam['n']}, rate {cam['rate_hz']:.2f} fps, "
          f"mean {cam['mean_ms']:.2f} ms, p95 {cam['p95_ms']:.2f} ms, max {cam['max_ms']:.2f} ms, "
          f"failed reads {reader.failed}")
    if display_hz:
        print(f"Display frame time: {1000.0 / display_hz:.2f} ms ({display_hz} Hz). "
              "A draw-loop p95 above this means the window skipped display frames.")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.backend == "msmf":
        os.environ[MSMF_HW_ENV] = "1" if args.msmf_hw_transforms == "on" else "0"

    import cv2  # after the environment flag, on purpose

    cap = open_camera(cv2, args)
    if cap is None:
        print("ERROR: camera did not open.", file=sys.stderr)
        return 1
    print(f"OpenCV {cv2.__version__}, backend {args.backend.upper()}, "
          f"{cap.get(cv2.CAP_PROP_FRAME_WIDTH):.0f}x{cap.get(cv2.CAP_PROP_FRAME_HEIGHT):.0f} "
          f"@ {cap.get(cv2.CAP_PROP_FPS):.2f} fps (read back)")
    display_hz = primary_display_hz()
    print(f"Primary display refresh rate: {display_hz or 'unknown'} Hz")

    reader = CameraReader(cap, cv2)
    reader.start()
    rc = 0
    with timer_resolution_1ms() as timer_status:
        try:
            if args.mode == "counter":
                draw_stamps, t_start, window_hz = run_counter(cv2, args, reader, timer_status, display_hz)
            else:
                rc = run_flash(cv2, args, reader, timer_status, display_hz)
        except RoiError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            rc = 1
        except KeyboardInterrupt:
            print("Stopped by the user.")
            rc = 1
        finally:
            reader.stop.set()
            reader.join(timeout=2.0)
            cap.release()
            cv2.destroyAllWindows()

    if args.mode == "counter":
        _print_common_stats(draw_stamps, reader, t_start + args.warmup, window_hz,
                            "counter update interval")
    return rc


if __name__ == "__main__":
    sys.exit(main())
