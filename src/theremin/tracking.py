"""Hand tracking (Phase 2): MediaPipe HandLandmarker, Tasks API, CPU.

Running mode VIDEO (docs/plan-faz2.md, S1): detect_for_video() is called on
the tracker thread for the newest camera frame. Frame dropping is ours (the
tracker always takes the newest frame and the skipped ones are counted) and
the inference time is the call's own duration. LIVE_STREAM and IMAGE are
here for the offline comparison on saved frames (hand_probe --replay-frames).

What the mediapipe 1.1 Python package does underneath (read from its
sources, 2026-10-25): every call goes through ctypes into libmediapipe on one
dedicated worker thread (SerialDispatcher, a single-worker
ThreadPoolExecutor); ctypes.CDLL calls release the GIL while the C code runs.
Converting the result back to Python objects holds the GIL. The GIL pulse
(theremin.gilpulse) measures what this means in practice.

Graph behaviour (mediapipe hand_landmarker_graph.cc, master, 2026-10-25):
in VIDEO and LIVE_STREAM mode the palm detector is skipped while the graph
tracks as many hands as num_hands from the previous frame; with num_hands=2
and only one hand in view the detector therefore runs on every frame. There
is no landmark smoothing in the graph, so the jitter we measure is the
model's own. IMAGE mode never tracks (detector on every frame).

Handedness: see MIRRORED_LABELS_SWAPPED. HandResult.labels are the user's
hands, not MediaPipe's raw labels.

Timestamps: VIDEO and LIVE_STREAM need strictly increasing integer
milliseconds. TimestampMapper turns the frame's perf_counter arrival time into
ms since the start and bumps a repeated value by 1 ms (counted; at 30 fps
with duplicate frames skipped this should never happen).

mediapipe is imported lazily (inside HandTracker), so the features, the
recording and the analysis run without it.
"""

from __future__ import annotations

import collections
import time
from pathlib import Path
from typing import NamedTuple

import numpy as np

from theremin import features, model

RUNNING_MODES = ("video", "live_stream", "image")
MAX_HANDS = 2

# The MediaPipe documentation says the handedness classifier assumes a
# mirrored (selfie) input, so a mirrored frame should come back with the
# user's real hand. mediapipe 1.1.0 does not do that. Session O1
# (2026-10-25, Windows, mirrored 640x480 frames): the user's right hand
# (right half, PITCH) was labelled "Left" (score 0.87) and the left hand
# "Right" (0.98); label and role disagreed for 6089 of 6109 hands. The
# cloud check agrees: mediapipe-assets right_hands.jpg reads "Right" as
# is and "Left" mirrored. The model names the hand as it looks in the
# image it gets, so on a mirrored frame the label is swapped back here.
# Check again after a mediapipe upgrade (O1 summary: label != role).
MIRRORED_LABELS_SWAPPED = True
# Stored in the record's meta: labels are the user's hands. Records
# without it hold MediaPipe's raw labels (handrec.load converts them).
LABEL_CONVENTION = "user-hand"


class TrackerConfig(NamedTuple):
    num_hands: int = 2
    running_mode: str = "video"
    min_hand_detection_confidence: float = 0.5   # MediaPipe defaults
    min_hand_presence_confidence: float = 0.5
    min_tracking_confidence: float = 0.5
    mirror: bool = True


class TimestampMapper:
    """perf_counter seconds -> strictly increasing int milliseconds since t0."""

    def __init__(self, t0: float) -> None:
        self.t0 = t0
        self.last: int | None = None
        self.bumps = 0

    def map(self, t: float) -> tuple[int, bool]:
        ms = int(round((t - self.t0) * 1000.0))
        bumped = False
        if self.last is not None and ms <= self.last:
            ms = self.last + 1
            self.bumps += 1
            bumped = True
        self.last = ms
        return ms, bumped


class HandResult(NamedTuple):
    """One frame's tracking result as fixed-size arrays (slot i < n is a hand)."""

    n: int
    landmarks: np.ndarray   # (2, 21, 3) float32, normalized; NaN in empty slots
    labels: np.ndarray      # (2,) int8, features.LABEL_*
    scores: np.ndarray      # (2,) float32, handedness score; NaN in empty slots


def empty_result() -> HandResult:
    return HandResult(0, np.full((MAX_HANDS, features.N_LANDMARKS, 3), np.nan, np.float32),
                      np.full(MAX_HANDS, features.LABEL_NONE, np.int8),
                      np.full(MAX_HANDS, np.nan, np.float32))


def swap_label(code: int) -> int:
    """Left <-> Right; no hand stays no hand."""
    return {features.LABEL_LEFT: features.LABEL_RIGHT,
            features.LABEL_RIGHT: features.LABEL_LEFT}.get(int(code), features.LABEL_NONE)


def swaps_labels(mirror: bool) -> bool:
    """Whether MediaPipe's label must be swapped to name the user's hand."""
    return bool(mirror) and MIRRORED_LABELS_SWAPPED


def result_to_arrays(result, swap: bool = False) -> HandResult:
    """mediapipe HandLandmarkerResult (or any object with the same fields) -> HandResult.

    swap: Left <-> Right (mirrored input, see MIRRORED_LABELS_SWAPPED).
    """
    out = empty_result()
    hands = list(result.hand_landmarks)[:MAX_HANDS]
    for i, hand in enumerate(hands):
        out.landmarks[i] = [(p.x, p.y, p.z) for p in hand]
        cats = result.handedness[i] if i < len(result.handedness) else []
        if cats:
            code = features.label_code(cats[0].category_name)
            out.labels[i] = swap_label(code) if swap else code
            out.scores[i] = cats[0].score
    return out._replace(n=len(hands))


def prepare(cv2, frame_bgr: np.ndarray, mirror: bool = True) -> tuple[np.ndarray, np.ndarray]:
    """Camera frame (BGR) -> (view BGR for the overlay, RGB for mp.Image).

    Mirrored (selfie view) by default: the landmarks then come in the
    coordinates of the image the user sees.
    """
    view = cv2.flip(frame_bgr, 1) if mirror else frame_bgr
    return view, cv2.cvtColor(view, cv2.COLOR_BGR2RGB)


class HandTracker:
    """HandLandmarker wrapper. Not thread-safe: one thread calls detect()."""

    def __init__(self, model_path: Path = model.DEFAULT_MODEL_PATH,
                 config: TrackerConfig = TrackerConfig()) -> None:
        if config.running_mode not in RUNNING_MODES:
            raise ValueError(f"running_mode must be one of {RUNNING_MODES}")
        self.model_sha256 = model.verify(model_path)
        import mediapipe as mp
        from mediapipe.tasks.python import vision
        from mediapipe.tasks.python.core.base_options import BaseOptions

        self.mp = mp
        self.config = config
        self.swap = swaps_labels(config.mirror)
        self.mediapipe_version = getattr(mp, "__version__", "?")
        mode = {"video": vision.RunningMode.VIDEO, "live_stream": vision.RunningMode.LIVE_STREAM,
                "image": vision.RunningMode.IMAGE}[config.running_mode]
        self._async: collections.deque = collections.deque()   # append/popleft are thread-safe
        callback = self._on_async if config.running_mode == "live_stream" else None
        options = vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model_path),
                                     delegate=BaseOptions.Delegate.CPU),
            running_mode=mode,
            num_hands=config.num_hands,
            min_hand_detection_confidence=config.min_hand_detection_confidence,
            min_hand_presence_confidence=config.min_hand_presence_confidence,
            min_tracking_confidence=config.min_tracking_confidence,
            result_callback=callback,
        )
        self._landmarker = vision.HandLandmarker.create_from_options(options)

    def info(self) -> dict:
        return {"mediapipe": self.mediapipe_version, "model_sha256": self.model_sha256,
                "delegate": "CPU", "labels": LABEL_CONVENTION, "labels_swapped": self.swap,
                **self.config._asdict()}

    def _image(self, rgb: np.ndarray):
        return self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))

    def detect(self, rgb: np.ndarray, timestamp_ms: int) -> HandResult:
        """VIDEO or IMAGE mode: run synchronously on this thread."""
        img = self._image(rgb)
        if self.config.running_mode == "video":
            return result_to_arrays(self._landmarker.detect_for_video(img, timestamp_ms), self.swap)
        if self.config.running_mode == "image":
            return result_to_arrays(self._landmarker.detect(img), self.swap)
        raise RuntimeError("detect() is for video / image mode; use submit() in live_stream mode")

    def submit(self, rgb: np.ndarray, timestamp_ms: int) -> None:
        """LIVE_STREAM mode: hand the frame over; the result arrives via take_async()."""
        self._landmarker.detect_async(self._image(rgb), timestamp_ms)

    def _on_async(self, result, _image, timestamp_ms: int) -> None:
        self._async.append((int(timestamp_ms), result_to_arrays(result, self.swap),
                            time.perf_counter()))

    def take_async(self) -> list[tuple[int, HandResult, float]]:
        """LIVE_STREAM results received so far: [(timestamp_ms, result, t_callback)]."""
        out = []
        while self._async:
            out.append(self._async.popleft())
        return out

    def close(self) -> None:
        self._landmarker.close()

    def __enter__(self) -> "HandTracker":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
