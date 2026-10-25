"""Mouse theremin (Phase 1 C): play the audio engine with the mouse in an OpenCV window.

x = pitch (left low, G3-G6), y = volume (bottom edge silent), pointer
outside the window = hand lost (docs/kararlar.md, decision 15). The chain is
the one Phase 2 will use with the camera: hand -> (camera simulation) ->
HandGate -> Params -> AudioEngine. No new DSP here.

Threads (docs/plan-faz0-faz1.md, section 3.10):
  UI (main)   cv2.imshow + cv2.waitKeyEx, keys, drawing, live counters;
              publishes its tick time and the window's screen rectangle.
  control     theremin.control.ControlLoop: 100 Hz, or the simulated
              camera frame times; mouse or autoplay -> HandGate -> engine.
  audio       AudioEngine callback (Phase 1 B), WASAPI shared, 48 kHz, 256.
  stats       StatsCollector drains the callback ring.
The UI thread holds the GIL only for short Python steps: OpenCV's Python
bindings release it inside every call (imshow, waitKeyEx, putText, ...).

The pointer is read with GetCursorPos (theremin.desktop) and compared with
the image rectangle from cv2.getWindowImageRect, because OpenCV reports no
"mouse left the window" event. If the UI thread stops ticking for 100 ms
(Windows runs a modal loop while a window is dragged), the mouse counts as
"no hand": held 100 ms, then released. Autoplay keeps playing.

Closing summary (docs/kararlar.md, PR #4 review): lost blocks (mandatory
criterion <= 3), loss events with the nearest marker and UI stall, intervals
> 20 ms, interval and duration max; the same .npz/.json pair as
engine_probe.py (data/faz1/engine_mouse_<timestamp>), so
"engine_probe.py --reanalyze data/faz1/engine_*.npz" reads it too. The
session also stores the targets and time constants every block was
rendered with (RecordingRenderer), for "render_offline.py replay".

Window text is English and ASCII only (cv2.putText draws nothing else).
Keys are letters, digits and arrows only (Turkish Q keyboard: no AltGr keys,
no 'i'); see KEYS below or press h in the window.

Examples (Windows PowerShell, repository root, venv active):
  python tools\\mouse_theremin.py --list
  python -u tools\\mouse_theremin.py --output-device 15
  python -u tools\\mouse_theremin.py --output-device 15 --duration 600 --sim --autoplay full
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np

from theremin import desktop, notes
from theremin.audio import analysis
from theremin.audio import engine as engine_mod
from theremin.audio.engine import AudioEngine
from theremin.audio.record import RecordingRenderer
from theremin.audio.report import (
    DEFAULT_MAX_LOST,
    LONG_INTERVAL_MS,
    PERIOD_S,
    format_event_context,
    format_report,
    format_small_rises,
    save,
    verdicts,
)
from theremin.audio.stats import DEFAULT_SKIP_START_S, StatsCollector, count_blocks
from theremin.control import (
    ABX_PASS_MARK,
    ABX_TRIALS,
    ATTACK_TAUS_MS,
    CONTROL_HZ,
    GLIDE_TAUS_MS,
    NOISE_LEVELS,
    RELEASE_TAUS_MS,
    STALE_S,
    AbxRun,
    ControlLoop,
    MouseSource,
    Settings,
    Status,
    UiState,
)
from theremin.mapping import HandGate, PitchMap, VolumeMap

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO_ROOT / "data" / "faz1"
WINDOW = "Mouse theremin"
UI_HZ = 60.0
EDGE_PX = 8                    # fallback (no GetCursorPos): this close to the edge = outside
STATS_EVERY_S = 1.0

KEYS = [
    ("KEYS", "(h: hide)"),
    ("q / Esc", "quit: summary + save"),
    ("s", "camera simulation on/off"),
    ("v", "vibrato 6 Hz +-30 cent"),
    ("n", "noise 0 / 5 / 15 cent"),
    ("d u  <- ->", "glide tau down / up"),
    ("a / r", "attack / release tau"),
    ("p", "autoplay off/full/A-B"),
    ("1 / 2", "A / B = current glide"),
    ("x", "ABX test (blind)"),
    ("m", "marker"),
    ("right button", "held = hand lost"),
]
ABX_KEYS = [
    ("ABX KEYS", "(others locked)"),
    ("1", "X is A"),
    ("2", "X is B"),
    ("t", "play this trial again"),
    ("x", "abort ABX"),
    ("q / Esc", "quit"),
]
KEYS_W = 280                   # key list panel width
KEY_COL = 92                   # x of the description column in the panel

# cv2.waitKeyEx codes of the arrow keys: Windows (Win32 backend) and GTK.
ARROW_LEFT = (0x250000, 65361)
ARROW_RIGHT = (0x270000, 65363)


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--list", action="store_true", help="list output devices (WASAPI only when present) and exit")
    p.add_argument("--output-device", type=int, default=None, help="output device index from --list")
    p.add_argument("--duration", type=float, default=0.0,
                   help="stop by itself after this many seconds (0 = run until q; 600 for the 10-minute test)")
    p.add_argument("--sim", action="store_true", help="start with the camera simulation on")
    p.add_argument("--autoplay", choices=("off", "full", "ab"), default="off", help="start in this autoplay mode")
    p.add_argument("--width", type=int, default=None, help="image width in px (default: fits the work area, max 1280)")
    p.add_argument("--height", type=int, default=None, help="image height in px (default: fits the work area, max 640)")
    p.add_argument("--control-hz", type=float, default=CONTROL_HZ,
                   help=f"target updates per second without the simulation (default {CONTROL_HZ:g})")
    p.add_argument("--latency", default=engine_mod.DEFAULT_LATENCY,
                   help="suggested latency passed to PortAudio: low, high or seconds (default low)")
    p.add_argument("--seed", type=int, default=1, help="camera simulation seed")
    p.add_argument("--max-lost-blocks", type=float, default=DEFAULT_MAX_LOST,
                   help=f"mandatory criterion: lost blocks at most this (default {DEFAULT_MAX_LOST:g})")
    p.add_argument("--skip-start-s", type=float, default=DEFAULT_SKIP_START_S,
                   help=f"start-up left out of the block count, s (default {DEFAULT_SKIP_START_S:g})")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT, help="directory for the .npz / .json files")
    p.add_argument("--no-save", action="store_true", help="do not write the session files")
    args = p.parse_args(argv)
    if args.latency not in ("low", "high"):
        try:
            args.latency = float(args.latency)
        except ValueError:
            p.error("--latency must be low, high or a number of seconds")
    if args.duration < 0 or args.control_hz <= 0:
        p.error("--duration must be >= 0 and --control-hz positive")
    for name in ("width", "height"):
        v = getattr(args, name)
        if v is not None and v < 200:
            p.error(f"--{name} must be at least 200")
    return args


# --- Keys -------------------------------------------------------------------------

def step_choice(values: tuple[float, ...], current: float, step: int) -> float:
    """Next / previous value in the list, clamped at the ends."""
    k = min(range(len(values)), key=lambda i: abs(values[i] - current))
    return values[max(0, min(len(values) - 1, k + step))]


def cycle_choice(values: tuple[float, ...], current: float) -> float:
    k = min(range(len(values)), key=lambda i: abs(values[i] - current))
    return values[(k + 1) % len(values)]


def key_name(code: int) -> str | None:
    """'q', '1', 'left', 'right', 'esc' or None. Letters are case-insensitive (Caps Lock)."""
    if code < 0:
        return None
    if code in ARROW_LEFT:
        return "left"
    if code in ARROW_RIGHT:
        return "right"
    c = code & 0xFF if code < 0x10000 else -1
    if c == 27:
        return "esc"
    if 32 < c < 127:
        return chr(c).lower()
    return None


@dataclass
class App:
    """UI-side state: settings, ABX run, markers, messages. No OpenCV here."""

    settings: Settings
    rng: np.random.Generator
    help_visible: bool = True
    quit: bool = False
    abx: AbxRun | None = None
    abx_results: list[dict] = field(default_factory=list)
    markers: list[float] = field(default_factory=list)       # perf_counter times
    message: str = ""
    message_until: float = 0.0

    def say(self, text: str, now: float, seconds: float = 3.0) -> None:
        self.message, self.message_until = text, now + seconds

    def on_key(self, code: int, now: float, status: Status) -> None:
        k = key_name(code)
        if k is None:
            return
        if k in ("q", "esc"):
            self.quit = True
            return
        if self.abx is not None:
            self._abx_key(k, now, status)
            return
        s = self.settings
        if k == "s":
            s = replace(s, sim=not s.sim)
        elif k == "v":
            s = replace(s, vibrato=not s.vibrato)
        elif k == "n":
            s = replace(s, noise=(s.noise + 1) % len(NOISE_LEVELS))
        elif k in ("d", "left"):
            s = replace(s, glide_ms=step_choice(GLIDE_TAUS_MS, s.glide_ms, -1))
        elif k in ("u", "right"):
            s = replace(s, glide_ms=step_choice(GLIDE_TAUS_MS, s.glide_ms, +1))
        elif k == "a":
            s = replace(s, attack_ms=cycle_choice(ATTACK_TAUS_MS, s.attack_ms))
        elif k == "r":
            s = replace(s, release_ms=cycle_choice(RELEASE_TAUS_MS, s.release_ms))
        elif k == "p":
            nxt = {"mouse": "full", "full": "ab", "ab": "mouse"}.get(s.mode, "mouse")
            s = replace(s, mode=nxt, run=s.run + 1)
            self.say({"mouse": "Autoplay off: mouse", "full": "Autoplay: full scenario (loop)",
                      "ab": f"Autoplay: A/B, A = {s.tau_a_ms:g} ms, B = {s.tau_b_ms:g} ms"}[nxt], now)
        elif k == "1":
            s = replace(s, tau_a_ms=s.glide_ms, run=s.run + (s.mode == "ab"))
            self.say(f"A = {s.glide_ms:g} ms", now)
        elif k == "2":
            s = replace(s, tau_b_ms=s.glide_ms, run=s.run + (s.mode == "ab"))
            self.say(f"B = {s.glide_ms:g} ms", now)
        elif k == "x":
            if s.tau_a_ms == s.tau_b_ms:
                self.say("ABX needs A != B: set them with 1 and 2", now)
                return
            self.abx = AbxRun.new(s.tau_a_ms, s.tau_b_ms, self.rng)
            s = replace(s, mode="abx", abx_x=self.abx.current_x, run=s.run + 1)
            self.say(f"ABX started: {ABX_TRIALS} trials, A = {s.tau_a_ms:g} ms, B = {s.tau_b_ms:g} ms", now)
        elif k == "m":
            self.markers.append(now)
            self.say(f"Marker {len(self.markers)}", now)
        elif k == "h":
            self.help_visible = not self.help_visible
        else:
            return
        self.settings = s

    def _abx_key(self, k: str, now: float, status: Status) -> None:
        s, run = self.settings, self.abx
        if k == "x":
            self._end_abx(now, aborted=True)
        elif k == "t":
            self.settings = replace(s, run=s.run + 1)
            self.say(f"Trial {run.trial + 1}: again", now)
        elif k in ("1", "2"):
            heard_x = status.run == s.run and (status.pass_label == "X" or status.program_done)
            if not heard_x:
                self.say("Wait for X, then answer", now)
                return
            run.answer("A" if k == "1" else "B")
            if run.done:
                self._end_abx(now, aborted=False)
            else:
                self.settings = replace(s, abx_x=run.current_x, run=s.run + 1)
                self.say(f"Answer {run.trial} saved; trial {run.trial + 1} of {len(run.xs)}", now)
        else:
            self.say("ABX: keys locked (1, 2, t, x, q)", now)

    def _end_abx(self, now: float, aborted: bool) -> None:
        res = self.abx.result()
        res["aborted"] = aborted
        self.abx_results.append(res)
        self.abx = None
        self.settings = replace(self.settings, mode="mouse", run=self.settings.run + 1)
        if aborted:
            self.say(f"ABX aborted after {res['trials']} answers", now, 5.0)
        else:
            verdict = "DIFFERENCE HEARD" if res["distinguishable"] else "no difference shown"
            self.say(f"ABX {res['tau_a_ms']:g} vs {res['tau_b_ms']:g} ms: {res['correct']}/{res['trials']} "
                     f"right (p = {res['p_value']:.3f}): {verdict}", now, 15.0)


def format_abx(res: dict) -> str:
    if res["aborted"]:
        return (f"  ABX glide {res['tau_a_ms']:g} vs {res['tau_b_ms']:g} ms: aborted after "
                f"{res['trials']} answers ({res['correct']} right)")
    return (f"  ABX glide {res['tau_a_ms']:g} vs {res['tau_b_ms']:g} ms: {res['correct']}/{res['trials']} right, "
            f"p = {res['p_value']:.4f} by guessing; >= {ABX_PASS_MARK}/{ABX_TRIALS} needed: "
            f"{'distinguishable' if res['distinguishable'] else 'not distinguishable'}")


# --- Numbers shown next to the taus -----------------------------------------------------

def glide_numbers() -> dict[float, tuple[float, float, float]]:
    """Per glide tau: (6 Hz vibrato kept, 30 Hz steps left, zipper reduction dB).

    The first two are the one-pole formula 1 / sqrt(1 + (f/fc)^2),
    fc = 1 / (2 pi tau) (docs/kararlar.md, correction 2); the third is
    render_offline.py tau-table's measurement (theremin.audio.analysis).
    """
    return {tau: (analysis.predicted_ratio(6.0, tau / 1000), analysis.predicted_ratio(30.0, tau / 1000),
                  analysis.zipper_reduction_db(tau / 1000))
            for tau in GLIDE_TAUS_MS}


# --- Drawing -----------------------------------------------------------------------------

BG = (28, 28, 28)
DEAD = (52, 40, 40)
FONT = 0                       # cv2.FONT_HERSHEY_SIMPLEX
TEXT = (230, 230, 230)
DIM = (150, 150, 150)
WARN = (60, 170, 255)
GOOD = (120, 220, 120)
BAD = (80, 80, 255)
LINE_H = 18
INFO_W = 700                   # info panel width; the key list sits right of it


class Painter:
    """Draws the window image; the static part is drawn once per size."""

    def __init__(self, size: tuple[int, int], pitch_map: PitchMap, volume_map: VolumeMap) -> None:
        import cv2
        self.cv2 = cv2
        self.w, self.h = size
        self.pitch_map, self.volume_map = pitch_map, volume_map
        self.frame = np.empty((self.h, self.w, 3), np.uint8)
        self._bg: dict[tuple[bool, bool], np.ndarray] = {}

    def x_of(self, u_p: float) -> int:
        return int(round(u_p * (self.w - 1)))

    def y_of(self, u_v: float) -> int:
        return int(round((1.0 - u_v) * (self.h - 1)))

    def u_v_of_db(self, dbfs: float) -> float:
        vm = self.volume_map
        return vm.dead_zone + (1.0 - vm.dead_zone) * (dbfs - (vm.peak_dbfs - vm.range_db)) / vm.range_db

    def text(self, img, s: str, x: int, y: int, color=TEXT, scale: float = 0.45, thick: int = 1) -> None:
        self.cv2.putText(img, s, (x, y), FONT, scale, color, thick, self.cv2.LINE_AA)

    def _panel(self, img, x: int, y: int, w: int, h: int) -> None:
        roi = img[y:y + h, x:x + w]
        roi //= 3

    def background(self, help_visible: bool, abx: bool) -> np.ndarray:
        key = (help_visible, abx)
        if key in self._bg:
            return self._bg[key]
        cv2 = self.cv2
        img = np.empty((self.h, self.w, 3), np.uint8)
        img[:] = BG
        dz = self.y_of(self.volume_map.dead_zone)
        img[dz:] = DEAD
        vm = self.volume_map
        for dbfs in np.arange(vm.peak_dbfs - vm.range_db, vm.peak_dbfs + 1e-9, 10.0):
            y = self.y_of(self.u_v_of_db(dbfs))
            cv2.line(img, (0, y), (self.w - 1, y), (55, 55, 55), 1)
            self.text(img, f"{dbfs:.0f} dBFS", self.w - 62, max(y - 3, 10), DIM, 0.35)
        for ln in notes.note_lines(self.pitch_map):
            x = self.x_of(ln.u)
            if ln.is_c:
                cv2.line(img, (x, 0), (x, self.h - 1), (140, 140, 140), 2)
            elif ln.natural:
                cv2.line(img, (x, 0), (x, self.h - 1), (90, 90, 90), 1)
            else:
                cv2.line(img, (x, 0), (x, self.h - 1), (48, 48, 48), 1)
            if ln.natural:
                # labels inside the dead-zone band at the bottom
                tx = min(max(x - 9, 2), self.w - 26)
                self.text(img, ln.label, tx, self.h - 4, TEXT if ln.is_c else DIM, 0.4)
        self._panel(img, 0, 0, min(INFO_W, self.w), 11 * LINE_H + 10)
        if help_visible:
            lines = ABX_KEYS if abx else KEYS
            x0 = self.w - KEYS_W
            self._panel(img, x0, 0, KEYS_W, len(lines) * LINE_H + 10)
            for k, (name, desc) in enumerate(lines):
                y = 16 + k * LINE_H
                self.text(img, name, x0 + 8, y, TEXT, 0.42)
                self.text(img, desc, x0 + KEY_COL, y, TEXT if k == 0 else DIM, 0.42)
        self._bg[key] = img
        return img

    def draw(self, view: "View") -> np.ndarray:
        cv2 = self.cv2
        img = self.frame
        np.copyto(img, self.background(view.help_visible, view.abx_banner is not None))
        # rendered pitch (what is sounding) as a vertical marker, level as a bar
        if view.amp_dbfs > -90.0:
            u = (view.log2f_render - math.log2(self.pitch_map.f_min)) / self.pitch_map.octaves
            if 0.0 <= u <= 1.0:
                x = self.x_of(u)
                cv2.line(img, (x, 11 * LINE_H + 12), (x, self.h - 1), (0, 200, 255), 1)
        if view.cursor is not None:
            cx, cy = view.cursor
            cv2.drawMarker(img, (cx, cy), (0, 255, 255), cv2.MARKER_CROSS, 24, 1)
        if view.event is not None:
            cv2.circle(img, view.event, 7, (255, 160, 0), 1, cv2.LINE_AA)
        for k, (s, color) in enumerate(view.lines):
            self.text(img, s, 8, 18 + k * LINE_H, color)
        if view.message:
            self.text(img, view.message, 8, 11 * LINE_H + 30, WARN, 0.5)
        if view.abx_banner is not None:
            cv2.rectangle(img, (self.w // 2 - 230, self.h // 2 - 50), (self.w // 2 + 230, self.h // 2 + 40),
                          (40, 0, 80), -1)
            self.text(img, "ABX", self.w // 2 - 40, self.h // 2 - 8, (255, 255, 255), 1.3, 3)
            self.text(img, view.abx_banner, self.w // 2 - 220, self.h // 2 + 28, (255, 255, 255), 0.5)
        return img


@dataclass
class View:
    lines: list[tuple[str, tuple[int, int, int]]]
    log2f_render: float = 0.0
    amp_dbfs: float = -120.0
    cursor: tuple[int, int] | None = None
    event: tuple[int, int] | None = None
    message: str = ""
    help_visible: bool = True
    abx_banner: str | None = None


def dbfs(gain: float) -> float:
    return 20.0 * math.log10(gain) if gain > 1e-6 else -120.0


@dataclass
class Live:
    """Counters the UI refreshes once per second."""

    lost: float = 0.0
    long_intervals: int = 0
    callbacks: int = 0
    ui_fps: float = 0.0
    ui_max_gap_ms: float = 0.0
    next_t: float = 0.0


def info_lines(app: App, st: Status, render_log2f: float, render_amp: float, live: Live,
               elapsed: float, duration: float, gnum: dict, max_lost: float, n_stalls: int,
               mapping_ok: bool, offset: tuple[float, float] | None = None
               ) -> list[tuple[str, tuple[int, int, int]]]:
    s = app.settings
    name, cents = notes.nearest(render_log2f)
    target_hz = 2.0 ** st.params.log2f
    hand_txt = {"none": "not seen yet", "present": "present", "hold": "lost, held",
                "release": "lost, released"}.get(st.gate, st.gate)
    glide, attack, release = st.taus_ms
    k6, k30, zip_db = gnum.get(glide, (analysis.predicted_ratio(6, glide / 1000),
                                       analysis.predicted_ratio(30, glide / 1000), float("nan")))
    cents_noise, db_noise = NOISE_LEVELS[s.noise]
    if s.mode == "abx":
        # Blind test: nothing on screen may tell which tau is playing.
        glide_line = "Glide: hidden during ABX"
        ab_line = f"A / B: hidden during ABX   markers {len(app.markers)}"
    else:
        glide_line = (f"Glide {glide:g} ms: vibrato 6 Hz kept {k6:.0%}, 30 Hz steps left {k30:.0%}, "
                      f"zipper -{zip_db:.1f} dB")
        ab_line = f"A = {s.tau_a_ms:g} ms   B = {s.tau_b_ms:g} ms   markers {len(app.markers)}"
    if s.mode == "mouse":
        play = "mouse" + ("" if mapping_ok else " (edge-band fallback: no GetCursorPos)")
    elif s.mode == "full":
        play = f"autoplay full scenario, pass {st.pass_no}"
    elif s.mode == "ab":
        play = f"autoplay A/B, pass {st.pass_no} = {st.pass_label}"
    else:
        play = f"ABX trial {app.abx.trial + 1 if app.abx else '-'}"
    seg = f"  [{st.segment}]" if st.segment and s.mode in ("full", "ab") else ""
    lost_color = GOOD if live.lost <= max_lost else BAD
    left = f" / {duration:.0f}" if duration > 0 else ""
    return [
        (f"Hand: {hand_txt} ({st.reason})", TEXT if st.gate == "present" else WARN),
        (f"Note {name} {cents:+.0f} c   {2.0 ** render_log2f:7.1f} Hz (target {target_hz:7.1f} Hz)", TEXT),
        (f"Level {dbfs(render_amp):6.1f} dBFS (target {dbfs(st.params.amp):6.1f})", TEXT),
        (glide_line, TEXT),
        (f"Attack {attack:g} ms  Release {release:g} ms (snap below 5% after {release * math.log(20):.0f} ms)",
         TEXT),
        (f"Camera sim: {'ON' if st.sim else 'off'}  noise {cents_noise:g} c / {db_noise:g} dB  "
         f"vibrato {'on' if s.vibrato else 'off'}", TEXT),
        (f"Play: {play}{seg}"[:80], TEXT),
        (ab_line, TEXT),
        (f"Time {elapsed:6.1f}{left} s   LOST {live.lost:5.1f} blk (limit {max_lost:g})   "
         f"> {LONG_INTERVAL_MS:g} ms: {live.long_intervals}", lost_color),
        (f"Callbacks {live.callbacks}   UI {live.ui_fps:4.1f} fps, max gap {live.ui_max_gap_ms:.0f} ms, "
         f"stalls {n_stalls}   pointer offset "
         + ("-" if offset is None else f"{offset[0]:+.0f},{offset[1]:+.0f} px"), DIM),
    ]


# --- Window (OpenCV) ---------------------------------------------------------------------

class Window:
    """The OpenCV window; FakeWindow in the tests replaces it."""

    def __init__(self, name: str, size: tuple[int, int], area) -> None:
        import cv2
        self.cv2 = cv2
        self.name = name
        cv2.namedWindow(name, cv2.WINDOW_AUTOSIZE)
        if area is not None:
            cv2.moveWindow(name, area[0] + 8, area[1] + 8)
        cv2.imshow(name, np.full((size[1], size[0], 3), BG, np.uint8))
        self.event_pos: tuple[int, int] | None = None
        self.event_right = False
        cv2.setMouseCallback(name, self._on_mouse)

    def _on_mouse(self, event, x, y, flags, _param) -> None:
        cv2 = self.cv2
        self.event_pos = (x, y)
        if event == cv2.EVENT_RBUTTONDOWN:
            self.event_right = True
        elif event == cv2.EVENT_RBUTTONUP:
            self.event_right = False
        else:
            self.event_right = bool(flags & cv2.EVENT_FLAG_RBUTTON)

    def rect(self) -> tuple[int, int, int, int] | None:
        try:
            x, y, w, h = self.cv2.getWindowImageRect(self.name)
        except Exception:
            return None
        return (x, y, w, h) if w > 0 and h > 0 else None

    def show(self, img: np.ndarray) -> None:
        self.cv2.imshow(self.name, img)

    def wait_key(self, ms: int) -> int:
        return self.cv2.waitKeyEx(ms)

    def closed(self) -> bool:
        try:
            return self.cv2.getWindowProperty(self.name, self.cv2.WND_PROP_VISIBLE) < 1
        except Exception:
            return True

    def close(self) -> None:
        self.cv2.destroyAllWindows()


# --- Session -----------------------------------------------------------------------------

@dataclass
class Session:
    """Everything a run produces; filled by run_ui, written by finish()."""

    ui_ticks: list[float] = field(default_factory=list)
    stalls: list[tuple[float, float]] = field(default_factory=list)   # (start, length), perf_counter
    pointer_offsets: list[tuple[int, int]] = field(default_factory=list)   # computed - OpenCV event, px
    t_start: float = 0.0
    t_end: float = 0.0


def pointer_offset(offsets: list[tuple[int, int]], last: int = 50) -> tuple[float, float] | None:
    """Median (dx, dy) of the last pointer checks; ~0 when the mapping is right.

    A moving pointer gives offsets of a few px (the event is up to one UI
    frame older than GetCursorPos); the median over many events is the
    systematic part.
    """
    if not offsets:
        return None
    d = np.asarray(offsets[-last:], dtype=np.float64)
    return float(np.median(d[:, 0])), float(np.median(d[:, 1]))


def run_ui(app: App, control: ControlLoop, collector: StatsCollector, window, painter: Painter,
           mouse: MouseSource, size: tuple[int, int], duration: float, max_lost: float,
           clock=time.perf_counter, cursor=desktop.cursor_pos) -> Session:
    """The UI loop: until q / Esc / window closed / duration elapsed."""
    sess = Session(t_start=clock())
    live = Live(next_t=sess.t_start + STATS_EVERY_S)
    gnum = glide_numbers()
    mapping_ok = cursor() is not None
    w, h = size
    period = 1.0 / UI_HZ
    next_frame = sess.t_start
    prev_tick = None
    frames_since = 0
    gaps_since = 0.0
    engine = control.engine
    last_ev = None
    while not app.quit:
        now = clock()
        if prev_tick is not None:
            gap = now - prev_tick
            gaps_since = max(gaps_since, gap)
            if gap > STALE_S:
                sess.stalls.append((prev_tick, gap))
        prev_tick = now
        sess.ui_ticks.append(now)
        frames_since += 1
        rect = window.rect()
        ev = window.event_pos
        ev_hand = None
        if ev is not None and EDGE_PX <= ev[0] < w - EDGE_PX and EDGE_PX <= ev[1] < h - EDGE_PX:
            ev_hand = ((ev[0] + 0.5) / w, 1.0 - (ev[1] + 0.5) / h)
        mouse.ui = UiState(now, rect, ev_hand, window.event_right)
        control.settings = app.settings

        if now >= live.next_t:
            t, _, _, i = collector.arrays()
            live.callbacks = int(t.size)
            if t.size > 2:
                live.lost = count_blocks(t, PERIOD_S).lost
                live.long_intervals = int(np.count_nonzero(i * 1000.0 > LONG_INTERVAL_MS))
            live.ui_fps = frames_since / (now - live.next_t + STATS_EVERY_S)
            live.ui_max_gap_ms = gaps_since * 1000.0
            frames_since, gaps_since = 0, 0.0
            live.next_t = now + STATS_EVERY_S

        st = control.status
        pos = cursor()
        cross = None
        if pos is not None and rect is not None:
            cross = (int((pos[0] - rect[0]) * w / rect[2]), int((pos[1] - rect[1]) * h / rect[3]))
            if ev is not None and ev != last_ev:
                # Pointer check (ear test T1): OpenCV's event position vs the
                # one computed from GetCursorPos and the window rectangle.
                sess.pointer_offsets.append((cross[0] - ev[0], cross[1] - ev[1]))
        last_ev = ev
        elapsed = now - sess.t_start
        r = engine.renderer
        view = View(
            lines=info_lines(app, st, r.log2f, r.amp, live, elapsed, duration, gnum, max_lost,
                             len(sess.stalls), mapping_ok, pointer_offset(sess.pointer_offsets)),
            log2f_render=r.log2f, amp_dbfs=dbfs(r.amp), cursor=cross, event=ev,
            message=app.message if now < app.message_until else "",
            help_visible=app.help_visible,
            abx_banner=(f"trial {app.abx.trial + 1}/{len(app.abx.xs)}: now playing "
                        f"{st.pass_label or '-'}; then 1 = X is A, 2 = X is B"
                        if app.abx is not None else None),
        )
        window.show(painter.draw(view))
        next_frame += period
        if next_frame < now:
            next_frame = now
        key = window.wait_key(max(1, int((next_frame - clock()) * 1000)))
        if key >= 0:
            app.on_key(key, clock(), control.status)
            control.settings = app.settings
        if window.closed() or (duration > 0 and clock() - sess.t_start >= duration):
            app.quit = True
    sess.t_end = clock()
    return sess


def session_files(sess: Session, app: App, control: ControlLoop, origin: float) -> tuple[dict, dict]:
    """(extra arrays, extra JSON) for report.save; times relative to the first callback."""
    rel = lambda x: np.asarray(x, dtype=np.float64) - origin          # noqa: E731
    log = control.log
    params = np.asarray(log.params, dtype=np.float64).reshape(-1, 4)
    blocks = log.block_rows()
    taus = np.asarray(log.taus, dtype=np.float64).reshape(-1, 4)
    stalls = np.asarray(sess.stalls, dtype=np.float64).reshape(-1, 2)
    arrays = {
        "ui_t_s": rel(sess.ui_ticks),
        "ui_stalls": np.column_stack([stalls[:, 0] - origin, stalls[:, 1]]) if stalls.size else np.empty((0, 2)),
        "marker_t_s": rel(app.markers),
        "control_t_s": params[:, 0] - origin,
        "control_log2f": params[:, 1],
        "control_amp": params[:, 2],
        "control_snap_id": params[:, 3].astype(np.int64),
        "taus_t_s": taus[:, 0] - origin,
        "taus_s": taus[:, 1:],
        "block_t_s": blocks[:, 0] - origin,
        "block_log2f": blocks[:, 1],
        "block_amp": blocks[:, 2],
        "block_snap_id": blocks[:, 3].astype(np.int64),
        "block_taus_s": blocks[:, 4:7],
    }
    doc = {
        "mouse": {
            "notes": [(round(t - origin, 4), s) for t, s in log.notes],
            "markers_t_s": [round(t - origin, 3) for t in app.markers],
            "ui_stalls": [(round(t - origin, 3), round(g, 4)) for t, g in sess.stalls],
            "abx": app.abx_results,
            "final_settings": asdict(app.settings),
            "pointer_offset_px": pointer_offset(sess.pointer_offsets, last=len(sess.pointer_offsets)),
            "blocks_recorded": int(len(blocks)),
            "block_record_lost": log.blocks_lost,
        }
    }
    return arrays, doc


def list_devices(sd) -> None:
    apis = sd.query_hostapis()
    wasapi = [i for i, a in enumerate(apis) if a["name"] == engine_mod.WASAPI_NAME]
    print("Output devices" + (" (Windows WASAPI):" if wasapi else ":"))
    for i, dev in enumerate(sd.query_devices()):
        if dev["max_output_channels"] < 1 or (wasapi and dev["hostapi"] not in wasapi):
            continue
        print(f"  [{i:2d}] {dev['name']}  out={dev['max_output_channels']}  "
              f"default rate={dev['default_samplerate']:.0f} Hz  ({apis[dev['hostapi']]['name']})")


def closing_report(app: App, sess: Session, collector: StatsCollector, engine: AudioEngine,
                   info: dict, args) -> tuple[str, object]:
    summary = collector.summary(PERIOD_S, args.skip_start_s)
    t = collector.arrays()[0]
    origin = collector.origin if collector.origin is not None else sess.t_start
    markers = np.asarray(app.markers, dtype=np.float64) - origin
    stalls = np.asarray(sess.stalls, dtype=np.float64).reshape(-1, 2)
    stalls_rel = np.column_stack([stalls[:, 0] - origin, stalls[:, 1]]) if stalls.size else np.empty((0, 2))
    parts = [format_report("mouse", summary, engine.counters(), info, args.max_lost_blocks)]
    for extra in (format_small_rises(summary, t, PERIOD_S, args.skip_start_s),
                  format_event_context(summary.events, markers, stalls_rel)):
        if extra:
            parts.append(extra)
    ticks = np.diff(np.asarray(sess.ui_ticks))
    if ticks.size:
        parts.append(f"  UI loop: {ticks.size + 1} ticks, interval p50 {np.percentile(ticks, 50) * 1000:.1f} ms, "
                     f"max {ticks.max() * 1000:.0f} ms; stalls > {STALE_S * 1000:.0f} ms: {len(sess.stalls)}"
                     + (" at t = " + ", ".join(f"{a:.1f} s ({b * 1000:.0f} ms)" for a, b in stalls_rel[:10])
                        if len(stalls_rel) else ""))
    off = pointer_offset(sess.pointer_offsets, last=len(sess.pointer_offsets))
    if off is not None:
        parts.append(f"  pointer check: median offset {off[0]:+.1f}, {off[1]:+.1f} px over "
                     f"{len(sess.pointer_offsets)} mouse events (GetCursorPos vs OpenCV; ~0 = mapping right)")
    if len(markers):
        parts.append("  markers: " + ", ".join(f"{k + 1}: {m:.1f} s" for k, m in enumerate(markers)))
    for res in app.abx_results:
        parts.append(format_abx(res))
    passed = verdicts(summary, args.max_lost_blocks)["mandatory_lost_blocks"]
    parts.append(f"  Phase 1 C criterion (lost blocks <= {args.max_lost_blocks:g}): {'PASS' if passed else 'FAIL'}"
                 + ("" if passed else " -> plan section 6 trigger: separate audio process (owner decides)"))
    return "\n".join(parts), summary


def main(argv=None) -> int:
    args = parse_args(argv)
    sd = engine_mod.import_sounddevice()
    if args.list:
        list_devices(sd)
        return 0
    dev = sd.query_devices(args.output_device, "output")
    api = engine_mod.hostapi_name(sd, args.output_device)
    print(f"Python {sys.version.split()[0]}, sounddevice {sd.__version__}, {sd.get_portaudio_version()[1]}")
    print(f"Output: [{args.output_device}] {dev['name']} ({api}), {dev['max_output_channels']} ch, "
          f"48000 Hz, block 256, latency {args.latency}")
    if sys.platform == "win32" and api != engine_mod.WASAPI_NAME:
        print(f"WARNING: the device is not a {engine_mod.WASAPI_NAME} device; pick one from --list")

    area = desktop.work_area()
    w0, h0 = desktop.default_window_size(area)
    size = (args.width or w0, args.height or h0)
    print(f"Work area {area if area else 'unknown (not Windows)'} -> window image {size[0]} x {size[1]}")
    if desktop.cursor_pos() is None:
        print("Pointer position from the OS is not available: falling back to OpenCV mouse events "
              f"(the outer {EDGE_PX} px of the window count as outside).")

    pitch_map, volume_map = PitchMap(), VolumeMap()
    gate = HandGate(pitch_map, volume_map)
    renderer = RecordingRenderer(initial_log2f=pitch_map.log2f(0.0))
    engine = AudioEngine(device=args.output_device, renderer=renderer, latency=args.latency)
    collector = StatsCollector(engine.ring)
    mode = {"off": "mouse", "full": "full", "ab": "ab"}[args.autoplay]
    settings = Settings(sim=args.sim, mode=mode, seed=args.seed)
    mouse = MouseSource()
    control = ControlLoop(engine, gate, mouse, settings, args.control_hz)
    app = App(settings, np.random.default_rng())
    stamp = time.strftime("%Y%m%d-%H%M%S")

    with desktop.timer_resolution_1ms() as timer:
        print(f"Timer resolution: timeBeginPeriod(1) -> {timer}")
        collector.start()
        try:
            engine.start()
        except BaseException:
            collector.stop()
            raise
        latency = engine.stream_latency
        switch_ms = sys.getswitchinterval() * 1000
        print(f"Running: stream.latency {None if latency is None else round(latency * 1000, 2)} ms, "
              f"switchinterval {switch_ms:g} ms. Quit with q or Esc in the window.", flush=True)
        window = None
        sess = None
        try:
            window = Window(WINDOW, size, area)
            painter = Painter(size, pitch_map, volume_map)
            control.start()
            sess = run_ui(app, control, collector, window, painter, mouse, size, args.duration,
                          args.max_lost_blocks)
        except KeyboardInterrupt:
            print("Ctrl+C: stopping", flush=True)
        finally:
            control.stop()
            now = time.perf_counter()
            sess = sess or Session(t_start=collector.origin or now, t_end=now)
            stop_reached = engine.stop()
            control.drain_record()          # the release blocks
            collector.stop()
            if window is not None:
                window.close()

    info = {
        "load": "mouse UI (interactive)",
        "duration_s": round(sess.t_end - sess.t_start, 3),
        "device": args.output_device,
        "latency_arg": args.latency,
        "stream_latency_ms": None if latency is None else round(latency * 1000, 2),
        "switch_interval_ms": switch_ms,
        "control_hz": args.control_hz,
        "window": list(size),
        "work_area": list(area) if area else None,
        "timer_resolution": timer,
        "renderer_initial_log2f": pitch_map.log2f(0.0),
        "stop_reached": stop_reached,
    }
    text, summary = closing_report(app, sess, collector, engine, info, args)
    print(text, flush=True)
    if not args.no_save:
        origin = collector.origin if collector.origin is not None else sess.t_start
        arrays, doc = session_files(sess, app, control, origin)
        base = save(args.out, "mouse", stamp, collector, summary, engine.counters(), info,
                    args.max_lost_blocks, arrays, doc)
        print(f"  raw data: {base}.npz / .json", flush=True)
    return 0 if verdicts(summary, args.max_lost_blocks)["mandatory_lost_blocks"] else 1


if __name__ == "__main__":
    sys.exit(main())
