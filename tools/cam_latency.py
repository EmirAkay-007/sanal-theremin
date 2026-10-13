"""Cam-to-screen latency (Phase 0, decision 4): ms counter next to the live camera frame.

Point the camera at the window and photograph the screen with a phone:
    latency = live counter - counter visible inside the camera frame
The result is camera + capture + drawing + display latency together, so it is
an upper bound for the camera latency (the audio path has no display).

Camera frames are read in their own thread; the counter is redrawn as fast as
the draw loop runs. In a single loop the counter would only change once per
camera frame (~33 ms steps at 30 fps) and the reading would be that coarse.

Windows timer resolution is ~15.6 ms by default, so cv2.waitKey(1) can block
for ~16 ms. The tool calls winmm.timeBeginPeriod(1) while it runs and
timeEndPeriod(1) on exit, and prints the measured draw-loop interval.

Usage (Windows, venv active):
    python tools\\cam_latency.py --backend dshow
Keys: q or Esc quits. Statistics are printed on exit.

Standalone: no imports from src/theremin.
"""

from __future__ import annotations

import argparse
import contextlib
import os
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
    args = p.parse_args(argv)
    if len(args.fourcc) not in (0, 4):
        p.error("--fourcc must be 4 characters")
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
        yield
        return
    import ctypes
    winmm = ctypes.WinDLL("winmm")
    rc = winmm.timeBeginPeriod(1)
    print(f"Timer resolution: timeBeginPeriod(1) -> {'OK' if rc == 0 else f'error {rc}'}")
    try:
        yield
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


# --- Camera thread ------------------------------------------------------------

class CameraReader(threading.Thread):
    """Reads frames continuously; the newest frame replaces the previous one."""

    def __init__(self, cap):
        super().__init__(daemon=True)
        self.cap = cap
        self.frame = None          # replaced as a whole; reference assignment is atomic
        self.stamps: list[float] = []
        self.failed = 0
        self.stop = threading.Event()

    def run(self) -> None:
        while not self.stop.is_set():
            ok, frame = self.cap.read()
            if not ok:
                self.failed += 1
                time.sleep(0.005)
                continue
            self.stamps.append(time.perf_counter())
            self.frame = frame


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

    reader = CameraReader(cap)
    reader.start()
    draw_stamps: list[float] = []
    font = cv2.FONT_HERSHEY_SIMPLEX

    with timer_resolution_1ms():
        cv2.namedWindow(WINDOW, cv2.WINDOW_AUTOSIZE)
        t_start = time.perf_counter()
        try:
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
        finally:
            reader.stop.set()
            reader.join(timeout=2.0)
            cap.release()
            cv2.destroyAllWindows()

    t_cut = t_start + args.warmup
    draw = interval_stats([t for t in draw_stamps if t >= t_cut])
    cam = interval_stats([t for t in reader.stamps if t >= t_cut])
    print("\nDraw loop (counter update interval)")
    print(f"  intervals {draw['n']}, rate {draw['rate_hz']:.1f} Hz, "
          f"mean {draw['mean_ms']:.2f} ms, p95 {draw['p95_ms']:.2f} ms, max {draw['max_ms']:.2f} ms")
    print("Camera frames (arrival interval in the reader thread)")
    print(f"  intervals {cam['n']}, rate {cam['rate_hz']:.2f} fps, "
          f"mean {cam['mean_ms']:.2f} ms, p95 {cam['p95_ms']:.2f} ms, max {cam['max_ms']:.2f} ms, "
          f"failed reads {reader.failed}")
    if display_hz:
        print(f"Display frame time: {1000.0 / display_hz:.2f} ms ({display_hz} Hz). "
              "A draw-loop p95 above this means the counter skipped display frames.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
