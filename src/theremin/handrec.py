"""Per-frame raw record of a hand tracking run (Phase 2), .npz + .json.

Every camera frame gets a row, indexed by its sequence number, including
repeated (duplicate) frames and the warm-up. Three threads write, each its
own columns of its own rows: the camera thread (times, duplicate flag,
brightness), the tracker thread (stage times, MediaPipe timestamp, hands)
and the UI thread (when the overlay of that frame was shown). Arrays are
allocated once for the run's capacity; rows beyond it are counted as
overflow and not stored.

Stage times are perf_counter seconds (absolute; meta["t0"] is the origin):
  t_grab   grab() returned           t_ready  retrieve() returned (decoded)
  t_take   tracker took the frame    t_inf0 / t_inf1  inference start / end
  t_feat   features computed         t_shown  overlay of this frame shown
NaN = did not happen (e.g. a skipped frame has no t_take).

The .npz holds the arrays, the .json the run description (tool version,
camera requested / read back, settings before / after, MediaPipe options,
model hash, events). hand_probe --reanalyze reads both, so the analysis can
change without repeating a measurement.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from theremin import features
from theremin.tracking import MAX_HANDS, HandResult, swaps_labels

FORMAT = "theremin-hands-1"
N = features.N_LANDMARKS


class HandRecorder:
    def __init__(self, capacity: int) -> None:
        if capacity < 1:
            raise ValueError("capacity must be positive")
        self.capacity = capacity
        nan = math.nan
        self.a = {
            "t_grab": np.full(capacity, nan),
            "t_ready": np.full(capacity, nan),
            "dup": np.zeros(capacity, bool),
            "warmup": np.zeros(capacity, bool),
            "brightness": np.full(capacity, nan, np.float32),
            "processed": np.zeros(capacity, bool),
            "t_take": np.full(capacity, nan),
            "t_inf0": np.full(capacity, nan),
            "t_inf1": np.full(capacity, nan),
            "t_feat": np.full(capacity, nan),
            "t_shown": np.full(capacity, nan),
            "ts_ms": np.full(capacity, -1, np.int64),
            "ts_bumped": np.zeros(capacity, bool),
            "n_hands": np.zeros(capacity, np.int8),
            "landmarks": np.full((capacity, MAX_HANDS, N, 3), nan, np.float32),
            "labels": np.full((capacity, MAX_HANDS), features.LABEL_NONE, np.int8),
            "scores": np.full((capacity, MAX_HANDS), nan, np.float32),
            "roles": np.zeros((capacity, MAX_HANDS), np.int8),
            "conflict": np.zeros(capacity, bool),
        }
        self.n = 0              # rows written by the camera thread (= frames seen)
        self.overflow = 0
        self.events: list[dict] = []   # list.append is atomic under the GIL

    def camera_frame(self, seq: int, t_grab: float, t_ready: float, dup: bool, warmup: bool,
                     brightness: float) -> None:
        if seq >= self.capacity:
            self.overflow += 1
            return
        a = self.a
        a["t_grab"][seq] = t_grab
        a["t_ready"][seq] = t_ready
        a["dup"][seq] = dup
        a["warmup"][seq] = warmup
        a["brightness"][seq] = brightness
        self.n = seq + 1

    def tracker_frame(self, seq: int, t_take: float, t_inf0: float, t_inf1: float, t_feat: float,
                      ts_ms: int, bumped: bool, result: HandResult, roles, conflict: bool) -> None:
        if seq >= self.capacity:
            return
        a = self.a
        a["processed"][seq] = True
        a["t_take"][seq] = t_take
        a["t_inf0"][seq] = t_inf0
        a["t_inf1"][seq] = t_inf1
        a["t_feat"][seq] = t_feat
        a["ts_ms"][seq] = ts_ms
        a["ts_bumped"][seq] = bumped
        a["n_hands"][seq] = result.n
        a["landmarks"][seq] = result.landmarks
        a["labels"][seq] = result.labels
        a["scores"][seq] = result.scores
        roles = np.asarray(roles, dtype=np.int8)
        a["roles"][seq, :] = 0
        a["roles"][seq, :roles.size] = roles
        a["conflict"][seq] = conflict

    def shown(self, seq: int, t: float) -> None:
        if 0 <= seq < self.capacity and math.isnan(self.a["t_shown"][seq]):
            self.a["t_shown"][seq] = t

    def event(self, t: float, kind: str, text: str = "") -> None:
        self.events.append({"t": t, "kind": kind, "text": text})

    def arrays(self) -> dict[str, np.ndarray]:
        return {k: v[:self.n].copy() for k, v in self.a.items()}


def save(base: Path, arrays: dict[str, np.ndarray], meta: dict) -> Path:
    """Write base.npz and base.json; returns base."""
    base = Path(base)
    base.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(base.with_suffix(".npz"), **arrays)
    doc = {"format": FORMAT, **meta}
    base.with_suffix(".json").write_text(json.dumps(doc, indent=2, default=_json_default),
                                         encoding="utf-8")
    return base


def load(path: Path) -> tuple[dict[str, np.ndarray], dict]:
    """Read a run from its .npz (the .json next to it gives the description).

    Records written before the handedness fix (tool faz2-a-1: no
    tracker["labels"]) hold MediaPipe's raw labels; with a mirrored input
    they are swapped here, as the tracker does now, and
    meta["labels_converted"] says so.
    """
    path = Path(path)
    npz = path.with_suffix(".npz")
    with np.load(npz) as z:
        arrays = {k: z[k] for k in z.files}
    js = path.with_suffix(".json")
    meta = json.loads(js.read_text(encoding="utf-8")) if js.exists() else {}
    if meta and meta.get("format") != FORMAT:
        raise ValueError(f"{js}: format {meta.get('format')!r}, expected {FORMAT!r}")
    tracker = meta.get("tracker")
    if (tracker and "labels" not in tracker and "labels" in arrays
            and swaps_labels(tracker.get("mirror", True))):
        old = arrays["labels"]
        new = old.copy()
        new[old == features.LABEL_LEFT] = features.LABEL_RIGHT
        new[old == features.LABEL_RIGHT] = features.LABEL_LEFT
        arrays["labels"] = new
        meta["labels_converted"] = "raw MediaPipe labels swapped (mirrored input, tracker.py)"
    return arrays, meta


def _json_default(obj):
    if isinstance(obj, np.generic):
        return obj.item()
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, Path):
        return str(obj)
    raise TypeError(f"not JSON serializable: {type(obj).__name__}")
