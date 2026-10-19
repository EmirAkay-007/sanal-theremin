"""Hardware-free tests for tools/mouse_theremin.py (Phase 1 C).

No window and no sound card: the OpenCV window is replaced by FakeWindow
(scripted keys, fixed rectangle) and the PortAudio stream by the fake stream
of test_engine.py. Drawing runs on a NumPy image (OpenCV draws without a
display). What needs Windows (the real window, GetCursorPos, display
scaling, the sound) is listed in docs/faz1.md as "Windows'ta test edilecek".
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

from theremin.audio.dsp import Renderer
from theremin.audio.stats import StatsCollector
from theremin.control import ControlLoop, MouseSource, Settings, Status
from theremin.mapping import HandGate, PitchMap, VolumeMap

TOOLS = Path(__file__).resolve().parent.parent / "tools"

try:
    import cv2  # noqa: F401
    HAVE_CV2 = True
except ImportError:
    HAVE_CV2 = False


def load_tool(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module          # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


mt = load_tool("mouse_theremin")
probe = load_tool("engine_probe")


def code(ch: str) -> int:
    return ord(ch)


class KeyTest(unittest.TestCase):
    def test_key_names(self):
        self.assertEqual(mt.key_name(ord("S")), "s")             # Caps Lock
        self.assertEqual(mt.key_name(27), "esc")
        self.assertEqual(mt.key_name(0x250000), "left")          # Windows waitKeyEx
        self.assertEqual(mt.key_name(65363), "right")            # GTK
        self.assertIsNone(mt.key_name(-1))
        self.assertIsNone(mt.key_name(0x260000))                 # up arrow: unused

    def test_settings_keys(self):
        app = mt.App(Settings(), np.random.default_rng(0))
        st = Status()
        for ch in "svn":
            app.on_key(code(ch), 0.0, st)
        s = app.settings
        self.assertEqual((s.sim, s.vibrato, s.noise), (True, True, 2))
        app.on_key(0x270000, 0.0, st)                             # right arrow
        app.on_key(code("u"), 0.0, st)
        self.assertEqual(app.settings.glide_ms, 30.0)
        for _ in range(5):
            app.on_key(code("d"), 0.0, st)
        self.assertEqual(app.settings.glide_ms, 5.0)              # clamped
        app.on_key(code("a"), 0.0, st)
        app.on_key(code("r"), 0.0, st)
        self.assertEqual((app.settings.attack_ms, app.settings.release_ms), (20.0, 80.0))
        app.on_key(code("p"), 0.0, st)
        self.assertEqual((app.settings.mode, app.settings.run), ("full", 1))
        app.on_key(code("p"), 0.0, st)
        app.on_key(code("p"), 0.0, st)
        self.assertEqual(app.settings.mode, "mouse")
        app.on_key(code("m"), 12.5, st)
        self.assertEqual(app.markers, [12.5])
        app.on_key(code("h"), 0.0, st)
        self.assertFalse(app.help_visible)
        app.on_key(code("q"), 0.0, st)
        self.assertTrue(app.quit)

    def test_abx_locks_other_keys_and_scores(self):
        app = mt.App(Settings(glide_ms=15.0, tau_a_ms=15.0, tau_b_ms=15.0), np.random.default_rng(1))
        st = Status()
        app.on_key(code("x"), 0.0, st)
        self.assertIsNone(app.abx)                                # A == B
        app.on_key(code("1"), 0.0, st)                            # A = 15
        app.on_key(code("d"), 0.0, st)
        app.on_key(code("2"), 0.0, st)                            # B = 10
        app.on_key(code("x"), 0.0, st)
        self.assertIsNotNone(app.abx)
        self.assertEqual(app.settings.mode, "abx")
        before = app.settings
        for ch in "asvnpdum":                                     # locked: nothing changes
            app.on_key(code(ch), 0.0, st)
        self.assertEqual(app.settings, before)
        self.assertIn("locked", app.message)
        # Answers count only once X has been heard in the current run.
        app.on_key(code("1"), 0.0, Status(run=before.run, pass_label="B"))
        self.assertEqual(app.abx.answers, [])
        self.assertIn("Wait for X", app.message)
        app.on_key(code("t"), 0.0, st)                            # replay: new run, same X
        self.assertEqual((app.settings.run, app.settings.abx_x), (before.run + 1, before.abx_x))
        for _ in range(10):
            x = app.abx.xs[app.abx.trial]
            app.on_key(code("1" if x == "A" else "2"), 0.0,
                       Status(run=app.settings.run, pass_label="X"))
        self.assertIsNone(app.abx)
        res = app.abx_results[0]
        self.assertEqual((res["correct"], res["distinguishable"], res["aborted"]), (10, True, False))
        self.assertEqual(app.settings.mode, "mouse")
        self.assertIn("10/10", app.message)
        self.assertIn("distinguishable", mt.format_abx(res))

    def test_abx_abort(self):
        app = mt.App(Settings(tau_a_ms=15.0, tau_b_ms=10.0), np.random.default_rng(1))
        app.on_key(code("x"), 0.0, Status())
        app.on_key(code("x"), 0.0, Status())
        self.assertIsNone(app.abx)
        self.assertTrue(app.abx_results[0]["aborted"])
        self.assertIn("aborted", mt.format_abx(app.abx_results[0]))

    def test_parse_args(self):
        a = mt.parse_args(["--output-device", "15"])
        self.assertEqual((a.duration, a.sim, a.autoplay, a.control_hz, a.max_lost_blocks), (0.0, False, "off", 100.0, 3.0))
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            mt.parse_args(["--width", "100"])


@unittest.skipUnless(HAVE_CV2, "OpenCV not installed")
class PainterTest(unittest.TestCase):
    def test_draw_and_text_fits(self):
        import cv2
        size = (1240, 592)
        painter = mt.Painter(size, PitchMap(), VolumeMap())
        app = mt.App(Settings(), np.random.default_rng(0))
        st = Status(params=HandGate().params, gate="present", reason="mouse", taus_ms=(15.0, 10.0, 40.0))
        lines = mt.info_lines(app, st, PitchMap().log2f(0.5), 0.1, mt.Live(lost=0.4), 123.4, 600.0,
                              mt.glide_numbers(), 3.0, 2, True, (0.0, -1.0))
        for text, _ in lines:
            (tw, _), _ = cv2.getTextSize(text, mt.FONT, 0.45, 1)
            self.assertLess(tw + 8, mt.INFO_W, text)
            self.assertTrue(text.isascii(), text)
        for key, desc in mt.KEYS + mt.ABX_KEYS:
            (kw, _), _ = cv2.getTextSize(key, mt.FONT, 0.42, 1)
            (dw, _), _ = cv2.getTextSize(desc, mt.FONT, 0.42, 1)
            self.assertLess(8 + kw, mt.KEY_COL, key)
            self.assertLess(mt.KEY_COL + dw, mt.KEYS_W, desc)
            self.assertTrue((key + desc).isascii())
        self.assertLessEqual(mt.INFO_W + mt.KEYS_W, size[0])
        view = mt.View(lines, PitchMap().log2f(0.5), -20.0, (600, 300), (602, 301), "Marker 1", True,
                       "trial 1/10: now playing A; then 1 = X is A, 2 = X is B")
        img = painter.draw(view)
        self.assertEqual(img.shape, (592, 1240, 3))
        self.assertIs(painter.background(True, True), painter.background(True, True))   # cached

    def test_abx_hides_the_taus(self):
        app = mt.App(Settings(mode="abx", tau_a_ms=15.0, tau_b_ms=10.0), np.random.default_rng(0))
        st = Status(params=HandGate().params, taus_ms=(10.0, 20.0, 40.0), pass_label="X")
        text = " ".join(t for t, _ in mt.info_lines(app, st, 8.0, 0.1, mt.Live(), 1.0, 0.0,
                                                     mt.glide_numbers(), 3.0, 0, True))
        self.assertNotIn("10 ms", text)
        self.assertNotIn("15 ms", text)
        self.assertIn("hidden during ABX", text)

    def test_glide_numbers(self):
        g = mt.glide_numbers()
        k6, k30, z = g[15.0]
        self.assertAlmostEqual(k6, 0.870, places=3)
        self.assertAlmostEqual(k30, 0.333, places=3)
        self.assertAlmostEqual(z, 10.4, delta=0.1)               # tau-table, plan 3.8


class FakeWindow:
    """Scripted keys by UI tick; fixed rectangle; never closed."""

    def __init__(self, size, keys: dict[int, int]):
        self.size = size
        self.keys = keys
        self.ticks = 0
        self.event_pos = (300, 200)
        self.event_right = False
        self.shown = 0

    def rect(self):
        return (100, 50, *self.size)

    def show(self, img):
        self.shown += 1

    def wait_key(self, ms):
        time.sleep(ms / 1000.0)
        self.ticks += 1
        return self.keys.get(self.ticks, -1)

    def closed(self):
        return False

    def close(self):
        pass


@unittest.skipUnless(HAVE_CV2, "OpenCV not installed")
class SessionTest(unittest.TestCase):
    def test_session_runs_reports_saves_and_reanalyzes(self):
        from test_engine import FakeEngine

        size = (800, 400)
        pointer = (100 + 400, 50 + 100)                           # u_p 0.5, u_v 0.75
        mouse = MouseSource(cursor=lambda: pointer, right_button=lambda: False)
        gate = HandGate()
        # As in main(): the renderer starts at the bottom of the range (replay needs it).
        engine = FakeEngine(renderer=Renderer(initial_log2f=PitchMap().log2f(0.0)), period_s=256 / 48000)
        collector = StatsCollector(engine.ring)
        control = ControlLoop(engine, gate, mouse, Settings())
        app = mt.App(Settings(), np.random.default_rng(0))
        # tick 5: marker; tick 10: sim on; tick 30: autoplay full; tick 60: marker
        window = FakeWindow(size, {5: ord("m"), 10: ord("s"), 30: ord("p"), 60: ord("m")})
        painter = mt.Painter(size, PitchMap(), VolumeMap())
        collector.start()
        engine.start()
        control.start()
        try:
            sess = mt.run_ui(app, control, collector, window, painter, mouse, size, 2.5, 3.0,
                             cursor=lambda: pointer)
        finally:
            control.stop()
            p = engine.params
            sess.stop_params = (time.perf_counter(), p.log2f, 0.0, p.snap_id)
            engine.stop()
            collector.stop()
        self.assertGreater(window.shown, 50)
        self.assertEqual(len(app.markers), 2)
        self.assertEqual(app.settings.mode, "full")
        self.assertTrue(any(note.startswith("pass 1: full") for _, note in control.log.notes))
        self.assertEqual(sess.pointer_offsets[0], (400 - 300, 100 - 200))
        args = mt.parse_args(["--no-save"])
        info = {"load": "mouse UI (interactive)", "switch_interval_ms": 1.0, "stream_latency_ms": 22.0,
                "stop_reached": True, "renderer_initial_log2f": PitchMap().log2f(0.0)}
        text, summary = mt.closing_report(app, sess, collector, engine, info, args)
        self.assertIn("[mouse] mouse UI (interactive)", text)
        self.assertIn("markers: 1: ", text)
        self.assertIn("pointer check: median offset +100.0, -100.0 px", text)
        self.assertIn("Phase 1 C criterion (lost blocks <= 3)", text)

        origin = collector.origin
        arrays, doc = mt.session_files(sess, app, control, origin)
        self.assertEqual(arrays["control_amp"][-1], 0.0)          # stop entry
        self.assertGreater(arrays["control_amp"].max(), 0.0)
        self.assertEqual(arrays["taus_s"].shape[1], 3)
        with tempfile.TemporaryDirectory() as d:
            base = probe.save(Path(d), "mouse", "20261019-230000", collector, summary,
                              engine.counters(), info, 3.0, arrays, doc)
            with np.load(f"{base}.npz") as data:
                self.assertEqual(len(data["marker_t_s"]), 2)
                self.assertIn("control_log2f", data)
            meta = json.loads(Path(f"{base}.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["scenario"], "mouse")
            self.assertEqual(len(meta["mouse"]["markers_t_s"]), 2)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                probe.reanalyze([str(Path(d) / "engine_*.npz")], 3.0, 1.0)
            self.assertIn("[mouse] mouse UI (interactive)", out.getvalue())
            self.assertRegex(out.getvalue(), r"mouse +1 ")

            # Replay: the same Params and taus at the same callback times give
            # what the callbacks rendered. A callback that ran between a log
            # entry and its assignment (microseconds) may differ for a block.
            ro = load_tool("render_offline")
            res = ro.replay_session(Path(f"{base}.npz"))
            played = engine.fake.signal()
            n = min(len(played), len(res["x"])) // 256
            self.assertGreater(n, 300)
            same = [np.allclose(res["x"][k * 256:(k + 1) * 256], played[k * 256:(k + 1) * 256], atol=1e-6)
                    for k in range(n)]
            self.assertGreaterEqual(sum(same) / n, 0.98, f"{sum(same)}/{n}")
            self.assertEqual(res["renderer"].snaps, engine.counters()["snaps"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ro.main(["replay", f"{base}.npz", "--out-dir", d, "--name", "r"]), 0)
            self.assertIn("Whole session replayed: snaps", buf.getvalue())
            self.assertTrue((Path(d) / "r.wav").exists() and (Path(d) / "r.png").exists())


if __name__ == "__main__":
    unittest.main()
