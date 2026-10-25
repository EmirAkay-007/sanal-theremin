"""Hand probe (Phase 2): live hand tracking with overlay, stage timestamps and a raw record.

No sound. Camera -> MediaPipe HandLandmarker (Tasks API, VIDEO mode, CPU,
two hands) -> features (palm centre, single points, hand size, roles by
screen half). Design: docs/plan-faz2.md; run guide: docs/faz2.md.

Threads:
  camera    theremin.camera.CameraSource: grab + retrieve, timestamps,
            duplicate check, unique-fps monitor, brightness; publishes the
            newest frame (one reference assignment).
  tracker   TrackerLoop below: takes the newest frame, mirrors it (selfie
            view), runs detect_for_video, computes the features, writes
            the record and publishes a LiveResult tuple.
  UI (main) cv2.imshow + cv2.waitKeyEx: the frame the last result was
            computed on, with its landmarks; numbers in a side panel.
  pulse     theremin.gilpulse.GilPulse (--gil-pulse on / ab; off = no thread).
OpenCV's highgui calls stay on the UI thread; VideoCapture is used only by
the camera thread.

Modes:
  live (default)    camera; q or Esc quits, or --duration seconds.
  --scenario NAME   live, guided (Phase 2 B): still (a0, a1, a2, aB) or
                    vibrato (b). After the warm-up S starts it; every stage
                    has a get-ready countdown and its instruction on screen;
                    P holds (a running stage is aborted and repeated). The
                    run ends after the last stage; the summary adds the
                    jitter / spectrum tables (theremin.jitter).
  --save-frames     live, and every unique raw frame goes to a JPEG folder
                    (a writer thread; the timing of such a run is not a
                    measurement). The frames show your face and your room:
                    keep them on your computer.
  --replay-frames   offline: run the tracker on a saved folder, once per
                    --running-mode (video, live_stream, image), and compare
                    the landmarks between the modes.
  --reanalyze       print the summary of saved runs again (.npz + .json).

Records: data/faz2/hands_<label>_<timestamp>.npz / .json (theremin.handrec).
Window text is English and ASCII only; keys: q / Esc, S, P.

The UI thread also records when each of its loop turns ended (ui_t): a gap
longer than hand_analysis.UI_STALL_S is a UI stall (on Windows the thread
stops while the window is dragged or held), and frames processed during a
stall are never shown.

Examples (Windows PowerShell, repository root, venv active):
  python -u tools\\hand_probe.py
  python -u tools\\hand_probe.py --duration 120 --gil-pulse ab --label o1
  python -u tools\\hand_probe.py --scenario still --gil-pulse on
  python -u tools\\hand_probe.py --scenario still --stages a1,a2,aB
  python -u tools\\hand_probe.py --scenario vibrato
  python -u tools\\hand_probe.py --duration 20 --save-frames
  python tools\\hand_probe.py --replay-frames data\\faz2\\frames_<timestamp>
  python tools\\hand_probe.py --reanalyze data\\faz2\\hands_*.npz
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import math
import queue
import sys
import threading
import time
from pathlib import Path
from typing import NamedTuple

import numpy as np

from theremin import camera as camera_mod
from theremin import desktop, features, gilpulse, hand_analysis, handrec, model, tracking
from theremin import scenario as scenario_mod
from theremin.camera import CameraConfig, CameraSource
from theremin.gilpulse import GilPulse, PulseSchedule
from theremin.handrec import HandRecorder
from theremin.mapping import PitchMap
from theremin import notes
from theremin.tracking import HandTracker, TimestampMapper, TrackerConfig

TOOL_VERSION = "faz2-b-1"
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO_ROOT / "data" / "faz2"
WINDOW = "Hand probe"
PANEL_W = 400
UI_IDLE_MS = 5
PANEL_REFRESH_S = 0.1
RECENT_S = 2.0
MAX_DURATION_S = 600.0          # record capacity when --duration 0 (until q)
SCENARIO_SLACK_S = 600.0        # scenario: record room for holds, repeats and the wait before S
SAVE_QUEUE = 120
JPEG_QUALITY = 95

BG = (32, 32, 32)
TEXT = (230, 230, 230)
DIM = (150, 150, 150)
RED = (60, 60, 255)
GREEN = (90, 220, 90)
YELLOW = (60, 220, 255)
COLORS = {features.ROLE_PITCH: (255, 170, 60), features.ROLE_VOLUME: (90, 220, 90),
          features.ROLE_NONE: (200, 200, 200)}


def parse_resolution(text: str) -> tuple[int, int]:
    try:
        w, h = (int(v) for v in text.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError("resolution must look like 640x480") from None
    if w <= 0 or h <= 0:
        raise argparse.ArgumentTypeError("resolution must be positive")
    return w, h


def parse_exposure(text: str):
    if text == "auto":
        return "auto"
    try:
        v = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("exposure must be auto or an integer such as -6") from None
    if not -13 <= v <= 0:
        raise argparse.ArgumentTypeError("exposure (log2 seconds) must be in -13 ... 0")
    return v


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--device", type=int, default=0, help="camera index (default 0)")
    p.add_argument("--backend", choices=tuple(camera_mod.SET_ORDER), default=None,
                   help="default: dshow on Windows, v4l2 on Linux")
    p.add_argument("--resolution", type=parse_resolution, default=(640, 480), help="default 640x480")
    p.add_argument("--fps", type=float, default=30.0)
    p.add_argument("--fourcc", default="MJPG")
    p.add_argument("--warmup", type=float, default=camera_mod.WARMUP_S,
                   help="seconds left out of the statistics (default 2)")
    p.add_argument("--duration", type=float, default=120.0,
                   help=f"seconds after the warm-up; 0 = until q (record capacity {MAX_DURATION_S:g} s)")
    p.add_argument("--model", type=Path, default=model.DEFAULT_MODEL_PATH)
    p.add_argument("--gil-pulse", choices=gilpulse.MODES, default=None,
                   help="GIL pulse: on (default), off (default with --audio-device), "
                        "ab (on/off every --pulse-period s)")
    p.add_argument("--pulse-period", type=float, default=gilpulse.AB_PERIOD_S)
    p.add_argument("--scenario", choices=("free",) + tuple(scenario_mod.SCENARIO_KINDS), default="free",
                   help="guided stages (Phase 2 B): still = a0 a1 a2 aB, vibrato = b, compare = a1 a2 aB b "
                        "(one camera setting per run, c / d; a0 with --stages), loss = e1 ... e5; free = no stages")
    p.add_argument("--stages", default=None,
                   help="still / compare / loss: comma-separated kinds to run, e.g. a1,a2,aB (default all)")
    p.add_argument("--reps", type=int, default=3,
                   help="repetitions of a0 / a1 / a2 (compare: of a1 and a2), rounds of b (default 3)")
    p.add_argument("--stage-seconds", type=float, default=None,
                   help="override the stage length (quick trial only; measurements use the defaults)")
    p.add_argument("--exposure", type=parse_exposure, default=None,
                   help="DSHOW: auto or a fixed exposure in log2 seconds (-6 = 15.6 ms, -7 = 7.8 ms); "
                        "restored on exit")
    p.add_argument("--restore-exposure", choices=("auto", "manual"), default="auto",
                   help="after --exposure: back to Auto (default; the driver showed Auto in O1) or to "
                        "the value read at start with the Manual flag")
    p.add_argument("--audio-device", type=int, default=None, metavar="N",
                   help="scenario f: run the Phase 1 AudioEngine silent (amplitude 0) on output device N in "
                        "this process; LOST / events / intervals reported as in Phase 1")
    p.add_argument("--pulse-reference", default=None, metavar="FILE",
                   help="with --audio-device: a pulse-on run (.npz, glob: the newest match) whose GIL pulse "
                        "numbers are printed next to the audio callbacks")
    p.add_argument("--label", default=None, help="name part of the record files (default: the scenario)")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--no-save", action="store_true", help="do not write the record")
    p.add_argument("--save-frames", nargs="?", const="", default=None, metavar="DIR",
                   help="also save every unique raw frame as JPEG (default DIR data/faz2/frames_<timestamp>)")
    p.add_argument("--replay-frames", type=Path, metavar="DIR", help="offline run on saved frames")
    p.add_argument("--running-mode", default="video,live_stream,image",
                   help="replay only: comma-separated modes (default all three)")
    p.add_argument("--reanalyze", nargs="+", metavar="FILE", help="saved .npz runs (globs allowed)")
    p.add_argument("--compare", nargs="+", metavar="FILE",
                   help="saved runs side by side, the first is the reference (scenarios c, d; Power Line)")
    args = p.parse_args(argv)
    if args.duration < 0:
        p.error("--duration must be >= 0")
    if args.reps < 1:
        p.error("--reps must be >= 1")
    args.stage_list = None
    if args.scenario != "free":
        kinds = None
        if args.stages:
            kinds = tuple(k.strip() for k in args.stages.split(",") if k.strip())
            bad = [k for k in kinds if k not in scenario_mod.SCENARIO_KINDS[args.scenario]]
            if args.scenario not in scenario_mod.SELECTABLE or bad or not kinds:
                p.error(f"--stages: with --scenario {'/'.join(scenario_mod.SELECTABLE)}, kinds from "
                        f"{scenario_mod.SCENARIO_KINDS.get(args.scenario)}")
        args.stage_list = scenario_mod.build(args.scenario, kinds, args.reps, args.stage_seconds)
    elif args.stages:
        p.error("--stages needs --scenario still, compare or loss")
    if args.label is None:
        args.label = args.scenario
    if args.gil_pulse is None:
        # The pulse competes with the audio callback for the GIL (correction 1): off in f.
        args.gil_pulse = "off" if args.audio_device is not None else "on"
    if args.pulse_period <= 0:
        p.error("--pulse-period must be positive")
    modes = [m.strip() for m in args.running_mode.split(",") if m.strip()]
    bad = [m for m in modes if m not in tracking.RUNNING_MODES]
    if bad or not modes:
        p.error(f"--running-mode: unknown {bad}; choose from {tracking.RUNNING_MODES}")
    args.running_modes = modes
    return args


# --- tracker thread ------------------------------------------------------------

class LiveResult(NamedTuple):
    seq: int
    t_frame: float
    view: np.ndarray            # mirrored BGR frame the landmarks belong to
    result: tracking.HandResult
    hands: list
    conflict: bool
    inference_ms: float
    inference_p50_ms: float     # over the last RECENT_S
    frame_to_result_ms: float   # frame arrival -> features


class TrackerLoop(threading.Thread):
    """Newest camera frame -> mirror -> detect_for_video -> features -> record."""

    def __init__(self, cv2, cam: CameraSource, tracker, recorder: HandRecorder,
                 mapper: TimestampMapper, size: tuple[int, int], mirror: bool = True,
                 clock=time.perf_counter) -> None:
        super().__init__(name="tracker", daemon=True)
        self.cv2 = cv2
        self.cam = cam
        self.tracker = tracker
        self.recorder = recorder
        self.mapper = mapper
        self.size = size
        self.mirror = mirror
        self.clock = clock
        self.latest: LiveResult | None = None
        self.error: str | None = None
        self._halt = threading.Event()
        self._recent: collections.deque[tuple[float, float]] = collections.deque()

    def stop(self) -> None:
        self._halt.set()
        self.cam.new_frame.set()

    def run(self) -> None:
        try:
            self._run()
        except Exception as exc:          # reported by the UI and the summary
            self.error = f"{type(exc).__name__}: {exc}"

    def _run(self) -> None:
        last_seq = -1
        w, h = self.size
        clock = self.clock
        while not self._halt.is_set():
            self.cam.new_frame.wait(0.1)
            self.cam.new_frame.clear()
            f = self.cam.latest
            if f is None or f.seq == last_seq:
                if not self.cam.is_alive() and self.cam.latest is f:
                    return
                continue
            last_seq = f.seq
            t_take = clock()
            view, rgb = tracking.prepare(self.cv2, f.image, self.mirror)
            ts, bumped = self.mapper.map(f.t_frame)
            t_inf0 = clock()
            res = self.tracker.detect(rgb, ts)
            t_inf1 = clock()
            hands, conflict = features.frame_features(res.landmarks[:res.n], res.labels[:res.n],
                                                      res.scores[:res.n], w, h)
            t_feat = clock()
            self.recorder.tracker_frame(f.seq, t_take, t_inf0, t_inf1, t_feat, ts, bumped, res,
                                        [hd.role for hd in hands], conflict)
            inf = t_inf1 - t_inf0
            self._recent.append((t_inf1, inf))
            while self._recent and self._recent[0][0] < t_inf1 - RECENT_S:
                self._recent.popleft()
            p50 = float(np.median([d for _, d in self._recent])) * 1000.0
            self.latest = LiveResult(f.seq, f.t_frame, view, res, hands, conflict, inf * 1000.0, p50,
                                     (t_feat - f.t_frame) * 1000.0)


# --- frame saver -----------------------------------------------------------------

class FrameSaver(threading.Thread):
    """Writes unique raw frames as JPEG + frames.csv (seq, frame time relative to t0)."""

    def __init__(self, cv2, folder: Path, t0: float) -> None:
        super().__init__(name="frame-saver", daemon=True)
        self.cv2 = cv2
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.t0 = t0
        self.q: queue.Queue = queue.Queue(maxsize=SAVE_QUEUE)
        self.saved = 0
        self.dropped = 0
        self._csv = open(self.folder / "frames.csv", "w", encoding="ascii")
        self._csv.write("seq,t_frame_s,warmup\n")

    def put(self, frame) -> None:
        try:
            self.q.put_nowait(frame)
        except queue.Full:
            self.dropped += 1

    def run(self) -> None:
        params = [self.cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY]
        while True:
            frame = self.q.get()
            if frame is None:
                break
            self.cv2.imwrite(str(self.folder / f"{frame.seq:06d}.jpg"), frame.image, params)
            self._csv.write(f"{frame.seq},{frame.t_frame - self.t0:.6f},{int(frame.warmup)}\n")
            self.saved += 1
        self._csv.close()

    def close(self) -> None:
        self.q.put(None)
        self.join()


# --- UI loop times ------------------------------------------------------------------

class UiTimes:
    """End time of every UI loop turn (preallocated; written by the UI thread only)."""

    def __init__(self, capacity: int) -> None:
        self.t = np.full(capacity, math.nan)
        self.n = 0
        self.dropped = 0

    def mark(self, t: float) -> None:
        if self.n < self.t.size:
            self.t[self.n] = t
            self.n += 1
        else:
            self.dropped += 1

    def array(self) -> np.ndarray:
        return self.t[:self.n].copy()


# --- drawing -----------------------------------------------------------------------

def display_scale(size: tuple[int, int], area) -> float:
    """Image scale so that image + panel fit the work area (never above 1)."""
    if area is None:
        return 1.0
    avail_w = area[2] - desktop.FRAME_W - PANEL_W
    avail_h = area[3] - desktop.FRAME_H
    return max(0.25, min(1.0, avail_w / size[0], avail_h / size[1]))


class Painter:
    def __init__(self, cv2, size: tuple[int, int], scale: float) -> None:
        self.cv2 = cv2
        self.w, self.h = size
        self.scale = scale
        self.iw, self.ih = int(round(self.w * scale)), int(round(self.h * scale))
        self.canvas = np.zeros((max(self.ih, 480), self.iw + PANEL_W, 3), np.uint8)
        self.pitch_map = PitchMap()
        self.regions = [features.PitchRegion(f, self.w) for f in features.REGION_FRACTIONS]

    def text(self, s: str, x: int, y: int, color=TEXT, scale: float = 0.45, thick: int = 1) -> None:
        self.cv2.putText(self.canvas, s, (x, y), self.cv2.FONT_HERSHEY_SIMPLEX, scale, color, thick,
                         self.cv2.LINE_AA)

    def _pt(self, x: float, y: float) -> tuple[int, int]:
        return int(round(x * self.scale)), int(round(y * self.scale))

    def frame(self, live: LiveResult | None) -> None:
        cv2 = self.cv2
        c = self.canvas
        c[:] = BG
        if live is None:
            self.text("waiting for the camera ...", 20, 40)
            return
        img = live.view if self.scale == 1.0 else cv2.resize(live.view, (self.iw, self.ih),
                                                           interpolation=cv2.INTER_AREA)
        c[:self.ih, :self.iw] = img
        # Assignment boundary (image centre) and the start of the 0.625 region.
        cx = self._pt(self.w / 2, 0)[0]
        cv2.line(c, (cx, 0), (cx, self.ih - 1), YELLOW, 1)
        for reg in self.regions:
            if reg.fraction != 0.5:
                x0 = self._pt(reg.x0, 0)[0]
                for y in range(0, self.ih, 12):
                    cv2.line(c, (x0, y), (x0, min(y + 5, self.ih - 1)), DIM, 1)
        lm = features.to_px(live.result.landmarks[:live.result.n], self.w, self.h)
        for i, hand in enumerate(live.hands):
            color = COLORS[hand.role]
            pts = [self._pt(x, y) for x, y in lm[i]]
            for a, b in features.HAND_CONNECTIONS:
                cv2.line(c, pts[a], pts[b], color, 1, cv2.LINE_AA)
            for p in pts:
                cv2.circle(c, p, 2, color, -1, cv2.LINE_AA)
            cv2.line(c, pts[features.WRIST], pts[features.MIDDLE_MCP], (255, 255, 255), 1, cv2.LINE_AA)
            pc = self._pt(*hand.center)
            cv2.drawMarker(c, pc, (0, 255, 255), cv2.MARKER_CROSS, 14, 2)
            tag = (f"{features.ROLE_NAMES[hand.role]}  {features.LABEL_NAMES[hand.label]} "
                   f"{hand.score:.2f}")
            wx, wy = pts[features.WRIST]
            self.text(tag, max(2, wx - 60), min(self.ih - 6, wy + 22), color, 0.5, 1)

    def banner(self, big: tuple[str, tuple] | None, lines: list[tuple[str, tuple]]) -> None:
        """Scenario status over the top of the image: one big line, then small ones."""
        h = 44 + 20 * len(lines)
        self.canvas[:h, :self.iw] = BG
        if big:
            self.text(big[0], 10, 32, big[1], 0.85, 2)
        y = 58
        for s, color in lines:
            self.text(s, 10, y, color, 0.5, 1)
            y += 20

    def panel(self, lines: list[tuple[str, tuple]]) -> None:
        x = self.iw + 14
        self.canvas[:, self.iw:] = BG
        y = 26
        for s, color in lines:
            if s:
                self.text(s, x, y, color)
            y += 21


def panel_lines(live: LiveResult | None, cam: CameraSource, tracker_info: dict, pulse_mode: str,
                elapsed: float, duration: float, pitch_map: PitchMap, w: int) -> list:
    fps, p50 = cam.monitor.snapshot      # stats() would iterate a deque the camera thread changes
    lines = [(f"Hand probe  mediapipe {tracker_info['mediapipe']}  "
              f"{tracker_info['running_mode'].upper()} CPU", TEXT), ("", TEXT)]
    lines.append((f"camera   unique {fps:5.1f} fps   p50 {p50:5.1f} ms", TEXT))
    lines.append((f"frames {cam.frames}   duplicates {cam.duplicates}   failed {cam.failed_reads}", DIM))
    if live is not None:
        lines.append((f"inference {live.inference_ms:5.1f} ms   p50 (2 s) {live.inference_p50_ms:5.1f} ms",
                      TEXT))
        lines.append((f"frame -> result {live.frame_to_result_ms:5.1f} ms", TEXT))
        lines.append((f"hands {live.result.n}" + ("   SAME HALF" if live.conflict else ""),
                      YELLOW if live.conflict else TEXT))
        regions = [features.PitchRegion(fr, w) for fr in features.REGION_FRACTIONS]
        for hand in sorted(live.hands, key=lambda hd: hd.role):
            name = features.ROLE_NAMES[hand.role]
            lines.append((f"{name:<6} label {features.LABEL_NAMES[hand.label]:<5} {hand.score:.2f}",
                          COLORS[hand.role]))
            lines.append((f"   x {hand.center[0]:6.1f}  y {hand.center[1]:6.1f}  size {hand.size:5.1f} px",
                          COLORS[hand.role]))
            if hand.role == features.ROLE_PITCH:
                reg = regions[0]
                u = reg.u(hand.center[0])
                if 0.0 <= u <= 1.0:
                    note, cents = notes.nearest(pitch_map.log2f(u))
                    lines.append((f"   region {reg.px:.0f} px: {note} {cents:+.0f} c  "
                                  f"{reg.cents_per_px(pitch_map):.2f} cent/px", DIM))
                else:
                    lines.append((f"   region {reg.px:.0f} px: outside", DIM))
    lines.append(("", TEXT))
    lines.append((f"GIL pulse {pulse_mode}", DIM))
    end = f" / {duration:.0f}" if duration > 0 else ""
    lines.append((f"time {max(0.0, elapsed):5.0f}{end} s" + ("   (warm-up)" if elapsed < 0 else ""), DIM))
    if cam.warning:
        lines.append((camera_mod.warning_text(fps, p50)[:44], RED))
        lines.append(("  " + camera_mod.warning_text(fps, p50)[44:], RED))
    lines.append(("", TEXT))
    lines.append(("q / Esc   quit, summary, save", DIM))
    return lines


def scenario_banner(st: scenario_mod.Status | None, total: int, elapsed: float, cam: CameraSource,
                    chars: int) -> tuple[tuple[str, tuple] | None, list]:
    """(big line, small lines) for the scenario banner; English, ASCII."""
    if st is None:
        return None, []
    if st.phase == "wait":
        fps, _ = cam.monitor.snapshot
        if elapsed < 0:
            return ("WARM-UP", DIM), [("wait for the camera to settle", DIM)]
        ok = fps >= hand_analysis.VALID_MIN_FPS
        return (("Press S to start", GREEN if ok else YELLOW),
                [(f"unique fps {fps:.1f} (needs >= {hand_analysis.VALID_MIN_FPS:g})", GREEN if ok else RED),
                 (f"{total} stages; P holds, q quits", DIM)])
    if st.phase == "done":
        return ("DONE", GREEN), [("summary in the console", DIM)]
    stage = st.stage
    small = [(line, TEXT) for line in scenario_mod.wrap(stage.text, chars)]
    head = f"{st.index + 1}/{total}"
    if st.phase == "hold":
        return (f"HOLD  next {stage.name}", RED), [("press P to continue", RED)] + small
    if st.phase == "pause":
        return (f"GET READY  {stage.name}  {math.ceil(st.remaining_s):.0f}", YELLOW), \
            [(f"stage {head}, {stage.duration_s:.0f} s", DIM)] + small
    if st.cue:
        return (f"{st.cue}   {stage.name}  {math.ceil(st.remaining_s):.0f} s", RED), \
            [(f"stage {head}", DIM)] + small
    return (f"{stage.name}  {math.ceil(st.remaining_s):.0f} s", GREEN), [(f"stage {head}", DIM)] + small


# --- live run ------------------------------------------------------------------------

def run_ui(cv2, painter: Painter, cam: CameraSource, loop: TrackerLoop, recorder: HandRecorder,
           tracker_info: dict, pulse_mode: str, duration: float, area,
           runner: scenario_mod.Runner | None = None, ui_times: UiTimes | None = None) -> str:
    cv2.namedWindow(WINDOW, cv2.WINDOW_AUTOSIZE)
    if area is not None:
        cv2.moveWindow(WINDOW, area[0] + 8, area[1] + 8)
    shown = -1
    t_panel = 0.0
    reason = "duration"
    chars = max(20, int(painter.iw / 9))
    while True:
        now = time.perf_counter()
        if cam.t_first is not None:
            elapsed = now - cam.t_first - cam.warmup_s
            if runner is None and duration > 0 and elapsed >= duration:
                break
        else:
            elapsed = -cam.warmup_s
        if cam.error or loop.error or (not cam.is_alive()):
            reason = f"stopped: {cam.error or loop.error or 'camera thread ended'}"
            break
        status = runner.update(now) if runner is not None else None
        if status is not None and status.phase == "done":
            reason = "scenario done"
            break
        live = loop.latest
        new = live is not None and live.seq != shown
        if new or now - t_panel >= PANEL_REFRESH_S:
            if new:
                painter.frame(live)
            if runner is not None:
                painter.banner(*scenario_banner(status, len(runner.stages), elapsed, cam, chars))
            painter.panel(panel_lines(live, cam, tracker_info, pulse_mode, elapsed, duration,
                                      painter.pitch_map, painter.w))
            cv2.imshow(WINDOW, painter.canvas)
            t_panel = now
        key = cv2.waitKeyEx(1 if new else UI_IDLE_MS)
        t_key = time.perf_counter()
        if ui_times is not None:
            ui_times.mark(t_key)
        if new:
            recorder.shown(live.seq, t_key)
            shown = live.seq
        if key in (ord("q"), ord("Q"), 27):
            reason = "key"
            break
        if runner is not None and key in (ord("s"), ord("S")) and elapsed >= 0:
            runner.start(t_key)
        if runner is not None and key in (ord("p"), ord("P")):
            runner.toggle_hold(t_key)
        try:
            if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                reason = "window closed"
                break
        except cv2.error:
            reason = "window closed"
            break
    cv2.destroyAllWindows()
    return reason


def live_main(args) -> int:
    try:
        model.verify(args.model)
    except model.ModelError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    import cv2
    w, h = args.resolution
    cfg = CameraConfig(device=args.device, width=w, height=h, fps=args.fps, fourcc=args.fourcc,
                       backend=args.backend, warmup_s=args.warmup)
    print(f"OpenCV {cv2.__version__}, Python {sys.version.split()[0]}")
    tracker = HandTracker(args.model, TrackerConfig(running_mode="video"))
    tinfo = tracker.info()
    print(f"MediaPipe {tinfo['mediapipe']}, HandLandmarker VIDEO, CPU, num_hands {tinfo['num_hands']}, "
          f"model SHA-256 OK")
    try:
        cap, cam_info = camera_mod.open_capture(cv2, cfg)
    except RuntimeError as exc:
        tracker.close()
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Camera {cam_info['backend'].upper()} [{args.device}]: requested {cam_info['requested']} -> "
          f"{cam_info['actual']}, open {cam_info['open_ms']:.0f} ms")
    print("Settings read back: " + ", ".join(f"{k} {v}" for k, v in cam_info["settings_before"].items()))
    size = (int(cam_info["settings_before"]["FRAME_WIDTH"]) or w,
            int(cam_info["settings_before"]["FRAME_HEIGHT"]) or h)
    if args.exposure is not None:
        try:
            cam_info["exposure_set"] = camera_mod.set_exposure(cv2, cap, cam_info["backend"], args.exposure)
        except ValueError as exc:
            cap.release()
            tracker.close()
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        e = cam_info["exposure_set"]
        ms = "" if args.exposure == "auto" else f" ({camera_mod.exposure_ms(args.exposure):.1f} ms)"
        print(f"Exposure {args.exposure}{ms}: set {e}; restored to {args.restore_exposure} on exit")

    pulse_ref = None
    if args.pulse_reference:
        pulse_ref = load_pulse_reference(args.pulse_reference)
        if pulse_ref is None:
            print(f"WARNING: --pulse-reference {args.pulse_reference}: no pulse-on run found", file=sys.stderr)
    audio = None
    if args.audio_device is not None:
        audio = SilentAudio(args.audio_device)
        print(f"Audio: silent AudioEngine on [{args.audio_device}], amplitude 0, switchinterval "
              f"{audio.switch_ms:g} ms; GIL pulse {args.gil_pulse}")
        if args.gil_pulse != "off":
            print("  WARNING: the GIL pulse competes with the audio callback (correction 1); f uses off")

    runner = None
    if args.stage_list:
        # Room for the stages, holds and repeats, and the time before S.
        run_s = scenario_mod.total_s(args.stage_list) + SCENARIO_SLACK_S
    else:
        run_s = args.duration if args.duration > 0 else MAX_DURATION_S
    capacity = int((run_s + args.warmup + 5.0) * max(args.fps, 30.0) * 1.5)
    recorder = HandRecorder(capacity)
    if args.stage_list:
        runner = scenario_mod.Runner(args.stage_list, recorder.event)
    ui_times = UiTimes(int((run_s + args.warmup + 5.0) * 1000 / UI_IDLE_MS))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    t0 = time.perf_counter()
    saver = None
    if args.save_frames is not None:
        folder = Path(args.save_frames) if args.save_frames else args.out / f"frames_{stamp}"
        saver = FrameSaver(cv2, folder, t0)
        (folder / "camera.json").write_text(json.dumps(cam_info, indent=2), encoding="utf-8")
        print(f"Saving frames to {folder} (timing of this run is not a measurement). "
              "The frames show your face and your room: keep them local.")
    cam = CameraSource(cap, recorder, warmup_s=args.warmup, on_frame=saver.put if saver else None,
                       backend=cam_info["backend"])
    mapper = TimestampMapper(t0)
    loop = TrackerLoop(cv2, cam, tracker, recorder, mapper, size)
    schedule = PulseSchedule(args.gil_pulse, t0, args.pulse_period)
    pulse = GilPulse(schedule, capacity=int((run_s + args.warmup + 5.0) * 1100))
    area = desktop.work_area()
    painter = Painter(cv2, size, display_scale(size, area))

    with desktop.timer_resolution_1ms() as timer:
        print(f"Timer resolution: timeBeginPeriod(1) -> {timer}. GIL pulse: {args.gil_pulse}. "
              f"Warm-up {args.warmup:g} s, then "
              + (f"scenario {args.scenario}: {len(args.stage_list)} stages, "
                 f"~{scenario_mod.total_s(args.stage_list) / 60:.1f} min after S" if args.stage_list
                 else ('until q' if args.duration == 0 else f'{args.duration:g} s')) + ".",
              flush=True)
        if saver:
            saver.start()
        cam.start()
        loop.start()
        pulse.start()
        reason = "error"
        try:
            if audio is not None:
                audio.start()
            reason = run_ui(cv2, painter, cam, loop, recorder, tinfo, args.gil_pulse, args.duration, area,
                            runner, ui_times)
        except KeyboardInterrupt:
            reason = "Ctrl+C"
        finally:
            if audio is not None:
                audio.stop()
            pulse.stop()
            loop.stop()
            loop.join(2.0)
            cam.stop()
            cam.join(2.0)
            pulse.join(2.0)
            settings_after = camera_mod.read_settings(cv2, cap)
            if args.exposure is not None:
                cam_info["exposure_restore"] = camera_mod.restore_exposure(
                    cv2, cap, cam_info["backend"], args.restore_exposure,
                    cam_info["settings_before"]["EXPOSURE"])
                cam_info["settings_restored"] = camera_mod.read_settings(cv2, cap)
            cap.release()
            tracker.close()
            if saver:
                saver.close()
    print(f"Stopped ({reason}).")
    if cam.error or loop.error:
        print(f"ERROR: {cam.error or loop.error}", file=sys.stderr)

    arrays = recorder.arrays()
    pt, pl = pulse.arrays()
    cam_info["settings_after"] = settings_after
    # With --exposure the end state is the one after the restore.
    final = cam_info.get("settings_restored", settings_after)
    changed = {k: (cam_info["settings_before"][k], v) for k, v in final.items()
               if cam_info["settings_before"].get(k) != v}
    meta = {
        "tool": TOOL_VERSION, "label": args.label, "stamp": stamp, "t0": t0, "stop_reason": reason,
        "camera": cam_info, "frame_time": camera_mod.frame_time_key(cam_info["backend"]),
        "tracker": tinfo, "size": list(size),
        "warmup_s": args.warmup, "duration_arg_s": args.duration,
        "gil_pulse": schedule._asdict(), "pulse_dropped": pulse.dropped,
        "frames_saved": saver is not None,
        "saver": {"saved": saver.saved, "dropped": saver.dropped, "folder": str(saver.folder)} if saver else None,
        "camera_failed_reads": cam.failed_reads, "record_overflow": recorder.overflow,
        "timer_resolution": timer, "work_area": list(area) if area else None,
        "display_scale": painter.scale, "platform": sys.platform, "python": sys.version.split()[0],
        "opencv": cv2.__version__, "events": recorder.events,
        "region_fractions": list(features.REGION_FRACTIONS),
        "ui_times_dropped": ui_times.dropped,
    }
    arrays["ui_t"] = ui_times.array()
    if audio is not None:
        meta["audio"] = {"period_s": audio.period_s}
        if audio.collector.origin is not None:
            # Absolute perf_counter times, the clock of the hand record.
            arrays["audio_t"] = audio.collector.arrays()[0] + audio.collector.origin
    if pulse_ref is not None:
        meta["pulse_reference"] = pulse_ref
    if runner is not None:
        meta["scenario"] = {"name": args.scenario, "stages": [list(st) for st in runner.stages],
                            "settle_s": scenario_mod.SETTLE_S, "completed": runner.completed,
                            "aborted": runner.aborted}
    summary = hand_analysis.summarize(arrays, meta, (pt, pl), schedule)
    print(hand_analysis.format_summary(summary, meta), flush=True)
    if changed:
        print("  NOTE: camera settings differ at the end: "
              + ", ".join(f"{k} {a} -> {b}" for k, (a, b) in changed.items()))
    if saver:
        print(f"  frames saved: {saver.saved} (dropped {saver.dropped}) in {saver.folder}")
        print("  This run saved frames: its timing is not a measurement.")
    if recorder.overflow:
        print(f"  WARNING: record full, {recorder.overflow} frames not stored")
    if args.exposure is not None:
        r = cam_info["exposure_restore"]
        print(f"  exposure restored to {r['mode']}: {'OK' if r['restored'] else 'FAILED'} (EXPOSURE now "
              f"{r['exposure_read']:g}, at start {r['value_before']:g}); check the driver dialog")
    if audio is not None:
        meta["audio"].update(audio.report(args.label, stamp, None if args.no_save else args.out))
    if not args.no_save:
        meta["summary"] = summary
        arrays["pulse_t"], arrays["pulse_late"] = pt, pl
        base = handrec.save(args.out / f"hands_{args.label}_{stamp}", arrays, meta)
        print(f"  raw data: {base}.npz / .json", flush=True)
    return 0 if not (cam.error or loop.error) else 1


# --- silent audio engine (scenario f) ---------------------------------------------------

class SilentAudio:
    """Phase 1 AudioEngine at amplitude 0 in this process, with its callback statistics.

    Same engine, stream settings and switch interval (1 ms) as Phase 1; the
    report and the .npz / .json are the Phase 1 ones (engine_probe
    --reanalyze reads them).
    """

    def __init__(self, device: int) -> None:
        from theremin.audio.engine import SWITCH_INTERVAL_S, AudioEngine
        from theremin.audio.stats import StatsCollector
        self.engine = AudioEngine(device=device)        # params start at amplitude 0
        self.collector = StatsCollector(self.engine.ring)
        self.device = device
        self.switch_ms = SWITCH_INTERVAL_S * 1000.0
        self.period_s = self.engine.blocksize / self.engine.samplerate
        self.latency = None
        self.stop_reached = None

    def start(self) -> None:
        self.collector.start()
        self.engine.start()
        self.latency = self.engine.stream_latency

    def stop(self) -> None:
        if self.engine.stream is not None:
            self.stop_reached = self.engine.stop()
        self.collector.stop()

    def report(self, label: str, stamp: str, out: Path | None) -> dict:
        from theremin.audio import report as audio_report
        summary = self.collector.summary(audio_report.PERIOD_S)
        counters = self.engine.counters()
        info = {"load": "hand probe (camera + MediaPipe + UI), silent", "device": self.device,
                "stream_latency_ms": None if self.latency is None else round(self.latency * 1000, 2),
                "switch_interval_ms": self.switch_ms, "level_db": None, "stop_reached": self.stop_reached}
        print(audio_report.format_report(f"hands-{label}", summary, counters, info), flush=True)
        doc = {"lost_blocks": summary.blocks.lost, "events": len(summary.events),
               "verdicts": audio_report.verdicts(summary)}
        if out is not None:
            base = audio_report.save(out, f"hands-{label}", stamp, self.collector, summary, counters, info)
            print(f"  audio raw data: {base}.npz / .json (engine_probe --reanalyze)", flush=True)
            doc["file"] = str(base)
        return doc


# --- reanalyze -----------------------------------------------------------------------

def load_pulse_reference(pattern: str) -> dict | None:
    hits = sorted(glob.glob(pattern), key=lambda x: Path(x).stat().st_mtime)
    for path in reversed(hits or [pattern]):
        try:
            arrays, meta = handrec.load(Path(path))
        except (OSError, ValueError):
            continue
        sched = PulseSchedule(**meta["gil_pulse"]) if meta.get("gil_pulse") else PulseSchedule("off")
        pulse = (arrays.get("pulse_t", np.empty(0)), arrays.get("pulse_late", np.empty(0)))
        ref = hand_analysis.pulse_reference(hand_analysis.summarize(arrays, meta, pulse, sched), meta)
        if ref is not None:
            ref["file"] = str(path)
            return ref
    return None


def expand(patterns: list[str]) -> list[Path]:
    out: list[Path] = []
    for pat in patterns:
        hits = sorted(glob.glob(pat))
        out.extend(Path(h) for h in (hits or [pat]))
    return out


def reanalyze(patterns: list[str]) -> int:
    status = 0
    for path in expand(patterns):
        try:
            arrays, meta = handrec.load(path)
        except (OSError, ValueError) as exc:
            print(f"{path}: ERROR {exc}", file=sys.stderr)
            status = 1
            continue
        sched = PulseSchedule(**meta["gil_pulse"]) if meta.get("gil_pulse") else PulseSchedule("off")
        pulse = (arrays.get("pulse_t", np.empty(0)), arrays.get("pulse_late", np.empty(0)))
        summary = hand_analysis.summarize(arrays, meta, pulse, sched)
        print(f"\n=== {path} ({meta.get('label', '?')}, {meta.get('stamp', '?')}, tool {meta.get('tool', '?')})")
        if meta.get("frames_saved"):
            print("  This run saved frames: its timing is not a measurement.")
        if meta.get("labels_converted"):
            print(f"  Older record: {meta['labels_converted']}.")
        print(hand_analysis.format_summary(summary, meta))
    return status


# --- replay --------------------------------------------------------------------------

def read_frame_list(folder: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """frames.csv -> (seq, frame time s, warmup); older folders call the column t_grab_s."""
    rows = np.loadtxt(Path(folder) / "frames.csv", delimiter=",", skiprows=1, ndmin=2)
    if rows.size == 0:
        raise ValueError(f"{folder}: no frames")
    return rows[:, 0].astype(np.int64), rows[:, 1], rows[:, 2].astype(bool)


def match_hands(a: np.ndarray, b: np.ndarray, w: int, h: int) -> float:
    """Largest landmark distance (px) between two frames' hands, slots matched by palm centre.

    a, b: (n, 21, 3) normalized with the same n (1 or 2).
    """
    pa, pb = features.to_px(a, w, h), features.to_px(b, w, h)
    if a.shape[0] == 2:
        ca, cb = features.palm_center(pa), features.palm_center(pb)
        straight = np.linalg.norm(ca - cb, axis=1).sum()
        crossed = np.linalg.norm(ca - cb[::-1], axis=1).sum()
        if crossed < straight:
            pb = pb[::-1]
    return float(np.linalg.norm(pa - pb, axis=-1).max())


def replay_mode(cv2, tracker, folder: Path, seqs, times, warm, size, mode: str) -> HandRecorder:
    rec = HandRecorder(int(seqs.max()) + 1)
    w, h = size
    base = time.perf_counter()
    for s, t, wu in zip(seqs, times, warm):
        rec.camera_frame(int(s), base + t, base + t, False, bool(wu), math.nan)
    if mode == "live_stream":
        start = time.perf_counter() - times[0]
        submitted = {}
        for s, t in zip(seqs, times):
            img = cv2.imread(str(folder / f"{int(s):06d}.jpg"))
            _, rgb = tracking.prepare(cv2, img)
            delay = start + t - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            ts = int(round(t * 1000.0))
            t_sub = time.perf_counter()
            tracker.submit(rgb, ts)
            submitted[ts] = (int(s), t_sub)
        time.sleep(1.0)
        for ts, res, t_cb in tracker.take_async():
            if ts not in submitted:
                continue
            s, t_sub = submitted[ts]
            hands, conflict = features.frame_features(res.landmarks[:res.n], res.labels[:res.n],
                                                      res.scores[:res.n], w, h)
            rec.tracker_frame(s, t_sub, t_sub, t_cb, t_cb, ts, False, res,
                              [hd.role for hd in hands], conflict)
        return rec
    mapper = TimestampMapper(0.0)
    for s, t in zip(seqs, times):
        img = cv2.imread(str(folder / f"{int(s):06d}.jpg"))
        t_take = time.perf_counter()
        _, rgb = tracking.prepare(cv2, img)
        ts, bumped = mapper.map(t)
        t0 = time.perf_counter()
        res = tracker.detect(rgb, ts)
        t1 = time.perf_counter()
        hands, conflict = features.frame_features(res.landmarks[:res.n], res.labels[:res.n],
                                                  res.scores[:res.n], w, h)
        rec.tracker_frame(int(s), t_take, t0, t1, time.perf_counter(), ts, bumped, res,
                          [hd.role for hd in hands], conflict)
    return rec


def compare_records(ref: dict, other: dict, size) -> dict:
    """Landmark agreement of two replays of the same frames."""
    w, h = size
    both = ref["processed"] & other["processed"] & ~ref["warmup"]
    same_n = both & (ref["n_hands"] == other["n_hands"])
    diffs = []
    for i in np.flatnonzero(same_n & (ref["n_hands"] > 0)):
        n = int(ref["n_hands"][i])
        diffs.append(match_hands(ref["landmarks"][i, :n], other["landmarks"][i, :n], w, h))
    d = np.asarray(diffs)
    return {
        "frames_both": int(both.sum()),
        "missing_in_other": int((ref["processed"] & ~ref["warmup"] & ~other["processed"]).sum()),
        "same_hand_count": float(same_n.sum() / both.sum()) if both.sum() else math.nan,
        "landmark_max_px_p50": pct(d, 50), "landmark_max_px_p95": pct(d, 95),
        "landmark_max_px_max": float(d.max()) if d.size else math.nan,
    }


def pct(x, q) -> float:
    return hand_analysis.pct(x, q)


def replay_main(args) -> int:
    import cv2
    folder = args.replay_frames
    seqs, times, warm = read_frame_list(folder)
    first = cv2.imread(str(folder / f"{int(seqs[0]):06d}.jpg"))
    if first is None:
        print(f"ERROR: cannot read {folder / f'{int(seqs[0]):06d}.jpg'}", file=sys.stderr)
        return 1
    size = (first.shape[1], first.shape[0])
    print(f"Replay of {len(seqs)} frames ({size[0]}x{size[1]}) from {folder}")
    print("Timing here is offline (JPEG frames, no camera); compare modes with each other only.")
    records = {}
    for mode in args.running_modes:
        with HandTracker(args.model, TrackerConfig(running_mode=mode)) as tracker:
            rec = replay_mode(cv2, tracker, folder, seqs, times, warm, size, mode)
        arrays = rec.arrays()
        records[mode] = arrays
        t = hand_analysis.timing_summary(arrays)
        d = hand_analysis.detection_summary(arrays)
        name = "submit -> callback" if mode == "live_stream" else "inference"
        print(f"\n[{mode}] processed {t['processed']} of {int((~warm).sum())} frames; "
              f"{name} {hand_analysis._d(t['inference'])}")
        print(f"  detection: 2 hands {d['hands_2'] * 100:.1f} %, 1 hand {d['hands_1'] * 100:.1f} %, "
              f"0 hands {d['hands_0'] * 100:.1f} %")
        if not args.no_save:
            meta = {"tool": TOOL_VERSION, "label": f"replay_{mode}", "replay_of": str(folder),
                    "size": list(size), "tracker": tracker.info(), "events": []}
            base = handrec.save(args.out / f"replay_{mode}_{time.strftime('%Y%m%d-%H%M%S')}", arrays, meta)
            print(f"  raw data: {base}.npz / .json")
    ref_mode = args.running_modes[0]
    for mode in args.running_modes[1:]:
        c = compare_records(records[ref_mode], records[mode], size)
        print(f"\n{mode} vs {ref_mode}: frames in both {c['frames_both']}, missing in {mode} "
              f"{c['missing_in_other']}, same hand count {c['same_hand_count'] * 100:.1f} %; "
              f"largest landmark difference per frame p50 {c['landmark_max_px_p50']:.2f} / "
              f"p95 {c['landmark_max_px_p95']:.2f} / max {c['landmark_max_px_max']:.2f} px")
    return 0


def compare(patterns: list[str]) -> int:
    rows = []
    for path in expand(patterns):
        try:
            arrays, meta = handrec.load(path)
        except (OSError, ValueError) as exc:
            print(f"{path}: ERROR {exc}", file=sys.stderr)
            return 1
        sched = PulseSchedule(**meta["gil_pulse"]) if meta.get("gil_pulse") else PulseSchedule("off")
        pulse = (arrays.get("pulse_t", np.empty(0)), arrays.get("pulse_late", np.empty(0)))
        rows.append(hand_analysis.run_metrics(hand_analysis.summarize(arrays, meta, pulse, sched), meta))
        print(f"  {meta.get('label', '?')}: {path}")
    if len(rows) < 2:
        print("ERROR: --compare needs at least two runs", file=sys.stderr)
        return 1
    print(hand_analysis.format_compare(rows))
    return 0


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.reanalyze:
        return reanalyze(args.reanalyze)
    if args.compare:
        return compare(args.compare)
    if args.replay_frames:
        return replay_main(args)
    return live_main(args)


if __name__ == "__main__":
    sys.exit(main())
