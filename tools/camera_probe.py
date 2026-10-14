"""Camera probe (Phase 0): what a camera really delivers through one OpenCV backend.

Opens the camera with one backend, requests a format / resolution / fps and a
buffer size, reads every value back with get(), then measures the real frame
rate and the frame interval distribution with time.perf_counter. Each frame
is also compared with the previous one: byte-identical frames are counted as
repeats, and "unique fps" uses only the frames that changed.

Usage (Windows, from the repository root, venv active):
    python tools\\camera_probe.py --backend dshow
    python tools\\camera_probe.py --backend msmf --msmf-hw-transforms off

Behaviour of the backends, checked against the OpenCV 5.x sources
(modules/videoio/src/cap_dshow.cpp, cap_msmf.cpp):
  * DSHOW: a width/height change without a FOURCC restarts the device in its
    default type, and an FPS change restarts it without the FOURCC. So the
    order is FPS, width, height, FOURCC (the FOURCC change keeps size and fps).
  * MSMF picks the native camera format by resolution and fps only; its
    CAP_PROP_FOURCC is the *output* format (BGR conversion), so set(FOURCC,
    MJPG) fails and get(FOURCC) reports the converted output, not the
    camera's native format.
  * Neither backend implements CAP_PROP_BUFFERSIZE; the probe still sets it
    and prints what set() returned and what get() reads back.
  * OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS (default on) is read from the
    environment when an MSMF source is opened. The probe sets it before cv2
    is imported. Run once per value to compare.

Standalone: no imports from src/theremin.
"""

from __future__ import annotations

import argparse
import os
import sys
import time

import numpy as np

BACKENDS = ("dshow", "msmf", "v4l2")
MSMF_HW_ENV = "OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS"
SET_ORDER = {
    "dshow": ("FPS", "WIDTH", "HEIGHT", "FOURCC"),
    "msmf": ("WIDTH", "HEIGHT", "FPS", "FOURCC"),
    "v4l2": ("FOURCC", "WIDTH", "HEIGHT", "FPS"),
}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--backend", choices=BACKENDS, required=True)
    p.add_argument("--device", type=int, default=0, help="camera index (default 0)")
    p.add_argument("--width", type=int, default=640)
    p.add_argument("--height", type=int, default=480)
    p.add_argument("--fps", type=float, default=30.0, help="requested fps; 0 = do not set")
    p.add_argument("--fourcc", default="MJPG", help="requested FOURCC; empty string = do not set")
    p.add_argument("--buffersize", type=int, default=1, help="requested CAP_PROP_BUFFERSIZE; 0 = do not set")
    p.add_argument("--frames", type=int, default=300, help="frames used for the statistics")
    p.add_argument("--warmup", type=float, default=2.0,
                   help="seconds of frames discarded first (auto exposure settling)")
    p.add_argument("--msmf-hw-transforms", choices=("on", "off"), default="on",
                   help=f"sets {MSMF_HW_ENV} before cv2 is imported (MSMF only; OpenCV default: on)")
    p.add_argument("--show-settings", action="store_true",
                   help="DSHOW only: open the driver's settings dialog (exposure, low-light compensation)")
    args = p.parse_args(argv)
    if len(args.fourcc) not in (0, 4):
        p.error("--fourcc must be 4 characters, e.g. MJPG, YUY2, NV12")
    if args.frames < 2:
        p.error("--frames must be at least 2")
    return args


def apply_msmf_flag(value: str) -> None:
    """Must run before `import cv2`."""
    os.environ[MSMF_HW_ENV] = "1" if value == "on" else "0"


def decode_fourcc(value: float) -> str:
    """CAP_PROP_FOURCC as text: 'MJPG', or the raw number when not printable."""
    code = int(value)
    if code <= 0:
        return f"none ({code})"
    chars = bytes((code >> (8 * i)) & 0xFF for i in range(4))
    if all(32 <= c < 127 for c in chars):
        return chars.decode("ascii")
    return f"0x{code:08X} (not a FOURCC)"


def interval_stats(timestamps: np.ndarray) -> dict[str, float]:
    """Frame-interval statistics in milliseconds from perf_counter timestamps (s)."""
    dt_ms = np.diff(np.asarray(timestamps, dtype=np.float64)) * 1000.0
    total_s = float(timestamps[-1] - timestamps[0])
    return {
        "fps": (len(timestamps) - 1) / total_s if total_s > 0 else float("nan"),
        "mean_ms": float(dt_ms.mean()),
        "p50_ms": float(np.percentile(dt_ms, 50)),
        "p95_ms": float(np.percentile(dt_ms, 95)),
        "max_ms": float(dt_ms.max()),
    }


def unique_frame_stats(timestamps: np.ndarray, is_dup: np.ndarray) -> dict[str, float]:
    """Statistics over frames that differ from the previous one.

    A frame byte-identical to the previous frame is a repeat (the backend
    delivered the same image twice). Real consecutive frames differ by sensor
    noise, so exact equality is a reliable test. Separates "frames arrive in
    pairs but each is new" (batched delivery) from "every other frame is a copy".
    """
    unique = np.asarray(timestamps)[~np.asarray(is_dup, dtype=bool)]
    out = {"duplicates": int(np.count_nonzero(is_dup))}
    if unique.size < 2:
        out.update(fps=float("nan"), p50_ms=float("nan"), p95_ms=float("nan"))
    else:
        st = interval_stats(unique)
        out.update(fps=st["fps"], p50_ms=st["p50_ms"], p95_ms=st["p95_ms"])
    return out


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.backend == "msmf":
        apply_msmf_flag(args.msmf_hw_transforms)

    import cv2  # after the environment flag, on purpose

    api = {"dshow": cv2.CAP_DSHOW, "msmf": cv2.CAP_MSMF, "v4l2": cv2.CAP_V4L2}[args.backend]
    print(f"OpenCV {cv2.__version__}, backend {args.backend.upper()}, device {args.device}")
    if args.backend == "msmf":
        print(f"{MSMF_HW_ENV}={os.environ[MSMF_HW_ENV]}")

    t0 = time.perf_counter()
    cap = cv2.VideoCapture(args.device, api)
    t_open = time.perf_counter()
    if not cap.isOpened():
        print("ERROR: camera did not open. Check the index, the camera privacy setting "
              "and that no other application is using it.", file=sys.stderr)
        return 1

    # The order matters per backend (see the module docstring).
    fourcc_code = cv2.VideoWriter_fourcc(*args.fourcc) if args.fourcc else None
    props = {
        "FPS": (cv2.CAP_PROP_FPS, args.fps if args.fps > 0 else None),
        "WIDTH": (cv2.CAP_PROP_FRAME_WIDTH, args.width),
        "HEIGHT": (cv2.CAP_PROP_FRAME_HEIGHT, args.height),
        "FOURCC": (cv2.CAP_PROP_FOURCC, fourcc_code),
    }
    set_results: dict[str, bool] = {}
    for name in SET_ORDER[args.backend]:
        prop, value = props[name]
        if value is not None:
            set_results[name] = cap.set(prop, value)
    if args.buffersize > 0:
        set_results["BUFFERSIZE"] = cap.set(cv2.CAP_PROP_BUFFERSIZE, args.buffersize)
    if args.show_settings:
        if args.backend == "dshow":
            cap.set(cv2.CAP_PROP_SETTINGS, 1)
        else:
            print("--show-settings only works with DSHOW; ignored.")
    t_set = time.perf_counter()

    ok, frame = cap.read()
    t_first = time.perf_counter()
    if not ok or frame is None:
        print("ERROR: camera opened but returned no frame.", file=sys.stderr)
        cap.release()
        return 1

    got = {
        "fourcc": decode_fourcc(cap.get(cv2.CAP_PROP_FOURCC)),
        "width": cap.get(cv2.CAP_PROP_FRAME_WIDTH),
        "height": cap.get(cv2.CAP_PROP_FRAME_HEIGHT),
        "fps": cap.get(cv2.CAP_PROP_FPS),
        "buffersize": cap.get(cv2.CAP_PROP_BUFFERSIZE),
    }

    print("\nTiming (perf_counter)")
    print(f"  open (constructor)    : {(t_open - t0) * 1000:8.1f} ms")
    print(f"  apply settings (set)  : {(t_set - t_open) * 1000:8.1f} ms")
    print(f"  first frame (read)    : {(t_first - t_set) * 1000:8.1f} ms")
    print(f"  open -> first frame   : {(t_first - t0) * 1000:8.1f} ms")

    print("\nset() returned (True = backend accepted the call, not proof it applied)")
    for name, result in set_results.items():
        print(f"  {name:<10} {result}")

    print("\nRequested vs read back (get)")
    print(f"  FOURCC     {args.fourcc or '-':>8}  ->  {got['fourcc']}")
    print(f"  size       {args.width}x{args.height:<4}  ->  {got['width']:.0f}x{got['height']:.0f}"
          f"   (frame array: {frame.shape[1]}x{frame.shape[0]})")
    print(f"  FPS        {args.fps:>8.2f}  ->  {got['fps']:.2f}")
    print(f"  BUFFERSIZE {args.buffersize:>8}  ->  {got['buffersize']:.0f}")
    if args.backend == "msmf":
        print("  Note: MSMF reports its output format here, not the camera's native format.")

    print(f"\nWarm-up {args.warmup:.1f} s (frames not counted)...")
    t_end_warmup = time.perf_counter() + args.warmup
    while time.perf_counter() < t_end_warmup:
        if not cap.read()[0]:
            print("ERROR: frame read failed during warm-up.", file=sys.stderr)
            cap.release()
            return 1

    print(f"Measuring {args.frames} frames...")
    stamps = np.empty(args.frames, dtype=np.float64)
    is_dup = np.zeros(args.frames, dtype=bool)
    prev = None  # copy of the previous frame; compared after the timestamp is taken
    failed = 0
    i = 0
    while i < args.frames:
        ok = cap.grab()
        if ok:
            ok, frame = cap.retrieve()
        if not ok or frame is None:
            failed += 1
            if failed > 10:
                print("ERROR: too many failed reads.", file=sys.stderr)
                cap.release()
                return 1
            continue
        stamps[i] = time.perf_counter()
        if prev is not None and prev.shape == frame.shape:
            is_dup[i] = np.array_equal(frame, prev)
            np.copyto(prev, frame)
        else:
            prev = frame.copy()
        i += 1
    cap.release()

    s = interval_stats(stamps)
    u = unique_frame_stats(stamps, is_dup)
    print("\nMeasured")
    print(f"  fps                   : {s['fps']:.2f}")
    print(f"  frame interval mean   : {s['mean_ms']:.2f} ms")
    print(f"  frame interval p50    : {s['p50_ms']:.2f} ms")
    print(f"  frame interval p95    : {s['p95_ms']:.2f} ms")
    print(f"  frame interval max    : {s['max_ms']:.2f} ms")
    print(f"  failed reads          : {failed}")
    print(f"  identical to previous : {u['duplicates']} of {args.frames} frames")
    print(f"  unique fps            : {u['fps']:.2f}")
    print(f"  unique interval p50   : {u['p50_ms']:.2f} ms")
    print(f"  unique interval p95   : {u['p95_ms']:.2f} ms")

    hw = args.msmf_hw_transforms if args.backend == "msmf" else "-"
    requested = f"{args.fourcc or '-'} {args.width}x{args.height} {args.fps:g}"
    actual = f"{got['fourcc']} {got['width']:.0f}x{got['height']:.0f} {got['fps']:g}"
    print("\nRow for docs/olcumler.md (fill in the #, light and note columns):")
    print(f"| | {args.backend.upper()} | {hw} | {requested} | {actual} | "
          f"{args.buffersize} -> {got['buffersize']:.0f} | {(t_first - t0) * 1000:.0f} | "
          f"{s['fps']:.2f} | {s['mean_ms']:.2f} | {s['p50_ms']:.2f} | {s['p95_ms']:.2f} | "
          f"{s['max_ms']:.2f} | {u['fps']:.2f} | {u['duplicates']} | | |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
