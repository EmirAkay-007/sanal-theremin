"""Camera capture thread (Phase 2): newest frame always available, every frame timestamped.

Settings follow the Phase 0 decisions (docs/kararlar.md, 2026-10-19):
DSHOW on Windows, MJPG 640x480 at 30 fps, low-light compensation off in the
driver. The properties are set in the order tools/camera_probe.py uses
(checked against the OpenCV 5 sources): on DSHOW a later FPS or size change
drops the FOURCC, so the order is FPS, width, height, FOURCC.

Why a thread: CAP_PROP_BUFFERSIZE is not implemented by DSHOW (Phase 0), so
the driver queue cannot be shortened. Reading continuously on a thread of
its own keeps the queue empty; the consumer (the tracker thread) always
takes the newest frame from `latest`, an immutable Frame tuple replaced by
one reference assignment.

Per frame: t_grab = perf_counter right after grab() returned, t_ready =
after retrieve() returned, whether it is a byte-identical repeat of the
previous frame (as in camera_probe: real frames always differ by sensor
noise), and the mean brightness of a subsampled copy (scene brightness
changes the camera's frame rate, docs/olcumler.md, session 3).

Which of the two is "the frame is here" depends on the backend (OpenCV 5
sources, modules/videoio/src; FRAME_TIME_KEY). DSHOW: grab() only checks
that the device is still connected and returns at once (cap_dshow.cpp,
VideoCapture_DShow::grabFrame); retrieve() calls videoInput::getPixels,
which waits up to 1 s for the sample grabber's event, then copies and flips
the frame. The frame is RGB24 already: the DirectShow graph decodes MJPG
before SampleCB sees it, so the decode is not visible from here. On DSHOW
t_ready is the arrival (plus a copy) and t_ready - t_grab is the wait for
the next frame (session O1: p50 31.8 ms = the frame interval). V4L2:
grab() blocks in select() + VIDIOC_DQBUF and retrieve() converts
(cap_v4l.cpp, read_frame_v4l2 / convertToRgb); MSMF: grab() blocks in
ReadSample or the reader callback's Wait and retrieve() converts
(cap_msmf.cpp). There t_grab is the arrival and t_ready - t_grab the
conversion. The frame time drives the warm-up, the unique-frame monitor
and the MediaPipe timestamp.

Unique-frame monitor (docs/plan-faz0-faz1.md, section 6, owner's
thresholds): unique fps < 25 or unique interval p50 > 40 ms over the last
2 s -> warning. Normal (compensation off) is 28.8-29.9 fps / p50 32 ms;
failure (compensation on or a dark scene) 15-20 fps / p50 48-64 ms.

The backend choice is the only platform-specific part (DSHOW on Windows,
V4L2 on Linux for Phase 3). cv2 is passed in, not imported here.
"""

from __future__ import annotations

import collections
import sys
import threading
import time
from typing import Callable, NamedTuple

import numpy as np

SET_ORDER = {
    "dshow": ("FPS", "WIDTH", "HEIGHT", "FOURCC"),
    "msmf": ("WIDTH", "HEIGHT", "FPS", "FOURCC"),
    "v4l2": ("FOURCC", "WIDTH", "HEIGHT", "FPS"),
    "any": ("FOURCC", "WIDTH", "HEIGHT", "FPS"),
}
WARN_MIN_FPS = 25.0
WARN_MAX_P50_MS = 40.0
MONITOR_WINDOW_S = 2.0
WARMUP_S = 2.0            # Phase 0: frames until auto exposure settles are not counted
MAX_FAILED_READS = 30     # consecutive; then the thread stops with an error
BRIGHTNESS_STEP = 8       # brightness from every 8th row and column

# Record column holding the arrival time of a frame, by backend (see above).
FRAME_TIME_KEY = {"dshow": "t_ready", "msmf": "t_grab", "v4l2": "t_grab", "any": "t_grab"}
# What retrieve() - grab() is, by backend (report label).
RETRIEVE_MEANING = {"dshow": "wait for frame + copy", "msmf": "convert", "v4l2": "convert",
                    "any": "retrieve"}

# Read back at start and end of a run (docs/plan-faz2.md, section 2). Power
# line frequency is not an OpenCV property; it is read in the driver dialog.
SETTING_PROPS = ("FPS", "FOURCC", "FRAME_WIDTH", "FRAME_HEIGHT", "BUFFERSIZE", "AUTO_EXPOSURE",
                 "EXPOSURE", "GAIN", "BRIGHTNESS", "CONTRAST", "SATURATION", "AUTO_WB",
                 "BACKLIGHT")


def default_backend(platform: str = sys.platform) -> str:
    if platform == "win32":
        return "dshow"
    if platform.startswith("linux"):
        return "v4l2"
    return "any"


class CameraConfig(NamedTuple):
    device: int = 0
    width: int = 640
    height: int = 480
    fps: float = 30.0
    fourcc: str = "MJPG"
    backend: str | None = None    # None = default_backend()
    warmup_s: float = WARMUP_S


def frame_time_key(backend: str | None) -> str:
    return FRAME_TIME_KEY.get(backend or "any", "t_grab")


class Frame(NamedTuple):
    seq: int
    t_grab: float
    t_ready: float
    t_frame: float          # arrival: t_ready on DSHOW, t_grab elsewhere
    image: np.ndarray
    dup: bool
    warmup: bool


def decode_fourcc(value: float) -> str:
    code = int(value)
    if code <= 0:
        return f"none ({code})"
    chars = bytes((code >> (8 * i)) & 0xFF for i in range(4))
    if all(32 <= c < 127 for c in chars):
        return chars.decode("ascii")
    return f"0x{code:08X}"


def brightness(frame: np.ndarray, step: int = BRIGHTNESS_STEP) -> float:
    """Mean of all channels over every `step`-th row and column (0-255)."""
    return float(frame[::step, ::step].mean())


def read_settings(cv2, cap) -> dict:
    out = {}
    for name in SETTING_PROPS:
        value = cap.get(getattr(cv2, f"CAP_PROP_{name}"))
        out[name] = decode_fourcc(value) if name == "FOURCC" else float(value)
    return out


def open_capture(cv2, config: CameraConfig) -> tuple[object, dict]:
    """Open and configure the camera; returns (cap, info). RuntimeError if it does not open."""
    backend = config.backend or default_backend()
    api = {"dshow": cv2.CAP_DSHOW, "msmf": cv2.CAP_MSMF, "v4l2": cv2.CAP_V4L2,
           "any": cv2.CAP_ANY}[backend]
    t0 = time.perf_counter()
    cap = cv2.VideoCapture(config.device, api)
    if not cap.isOpened():
        raise RuntimeError("camera did not open: check the index, the camera privacy setting "
                           "and that no other application uses it")
    props = {
        "FPS": (cv2.CAP_PROP_FPS, config.fps if config.fps > 0 else None),
        "WIDTH": (cv2.CAP_PROP_FRAME_WIDTH, config.width),
        "HEIGHT": (cv2.CAP_PROP_FRAME_HEIGHT, config.height),
        "FOURCC": (cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*config.fourcc) if config.fourcc else None),
    }
    set_results = {}
    for name in SET_ORDER[backend]:
        prop, value = props[name]
        if value is not None:
            set_results[name] = bool(cap.set(prop, value))
    info = {
        "backend": backend,
        "device": config.device,
        "requested": f"{config.fourcc or '-'} {config.width}x{config.height} {config.fps:g}",
        "set_results": set_results,
        "open_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "settings_before": read_settings(cv2, cap),
    }
    s = info["settings_before"]
    info["actual"] = f"{s['FOURCC']} {s['FRAME_WIDTH']:.0f}x{s['FRAME_HEIGHT']:.0f} {s['FPS']:g}"
    return cap, info


class UniqueMonitor:
    """Unique fps and unique-interval p50 over a sliding window of unique frame times."""

    def __init__(self, window_s: float = MONITOR_WINDOW_S, min_fps: float = WARN_MIN_FPS,
                 max_p50_ms: float = WARN_MAX_P50_MS) -> None:
        self.window_s = window_s
        self.min_fps = min_fps
        self.max_p50_ms = max_p50_ms
        self._t: collections.deque[float] = collections.deque()
        # (unique fps, p50 ms) after the last update: other threads read this
        # tuple instead of iterating the deque while the camera thread changes it.
        self.snapshot: tuple[float, float] = (float("nan"), float("nan"))

    def update(self, t: float, dup: bool) -> None:
        if dup:
            return
        self._t.append(t)
        while self._t and self._t[0] < t - self.window_s:
            self._t.popleft()
        self.snapshot = self.stats()

    def full(self) -> bool:
        return len(self._t) >= 2 and self._t[-1] - self._t[0] >= 0.9 * self.window_s

    def stats(self) -> tuple[float, float]:
        """(unique fps, unique interval p50 in ms); NaN until two unique frames."""
        if len(self._t) < 2:
            return float("nan"), float("nan")
        t = np.fromiter(self._t, dtype=np.float64)
        span = t[-1] - t[0]
        return (t.size - 1) / span if span > 0 else float("nan"), float(np.median(np.diff(t)) * 1000.0)

    def warning(self) -> bool:
        if not self.full():
            return False
        fps, p50 = self.snapshot
        return fps < self.min_fps or p50 > self.max_p50_ms


class CameraSource(threading.Thread):
    """Reads frames until stop(); `latest` is the newest non-repeated frame.

    recorder: object with camera_frame(seq, t_grab, t_ready, dup, warmup,
    brightness) and event(t, kind, text), or None. on_frame(frame) is called
    for every new unique frame (frame saver); it must not block. backend
    picks the frame time (FRAME_TIME_KEY).
    """

    def __init__(self, cap, recorder=None, warmup_s: float = WARMUP_S,
                 clock: Callable[[], float] = time.perf_counter,
                 on_frame: Callable[[Frame], None] | None = None,
                 monitor: UniqueMonitor | None = None, backend: str = "any") -> None:
        super().__init__(name="camera", daemon=True)
        self.cap = cap
        self.ready_is_arrival = frame_time_key(backend) == "t_ready"
        self.recorder = recorder
        self.warmup_s = warmup_s
        self.clock = clock
        self.on_frame = on_frame
        self.monitor = monitor or UniqueMonitor()
        self.latest: Frame | None = None
        self.new_frame = threading.Event()
        self._halt = threading.Event()
        self.frames = 0
        self.duplicates = 0
        self.failed_reads = 0
        self.error: str | None = None
        self.t_first: float | None = None
        self.warning = False

    def stop(self) -> None:
        self._halt.set()

    def run(self) -> None:
        prev = None
        consecutive_fail = 0
        seq = 0
        while not self._halt.is_set():
            ok = self.cap.grab()
            t_grab = self.clock()
            img = None
            if ok:
                ok, img = self.cap.retrieve()
            t_ready = self.clock()
            if not ok or img is None:
                self.failed_reads += 1
                consecutive_fail += 1
                if consecutive_fail > MAX_FAILED_READS:
                    self.error = f"{consecutive_fail} frame reads failed in a row"
                    break
                continue
            consecutive_fail = 0
            # cv2's retrieve() without an output argument returns a new array every
            # call, so `prev` and the frame handed out stay intact.
            dup = prev is not None and prev.shape == img.shape and np.array_equal(img, prev)
            prev = img
            t_frame = t_ready if self.ready_is_arrival else t_grab
            if self.t_first is None:
                self.t_first = t_frame
            warmup = t_frame - self.t_first < self.warmup_s
            self.frames += 1
            self.duplicates += int(dup)
            if not warmup:
                self.monitor.update(t_frame, dup)
                self._check_warning(t_frame)
            if self.recorder is not None:
                self.recorder.camera_frame(seq, t_grab, t_ready, dup, warmup, brightness(img))
            if not dup:
                frame = Frame(seq, t_grab, t_ready, t_frame, img, dup, warmup)
                self.latest = frame
                self.new_frame.set()
                if self.on_frame is not None:
                    self.on_frame(frame)
            seq += 1
        self.new_frame.set()

    def _check_warning(self, t: float) -> None:
        warn = self.monitor.warning()
        if warn != self.warning:
            self.warning = warn
            if self.recorder is not None:
                fps, p50 = self.monitor.snapshot
                self.recorder.event(t, "camera_warning_on" if warn else "camera_warning_off",
                                    f"unique {fps:.1f} fps, p50 {p50:.1f} ms")


# Exposure (Phase 2 B, scenario d; OpenCV 5 cap_dshow.cpp). DSHOW maps
# CAP_PROP_EXPOSURE to IAMCameraControl CameraControl_Exposure, whose unit is
# log2 seconds (-6 = 15.6 ms, -7 = 7.8 ms). Setting CAP_PROP_AUTO_EXPOSURE to
# 1 sets the Auto flag with the driver's default value, 0 the Manual flag
# with the current value; CAP_PROP_EXPOSURE then sets the value. Reading
# CAP_PROP_AUTO_EXPOSURE is not implemented by DSHOW (getProperty has no case
# for it: CAP_PROP_UNKNOWN), so whether the driver was on Auto cannot be read
# here: the driver dialog showed Auto in session O1, and the restore mode is
# an option (auto by default). V4L2 uses other AUTO_EXPOSURE values: Phase 3.
EXPOSURE_BACKENDS = ("dshow",)


def exposure_ms(log2_s: float) -> float:
    return 1000.0 * 2.0 ** log2_s


def set_exposure(cv2, cap, backend: str, value) -> dict:
    """value: "auto" or a DSHOW exposure (log2 s, e.g. -6). Returns what was set and read back."""
    if backend not in EXPOSURE_BACKENDS:
        raise ValueError(f"exposure control is implemented for {EXPOSURE_BACKENDS} only (V4L2: Phase 3)")
    out = {"requested": value}
    if value == "auto":
        out["set_auto"] = bool(cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 1))
    else:
        out["set_manual"] = bool(cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0))
        out["set_value"] = bool(cap.set(cv2.CAP_PROP_EXPOSURE, float(value)))
    out["exposure_read"] = float(cap.get(cv2.CAP_PROP_EXPOSURE))
    return out


def restore_exposure(cv2, cap, backend: str, mode: str, value_before: float) -> dict:
    """mode "auto": Auto flag (driver default value); "manual": value_before with the Manual flag."""
    if backend not in EXPOSURE_BACKENDS:
        return {"restored": False}
    if mode == "auto":
        ok = bool(cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 1))
    else:
        ok = bool(cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0)) and bool(cap.set(cv2.CAP_PROP_EXPOSURE, value_before))
    return {"restored": ok, "mode": mode, "value_before": value_before,
            "exposure_read": float(cap.get(cv2.CAP_PROP_EXPOSURE))}


def warning_text(fps: float, p50_ms: float) -> str:
    """On-screen warning, English and ASCII (cv2.putText)."""
    return (f"CAMERA SLOW: {fps:.1f} fps, p50 {p50_ms:.0f} ms - "
            "check Low Light Compensation and the scene light")
