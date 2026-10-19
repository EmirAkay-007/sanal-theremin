"""Hardware-free tests for the control thread of the mouse theremin (Phase 1 C).

The control loop runs on a fake clock: step(now) is called at the times it
asks for, as its thread would. The engine is a real AudioEngine that is
never started (set_params and the renderer's set_taus need no stream).
"""

from __future__ import annotations

import math
import time
import unittest

import numpy as np

from theremin import notes, sim
from theremin.audio.engine import AudioEngine
from theremin.control import (
    ABX_PASS_MARK,
    GAP_S,
    AbxRun,
    ControlLoop,
    MouseSource,
    Settings,
    UiState,
    abx_p_value,
    program_for,
    rect_to_hand,
)
from theremin.mapping import HandGate, PitchMap

RECT = (100, 50, 1000, 500)


def screen(u_p: float, u_v: float) -> tuple[int, int]:
    """Screen point for a hand position inside RECT."""
    x, y, w, h = RECT
    return int(x + u_p * w), int(y + (1.0 - u_v) * h)


class Pointer:
    def __init__(self, pos=None, right=False):
        self.pos, self.right = pos, right

    def cursor(self):
        return self.pos

    def button(self):
        return self.right


def make_loop(settings=Settings(), pointer=None, **kw):
    pointer = pointer or Pointer(screen(0.5, 0.8))
    mouse = MouseSource(cursor=pointer.cursor, right_button=pointer.button)
    loop = ControlLoop(AudioEngine(), HandGate(), mouse, settings, clock=lambda: 0.0, **kw)
    return loop, mouse, pointer


def drive(loop, mouse, t0, t1, ui=True):
    """Call step() at the times the loop asks for; the UI ticks at every step if ui."""
    now, wakes = t0, []
    while now < t1:
        if ui:
            mouse.ui = UiState(now, RECT)
        wake = loop.step(now)
        wakes.append(now)
        now = max(wake, now + 1e-6)
    return wakes


class GeometryTest(unittest.TestCase):
    def test_rect_to_hand(self):
        self.assertIsNone(rect_to_hand((99, 60), RECT))
        self.assertIsNone(rect_to_hand((1100, 60), RECT))
        self.assertIsNone(rect_to_hand((500, 550), RECT))
        u_p, u_v = rect_to_hand((100, 549), RECT)            # bottom-left pixel
        self.assertAlmostEqual(u_p, 0.0005)
        self.assertAlmostEqual(u_v, 0.001)
        u_p, u_v = rect_to_hand((1099, 50), RECT)            # top-right pixel
        self.assertAlmostEqual(u_p, 0.9995)
        self.assertAlmostEqual(u_v, 0.999)

    def test_note_names_and_lines(self):
        pm = PitchMap()
        self.assertEqual(notes.nearest(math.log2(440.0)), ("A4", 0.0))
        name, cents = notes.nearest(math.log2(440.0 * 2 ** (30 / 1200)))
        self.assertEqual(name, "A4")
        self.assertAlmostEqual(cents, 30.0)
        lines = notes.note_lines(pm)
        self.assertEqual(len(lines), 37)                       # G3 .. G6
        self.assertEqual((lines[0].label, lines[-1].label), ("G3", "G6"))
        self.assertAlmostEqual(lines[0].u, 0.0)
        self.assertAlmostEqual(lines[-1].u, 1.0)
        self.assertEqual(sum(ln.is_c for ln in lines), 3)      # C4, C5, C6
        self.assertEqual(sum(ln.natural for ln in lines), 22)
        self.assertEqual(notes.name(61), "C#4")


class MouseSourceTest(unittest.TestCase):
    def test_reasons(self):
        p = Pointer(screen(0.25, 0.5))
        m = MouseSource(cursor=p.cursor, right_button=p.button)
        self.assertEqual(m.read(0.0), (None, "no window yet"))
        m.ui = UiState(1.0, RECT)
        hand, reason = m.read(1.05)
        self.assertEqual(reason, "mouse")
        self.assertAlmostEqual(hand[0], 0.2505, places=3)
        self.assertEqual(m.read(1.2), (None, "UI stalled"))    # > 100 ms since the UI tick
        p.right = True
        self.assertEqual(m.read(1.05), (None, "right button"))
        p.right, p.pos = False, (5, 5)
        self.assertEqual(m.read(1.05), (None, "outside"))

    def test_fallback_to_opencv_events(self):
        m = MouseSource(cursor=lambda: None, right_button=lambda: None)
        m.ui = UiState(0.0, None, event_hand=(0.3, 0.4))
        self.assertEqual(m.read(0.01), ((0.3, 0.4), "mouse"))
        m.ui = UiState(0.0, None, event_hand=(0.3, 0.4), event_right=True)
        self.assertEqual(m.read(0.01), (None, "right button"))
        m.ui = UiState(0.0, None, event_hand=None)
        self.assertEqual(m.read(0.01), (None, "outside"))


class MouseModeTest(unittest.TestCase):
    def test_100_hz_follows_the_mouse(self):
        loop, mouse, p = make_loop()
        wakes = drive(loop, mouse, 0.0, 1.0)
        self.assertEqual(len(wakes), 100)
        self.assertTrue(np.allclose(np.diff(wakes), 0.01))
        pm = loop.gate.pitch_map
        self.assertAlmostEqual(loop.engine.params.log2f, pm.log2f(0.5), places=2)
        self.assertGreater(loop.engine.params.amp, 0.0)
        self.assertEqual(loop.status.reason, "mouse")
        self.assertEqual(loop.status.gate, "present")
        p.pos = screen(0.75, 0.8)
        drive(loop, mouse, 1.0, 1.05)
        self.assertAlmostEqual(loop.engine.params.log2f, pm.log2f(0.75), places=2)

    def test_ui_stall_is_hand_loss(self):
        loop, mouse, _ = make_loop()
        drive(loop, mouse, 0.0, 0.5)
        before = loop.engine.params
        drive(loop, mouse, 0.5, 0.65, ui=False)               # window drag: no UI ticks
        self.assertEqual(loop.status.reason, "UI stalled")
        self.assertEqual(loop.status.gate, "hold")              # stale after 100 ms, held 100 ms
        self.assertEqual(loop.engine.params, before)
        drive(loop, mouse, 0.65, 0.8, ui=False)
        self.assertEqual(loop.status.gate, "release")
        self.assertEqual(loop.engine.params.amp, 0.0)
        t_release = next(t for t, _, amp, _ in loop.log.params if amp == 0.0)
        # Last UI tick 0.49 s; stale after 100 ms, held 100 ms; 10 ms ticks.
        self.assertGreaterEqual(t_release, 0.49 + 0.2 - 0.011)
        self.assertLessEqual(t_release, 0.49 + 0.2 + 0.021)
        drive(loop, mouse, 0.8, 0.9)                            # UI back: hand back
        self.assertEqual(loop.status.gate, "present")

    def test_sim_updates_at_frame_times(self):
        loop, mouse, _ = make_loop(Settings(sim=True))
        wakes = drive(loop, mouse, 0.0, 3.0)
        frames = [0.0] + [t for t in sim.frame_times(Settings().sim_config(), 3.0)][1:]
        self.assertEqual(len(wakes), len(frames))
        self.assertTrue(np.allclose(wakes, frames))
        self.assertGreater(len(loop.log.params), 80)           # noise: every frame differs
        self.assertEqual(loop.status.sim, True)

    def test_tau_keys_reach_renderer_and_gate(self):
        loop, mouse, _ = make_loop()
        drive(loop, mouse, 0.0, 0.1)
        loop.settings = Settings(glide_ms=30.0, release_ms=80.0)
        drive(loop, mouse, 0.1, 0.2)
        r = loop.engine.renderer
        self.assertEqual((r.glide_tau_s, r.attack_tau_s, r.release_tau_s), (0.030, 0.010, 0.080))
        self.assertEqual(loop.gate.release_tau_s, 0.080)
        self.assertEqual(loop.log.taus[-1][1:], (0.030, 0.010, 0.080))
        self.assertEqual(loop.status.taus_ms, (30.0, 10.0, 80.0))


def pass_params(loop, k):
    """Params published during pass k (1-based) as (time from pass start, Params)."""
    starts = [t for t, note in loop.log.notes if note.startswith("pass ")]
    t0, t1 = starts[k - 1], (starts[k] if k < len(starts) else math.inf)
    return [(round(t - t0, 9), lf, a, s) for t, lf, a, s in loop.log.params if t0 <= t < t1]


class ProgramTest(unittest.TestCase):
    def test_ab_passes_alternate_and_are_identical(self):
        loop, mouse, _ = make_loop(Settings(mode="ab", tau_a_ms=15.0, tau_b_ms=30.0))
        glides = []
        now = 0.0
        while now < 3 * 7.5 + 1.0:
            wake = loop.step(now)
            glides.append((loop.status.pass_label, loop.engine.renderer.glide_tau_s))
            now = max(wake, now + 1e-6)
        self.assertEqual(loop.status.pass_no, 4)
        self.assertIn(("A", 0.015), glides)
        self.assertIn(("B", 0.030), glides)
        self.assertNotIn(("A", 0.030), glides)
        a1, b1, a2 = pass_params(loop, 1), pass_params(loop, 2), pass_params(loop, 3)
        self.assertGreater(len(a1), 150)
        # Same frames, same noise: the snap ids count on, everything else repeats.
        strip = lambda ps: [(t, lf, a) for t, lf, a, _ in ps]     # noqa: E731
        self.assertEqual(strip(a1), strip(a2))
        self.assertEqual(strip(a1), strip(b1))

    def test_abx_runs_three_passes_then_stops(self):
        loop, mouse, _ = make_loop(Settings(mode="abx", tau_a_ms=15.0, tau_b_ms=10.0, abx_x="B"))
        labels = set()
        now = 0.0
        while now < 3 * 7.5 + 2.0:
            wake = loop.step(now)
            labels.add((loop.status.pass_label, round(loop.engine.renderer.glide_tau_s, 3)))
            now = max(wake, now + 1e-6)
        self.assertTrue({("A", 0.015), ("B", 0.010), ("X", 0.010)} <= labels)
        self.assertTrue(loop.status.program_done)
        self.assertEqual(loop.status.reason, "done")
        self.assertEqual(loop.engine.params.amp, 0.0)
        # A new run restarts the program.
        loop.settings = Settings(mode="abx", tau_a_ms=15.0, tau_b_ms=10.0, abx_x="A", run=1)
        loop.step(now)
        self.assertFalse(loop.status.program_done)
        self.assertEqual(loop.status.pass_label, "A")

    def test_full_scenario_segments_and_back_to_mouse(self):
        loop, mouse, _ = make_loop(Settings(mode="full"))
        now = 0.0
        segs = set()
        while now < 6.0:
            wake = loop.step(now)
            segs.add(loop.status.segment.split(":")[0])
            now = max(wake, now + 1e-6)
        self.assertTrue({"1", "2", "3"} <= segs)
        loop.settings = Settings(mode="mouse")
        mouse.ui = UiState(now, RECT)
        loop.step(now)
        self.assertEqual(loop.status.reason, "mouse")
        self.assertEqual(loop.status.pass_label, "")

    def test_program_for(self):
        passes, loop = program_for(Settings(mode="ab"))
        self.assertEqual(([p.label for p in passes], loop), (["A", "B"], True))
        self.assertAlmostEqual(passes[0].duration, 7.0 + GAP_S)
        passes, loop = program_for(Settings(mode="abx", abx_x="A", tau_a_ms=20.0))
        self.assertEqual(([p.label for p in passes], passes[2].glide_ms, loop), (["A", "B", "X"], 20.0, False))
        self.assertEqual(program_for(Settings()), ([], False))


class AbxTest(unittest.TestCase):
    def test_scoring(self):
        self.assertAlmostEqual(abx_p_value(9, 10), 11 / 1024)
        self.assertAlmostEqual(abx_p_value(0, 10), 1.0)
        run = AbxRun.new(15.0, 10.0, np.random.default_rng(3))
        self.assertEqual(len(run.xs), 10)
        for k in range(10):
            run.answer(run.xs[k] if k != 4 else ("A" if run.xs[k] == "B" else "B"))
        self.assertTrue(run.done)
        res = run.result()
        self.assertEqual((res["correct"], res["trials"]), (9, 10))
        self.assertTrue(res["distinguishable"])
        self.assertEqual(ABX_PASS_MARK, 9)
        with self.assertRaises(RuntimeError):
            run.answer("A")

    def test_eight_is_not_enough(self):
        run = AbxRun(15.0, 10.0, ["A"] * 10)
        for k in range(10):
            run.answer("A" if k < 8 else "B")
        self.assertFalse(run.result()["distinguishable"])
        self.assertAlmostEqual(run.result()["p_value"], 56 / 1024)


class ThreadTest(unittest.TestCase):
    def test_thread_starts_and_stops(self):
        p = Pointer(screen(0.5, 0.8))
        mouse = MouseSource(cursor=p.cursor, right_button=p.button)
        loop = ControlLoop(AudioEngine(), HandGate(), mouse)
        mouse.ui = UiState(time.perf_counter() + 10.0, RECT)    # fresh for the whole test
        loop.start()
        time.sleep(0.1)
        loop.stop()
        self.assertGreater(len(loop.log.params), 0)
        self.assertGreater(loop.engine.params.amp, 0.0)


if __name__ == "__main__":
    unittest.main()
