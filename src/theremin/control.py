"""Control thread of the mouse theremin (Phase 1 C): hand -> targets -> engine.

Threads (docs/plan-faz0-faz1.md, section 3.10):

  UI thread        draws the window, reads the keys; publishes a UiState
                   (tick time, window rectangle, fallback mouse position) and
                   a Settings tuple, each by one reference assignment.
  control thread   this module. Every tick: hand from the mouse or from the
                   autoplay program -> CameraSim (optional) -> HandGate ->
                   engine.set_params(); taus go to the renderer with
                   Renderer.set_taus() (outside the callback, as A designed
                   it). Publishes a Status tuple for the UI.
  audio thread     AudioEngine.callback (Phase 1 B), unchanged.

Rates: with the camera simulation on, the control thread wakes at the
simulated frame times (~30 Hz, the Phase 0 DSHOW interval model), so the
targets change exactly when the simulated camera delivers a frame. Without
it, at control_hz (100 Hz, decided 2026-10-19: mouse steps stay below what
the 15 ms glide smooths, and one update costs tens of microseconds of GIL).

UI stall = hand lost (decided 2026-10-19): when the UI thread has not ticked
for stale_s (100 ms), e.g. while Windows runs its modal loop for a window
drag, the mouse counts as "no hand", so HandGate holds 100 ms and then
releases, as it will when the camera stops delivering in Phase 2. Autoplay
does not depend on the UI and keeps playing.

Autoplay programs are lists of passes over a scripted scenario. Every pass
runs its own CameraSim from the pass start with the same seed, so frame
times and noise are identical in every pass; between passes the hand is
gone for GAP_S. An A/B or ABX pass sets the glide tau for its duration (the
change happens in the silent gap).

Recording: every published Params and every tau change is logged with its
perf_counter time (what the control side did, and when). What each block was
rendered with comes from the renderer itself when it is a RecordingRenderer
(theremin.audio.record): the control thread drains that record every tick,
and tools/render_offline.py replay re-renders the session from it exactly.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field, replace
from typing import Callable

import numpy as np

from theremin import desktop, sim
from theremin.mapping import HandGate, Params
from theremin.sim import CameraSim, Hand, Segment, SimConfig

STALE_S = 0.100
CONTROL_HZ = 100.0
GAP_S = 0.5

# Choices for the keys (docs/kararlar.md, 2026-10-19 Phase 1 C decisions).
GLIDE_TAUS_MS = (5.0, 10.0, 15.0, 20.0, 30.0, 50.0)
ATTACK_TAUS_MS = (5.0, 10.0, 20.0)
RELEASE_TAUS_MS = (20.0, 40.0, 80.0)
# (pitch noise cents, volume noise dB): off, the default placeholder,
# the pessimistic pitch noise (docs/kararlar.md, Phase 1 decisions).
NOISE_LEVELS = ((0.0, 0.0), (5.0, 0.4), (sim.PESSIMISTIC_PITCH_NOISE_CENTS, 0.4))

MODES = ("mouse", "full", "ab", "abx")


@dataclass(frozen=True)
class Settings:
    """Everything the keys change. Immutable: the UI publishes a new one."""

    glide_ms: float = 15.0
    attack_ms: float = 10.0
    release_ms: float = 40.0
    sim: bool = False
    vibrato: bool = False
    noise: int = 1                  # index into NOISE_LEVELS
    mode: str = "mouse"             # one of MODES
    tau_a_ms: float = 15.0
    tau_b_ms: float = 10.0
    abx_x: str = "A"                # the hidden X of the current ABX trial
    run: int = 0                    # bumped by the UI to (re)start a program
    seed: int = 1

    def sim_config(self, vibrato: bool | None = None) -> SimConfig:
        cents, db = NOISE_LEVELS[self.noise]
        return SimConfig(pitch_noise_cents=cents, volume_noise_db=db,
                         vibrato=self.vibrato if vibrato is None else vibrato, seed=self.seed)


@dataclass(frozen=True)
class UiState:
    """Published by the UI thread at every tick."""

    t: float                                        # perf_counter of the tick
    rect: tuple[int, int, int, int] | None = None   # image area on screen: x, y, w, h
    event_hand: Hand = None                         # fallback: last OpenCV mouse event as (u_p, u_v), None if in the edge band
    event_right: bool = False                       # fallback: right button from OpenCV events


def rect_to_hand(pos: tuple[int, int], rect: tuple[int, int, int, int]) -> Hand:
    """Screen position -> (u_p, u_v) inside the image area, None outside.

    x left -> right = u_p 0 -> 1 (low -> high pitch); y bottom -> top =
    u_v 0 -> 1 (silent -> loud). Pixel centres, so the bottom row is
    u_v = 0.5 / h, inside the dead zone.
    """
    px, py = pos
    x, y, w, h = rect
    if w <= 0 or h <= 0 or not (x <= px < x + w and y <= py < y + h):
        return None
    return (px - x + 0.5) / w, 1.0 - (py - y + 0.5) / h


class MouseSource:
    """Mouse as the hand: pointer position from the OS when available,
    else the last OpenCV mouse event."""

    def __init__(
        self,
        cursor: Callable[[], tuple[int, int] | None] = desktop.cursor_pos,
        right_button: Callable[[], bool | None] = desktop.right_button_down,
        stale_s: float = STALE_S,
    ) -> None:
        self.cursor = cursor
        self.right_button = right_button
        self.stale_s = stale_s
        self.ui: UiState | None = None      # written by the UI thread

    def read(self, now: float) -> tuple[Hand, str]:
        """(hand, reason); reason is shown on screen."""
        ui = self.ui
        if ui is None:
            return None, "no window yet"
        if now - ui.t > self.stale_s:
            return None, "UI stalled"
        right = self.right_button()
        if right is None:
            right = ui.event_right
        if right:
            return None, "right button"
        pos = self.cursor()
        if pos is not None and ui.rect is not None:
            hand = rect_to_hand(pos, ui.rect)
        else:
            hand = ui.event_hand
        return hand, ("mouse" if hand is not None else "outside")


@dataclass(frozen=True)
class Pass:
    segments: list[Segment]
    label: str                       # "full", "A", "B", "X"
    glide_ms: float | None = None    # None: the glide tau of the settings
    vibrato: bool | None = None      # None: the vibrato of the settings

    @property
    def duration(self) -> float:
        return self.segments[-1].end + GAP_S


def program_for(settings: Settings, pitch_map=None, hold_s: float = 0.100) -> tuple[list[Pass], bool]:
    """(passes, loop) of an autoplay mode; ([], False) for the mouse."""
    mode = settings.mode
    if mode == "full":
        segs = sim.default_scenario(settings.sim_config(), hold_s=hold_s)
        return [Pass(segs, "full")], True
    probe = sim.tau_probe_scenario(pitch_map)
    a = Pass(probe, "A", settings.tau_a_ms, vibrato=False)
    b = Pass(probe, "B", settings.tau_b_ms, vibrato=False)
    if mode == "ab":
        return [a, b], True
    if mode == "abx":
        x = a if settings.abx_x == "A" else b
        return [a, b, replace(x, label="X")], False
    return [], False


@dataclass(frozen=True)
class Status:
    """Published by the control thread for the UI."""

    t: float = 0.0
    params: Params = Params(0.0, 0.0, 0)
    reason: str = "starting"         # mouse, outside, UI stalled, right button, autoplay, done
    gate: str = "none"               # HandGate.state
    sim: bool = False                # camera simulation active
    run: int = 0                     # the program run this status belongs to
    pass_no: int = 0                 # passes started in this run (1-based)
    pass_label: str = ""
    segment: str = ""
    program_done: bool = False
    taus_ms: tuple[float, float, float] = (15.0, 10.0, 40.0)


@dataclass
class ControlLog:
    """Filled by the control thread, read after it has stopped."""

    params: list[tuple[float, float, float, int]] = field(default_factory=list)   # t, log2f, amp, snap_id
    taus: list[tuple[float, float, float, float]] = field(default_factory=list)   # t, glide, attack, release (s)
    notes: list[tuple[float, str]] = field(default_factory=list)                  # t, what changed
    blocks: list[np.ndarray] = field(default_factory=list)      # chunks of the renderer's block record
    blocks_lost: int = 0                                         # record entries overwritten before read

    def block_rows(self) -> np.ndarray:
        """The drained block record as one (n, 7) array (theremin.audio.record.COLUMNS)."""
        return np.concatenate(self.blocks) if self.blocks else np.empty((0, 7))


class ControlLoop:
    def __init__(
        self,
        engine,
        gate: HandGate,
        mouse: MouseSource,
        settings: Settings = Settings(),
        control_hz: float = CONTROL_HZ,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.engine = engine
        self.gate = gate
        self.mouse = mouse
        self.settings = settings            # written by the UI thread
        self.period = 1.0 / control_hz
        self.clock = clock
        self.status = Status()               # read by the UI thread
        self.log = ControlLog()
        self._record = getattr(engine.renderer, "record", None)   # RecordingRenderer, else None
        self._record_next = 0

        self._applied: Settings | None = None
        self._taus: tuple[float, float, float] | None = None
        self._last_params: Params | None = None
        self._next_tick = 0.0
        # camera simulation (mouse mode)
        self._cam: CameraSim | None = None
        self._cam_origin = 0.0
        # autoplay program
        self._passes: list[Pass] = []
        self._loop = False
        self._run_start = 0.0
        self._pass_index = -1                # index into _passes
        self._pass_count = 0                 # passes started in this run
        self._pass_start = 0.0
        self._pass_source = None
        self._done = False

        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # --- thread -----------------------------------------------------------------

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="control", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
            self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            wake = self.step(self.clock())
            self.drain_record()
            # time.sleep is high-resolution on Windows since Python 3.11; short
            # slices keep stop() responsive.
            while not self._stop.is_set():
                left = wake - self.clock()
                if left <= 0:
                    break
                time.sleep(min(left, 0.010))

    def drain_record(self) -> None:
        """Move new entries of the renderer's block record into the log.

        Control thread while it runs; once more by the owner after the engine
        has stopped (the release blocks).
        """
        if self._record is None:
            return
        rows, self._record_next, lost = self._record.read(self._record_next)
        self.log.blocks_lost += lost
        if len(rows):
            self.log.blocks.append(rows)

    # --- one tick -----------------------------------------------------------------

    def step(self, now: float) -> float:
        """Run one control tick at time now; returns when the next one is due."""
        s = self.settings
        if s is not self._applied:
            self._apply(s, now)
        if self._passes:
            wake, reason = self._program_tick(now)
        elif s.sim:
            wake, reason = self._sim_tick(now)
        else:
            hand, reason = self.mouse.read(now)
            self._publish(now, self.gate.update(now, *(hand or (None, None))))
            wake = self._grid(now)
        self._set_status(now, reason)
        return wake

    def _grid(self, now: float) -> float:
        self._next_tick += self.period
        if self._next_tick <= now - self.period:     # fell behind (stall): resync
            self._next_tick = now + self.period
        return self._next_tick

    def _sim_tick(self, now: float) -> tuple[float, str]:
        """Mouse through the camera simulation: one gate update per simulated frame."""
        hand, reason = self.mouse.read(now)
        cam, origin = self._cam, self._cam_origin
        while origin + cam.next_frame_t <= now:
            frame_t = cam.next_frame_t
            _, seen = cam.poll(frame_t, hand)
            self._publish(now, self.gate.update(origin + frame_t, *(seen or (None, None))))
        return origin + cam.next_frame_t, reason

    def _program_tick(self, now: float) -> tuple[float, str]:
        self._advance(now)
        if self._done:
            self._publish(now, self.gate.update(now, None, None))
            self._apply_taus(self._settings_taus(self.settings), now)
            return self._grid(now), "done"
        p = self._passes[self._pass_index]
        cam, origin = self._cam, self._pass_start
        while origin + cam.next_frame_t <= now:
            frame_t = cam.next_frame_t
            _, seen = cam.poll(frame_t, self._pass_source(frame_t))
            self._publish(now, self.gate.update(origin + frame_t, *(seen or (None, None))))
        return min(origin + cam.next_frame_t, origin + p.duration), "autoplay"

    def _advance(self, now: float) -> None:
        """Begin every pass whose start has come (a stall skips passes); end a
        non-looping run after its last pass."""
        while not self._done:
            if self._pass_index < 0:
                start = self._run_start
            else:
                start = self._pass_start + self._passes[self._pass_index].duration
                if now < start:
                    return
            nxt = self._pass_index + 1
            if nxt >= len(self._passes):
                if not self._loop:
                    self._done = True
                    self.log.notes.append((start, "program done"))
                    return
                nxt = 0
            self._begin_pass(nxt, start)

    def _begin_pass(self, index: int, start: float) -> None:
        p = self._passes[index]
        s = self.settings
        self._pass_index = index
        self._pass_count += 1
        self._pass_start = start
        self._pass_source = sim.scenario_source(p.segments)
        self._cam = CameraSim(s.sim_config(p.vibrato), self.gate.pitch_map, self.gate.volume_map)
        glide = p.glide_ms if p.glide_ms is not None else s.glide_ms
        self._apply_taus((glide / 1000.0, s.attack_ms / 1000.0, s.release_ms / 1000.0), start)
        self.log.notes.append((start, f"pass {self._pass_count}: {p.label} (glide {glide:g} ms)"))

    # --- settings -----------------------------------------------------------------

    @staticmethod
    def _settings_taus(s: Settings) -> tuple[float, float, float]:
        return s.glide_ms / 1000.0, s.attack_ms / 1000.0, s.release_ms / 1000.0

    def _apply(self, s: Settings, now: float) -> None:
        old = self._applied
        self._applied = s
        restart = old is None or s.mode != old.mode or s.run != old.run
        if restart:
            self._passes, self._loop = program_for(s, self.gate.pitch_map, self.gate.hold_s)
            self._run_start = now
            self._pass_index = -1
            self._pass_count = 0
            self._done = False
            self.log.notes.append((now, f"mode {s.mode}" + (f" run {s.run}" if s.mode == "abx" else "")))
        if not self._passes:
            self._apply_taus(self._settings_taus(s), now)
            sim_changed = old is None or (s.sim, s.vibrato, s.noise, s.seed) != (old.sim, old.vibrato, old.noise, old.seed)
            if s.sim and (sim_changed or restart or self._cam is None):
                # Mouse through the simulated camera, frames counted from now.
                self._cam = CameraSim(s.sim_config(), self.gate.pitch_map, self.gate.volume_map)
                self._cam_origin = now
            if not s.sim:
                self._cam = None
                self._next_tick = now
        elif self._pass_index >= 0:
            # Attack / release keys act at once; the glide of an A/B pass stays.
            p = self._passes[self._pass_index]
            glide = p.glide_ms if p.glide_ms is not None else s.glide_ms
            self._apply_taus((glide / 1000.0, s.attack_ms / 1000.0, s.release_ms / 1000.0), now)
        if old is not None:
            for name in ("glide_ms", "attack_ms", "release_ms", "sim", "vibrato", "noise", "tau_a_ms", "tau_b_ms"):
                if getattr(s, name) != getattr(old, name):
                    self.log.notes.append((now, f"{name} {getattr(s, name)}"))

    def _apply_taus(self, taus: tuple[float, float, float], now: float | None = None) -> None:
        if taus == self._taus:
            return
        self._taus = taus
        self.engine.renderer.set_taus(*taus)
        # HandGate estimates the release from the same tau (snap rule).
        self.gate.release_tau_s = taus[2]
        self.log.taus.append((self.clock() if now is None else now, *taus))

    # --- output -----------------------------------------------------------------

    def _publish(self, now: float, p: Params) -> None:
        if p is self._last_params:
            return
        self._last_params = p
        # The control side's timeline. Which block picked p up depends on
        # thread timing; the renderer's block record says (audio.record).
        self.log.params.append((now, p.log2f, p.amp, p.snap_id))
        self.engine.set_params(p)

    def _set_status(self, now: float, reason: str) -> None:
        s = self.settings
        label = segment = ""
        if self._passes and not self._done and self._pass_index >= 0:
            p = self._passes[self._pass_index]
            label = p.label
            k = sim.segment_at(p.segments, now - self._pass_start)
            segment = f"{k + 1}: {p.segments[k].label}" if k is not None else "gap"
        taus = self._taus or self._settings_taus(s)
        self.status = Status(
            t=now, params=self.gate.params, reason=reason, gate=self.gate.state,
            sim=bool(self._passes) or s.sim, run=s.run, pass_no=self._pass_count,
            pass_label=label, segment=segment, program_done=self._done,
            taus_ms=tuple(round(x * 1000.0, 3) for x in taus),
        )


def abx_p_value(correct: int, trials: int) -> float:
    """P(at least `correct` right out of `trials` by guessing), one-sided binomial, p = 1/2."""
    return sum(math.comb(trials, k) for k in range(correct, trials + 1)) / 2.0 ** trials


ABX_TRIALS = 10
ABX_PASS_MARK = 9          # >= 9 / 10 right: p = 11 / 1024 ~ 1.1 % by guessing


@dataclass
class AbxRun:
    """Blind ABX: per trial A, B, then X (A or B at random); answer which X was."""

    tau_a_ms: float
    tau_b_ms: float
    xs: list[str]                                      # hidden X per trial
    answers: list[str] = field(default_factory=list)

    @classmethod
    def new(cls, tau_a_ms: float, tau_b_ms: float, rng, trials: int = ABX_TRIALS) -> "AbxRun":
        return cls(tau_a_ms, tau_b_ms, [str(x) for x in rng.choice(["A", "B"], trials)])

    @property
    def trial(self) -> int:
        """0-based index of the trial being played or waiting for its answer."""
        return len(self.answers)

    @property
    def done(self) -> bool:
        return len(self.answers) >= len(self.xs)

    @property
    def current_x(self) -> str:
        return self.xs[min(self.trial, len(self.xs) - 1)]

    def answer(self, choice: str) -> bool:
        if self.done:
            raise RuntimeError("ABX run finished")
        self.answers.append(choice)
        return choice == self.xs[len(self.answers) - 1]

    @property
    def correct(self) -> int:
        return sum(a == x for a, x in zip(self.answers, self.xs))

    def result(self) -> dict:
        n = len(self.answers)
        return {
            "tau_a_ms": self.tau_a_ms, "tau_b_ms": self.tau_b_ms, "trials": n,
            "correct": self.correct, "xs": self.xs[:n], "answers": list(self.answers),
            "p_value": abx_p_value(self.correct, n) if n else None,
            "distinguishable": n >= len(self.xs) and self.correct >= ABX_PASS_MARK,
        }
