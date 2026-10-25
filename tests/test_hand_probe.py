"""Hardware-free tests for tools/hand_probe.py (Phase 2 A).

No camera and no window: the camera thread runs on a scripted fake capture,
the tracker is a fake that returns fixed hands (or the real HandLandmarker
in test_tracking.py), drawing goes to a NumPy canvas. What needs Windows
(the camera, the window, display scaling, real timings) is listed in
docs/faz2.md.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import numpy as np

from theremin import camera as C, features, handrec, tracking
from theremin.gilpulse import PulseSchedule

TOOLS = Path(__file__).resolve().parent.parent / "tools"

try:
    import cv2
except ImportError:
    cv2 = None


def load_tool(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


hp = load_tool("hand_probe")


def two_hands(xs=(0.25, 0.75)):
    r = tracking.empty_result()
    for i, x in enumerate(xs):
        r.landmarks[i] = 0.5
        r.landmarks[i, :, 0] = x
        r.landmarks[i, 0, 1] = 0.6
        r.labels[i] = features.LABEL_LEFT if x < 0.5 else features.LABEL_RIGHT
        r.scores[i] = 0.9
    return r._replace(n=len(xs))


class FakeTracker:
    def __init__(self, delay=0.003):
        self.delay = delay
        self.calls = []

    def detect(self, rgb, ts):
        self.calls.append(ts)
        time.sleep(self.delay)
        return two_hands()


class PacedCapture:
    """Fake capture that delivers a new random frame every `period` seconds."""

    def __init__(self, n, period=0.01, shape=(48, 64, 3)):
        self.n = n
        self.period = period
        self.shape = shape
        self.i = 0
        self.rng = np.random.default_rng(0)

    def grab(self):
        if self.i >= self.n:
            time.sleep(0.001)
            return False
        time.sleep(self.period)
        return True

    def retrieve(self):
        self.i += 1
        return True, self.rng.integers(0, 256, self.shape, dtype=np.uint8)


class ArgsTest(unittest.TestCase):
    def test_defaults(self):
        a = hp.parse_args([])
        self.assertEqual(a.resolution, (640, 480))
        self.assertEqual(a.gil_pulse, "on")
        self.assertEqual(a.running_modes, ["video", "live_stream", "image"])
        self.assertIsNone(a.save_frames)

    def test_options(self):
        a = hp.parse_args(["--resolution", "1280x720", "--gil-pulse", "ab", "--save-frames",
                           "--running-mode", "video,image"])
        self.assertEqual(a.resolution, (1280, 720))
        self.assertEqual(a.save_frames, "")
        self.assertEqual(a.running_modes, ["video", "image"])
        with contextlib.redirect_stderr(io.StringIO()):
            for bad in (["--resolution", "640"], ["--running-mode", "fast"], ["--duration", "-1"]):
                with self.assertRaises(SystemExit):
                    hp.parse_args(bad)

    def test_scenario_options(self):
        a = hp.parse_args(["--scenario", "still", "--stages", "a1,a2,aB"])
        self.assertEqual(a.label, "still")
        self.assertEqual([st.kind for st in a.stage_list], ["a1"] * 3 + ["a2"] * 3 + ["aB"])
        a = hp.parse_args(["--scenario", "vibrato", "--reps", "2", "--label", "o2-b"])
        self.assertEqual(len(a.stage_list), 4)
        self.assertEqual(a.label, "o2-b")
        self.assertIsNone(hp.parse_args([]).stage_list)
        self.assertEqual(hp.parse_args([]).label, "free")
        with contextlib.redirect_stderr(io.StringIO()):
            for bad in (["--stages", "a1"], ["--scenario", "still", "--stages", "vib"],
                        ["--scenario", "vibrato", "--stages", "vib"], ["--scenario", "still", "--reps", "0"]):
                with self.assertRaises(SystemExit):
                    hp.parse_args(bad)

    def test_measurement_options(self):
        a = hp.parse_args(["--scenario", "compare", "--stages", "a0,a2", "--reps", "2", "--exposure", "-6"])
        self.assertEqual([st.name for st in a.stage_list], ["a0.1", "a2.1", "a2.2"])
        self.assertEqual((a.exposure, a.restore_exposure), (-6, "auto"))
        self.assertEqual(hp.parse_args(["--exposure", "auto"]).exposure, "auto")
        self.assertEqual([st.kind for st in hp.parse_args(["--scenario", "loss"]).stage_list],
                         ["e1", "e2", "e3", "e4", "e5"])
        # The GIL pulse competes with the audio callback: off by default in f, on otherwise.
        self.assertEqual(hp.parse_args(["--audio-device", "15"]).gil_pulse, "off")
        self.assertEqual(hp.parse_args([]).gil_pulse, "on")
        self.assertEqual(hp.parse_args(["--audio-device", "15", "--gil-pulse", "ab"]).gil_pulse, "ab")
        a = hp.parse_args(["--audio-device", "15", "--pulse-reference", "data/faz2/hands_o2-still_*.npz"])
        self.assertEqual(a.pulse_reference, "data/faz2/hands_o2-still_*.npz")
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(hp.load_pulse_reference(str(Path(d) / "none_*.npz")))
        with contextlib.redirect_stderr(io.StringIO()):
            for bad in (["--exposure", "-14"], ["--exposure", "1"], ["--exposure", "fast"],
                        ["--scenario", "loss", "--stages", "a2"]):
                with self.assertRaises(SystemExit):
                    hp.parse_args(bad)

    def test_silent_audio_starts_at_amplitude_zero_and_saves_the_phase1_report(self):
        audio = hp.SilentAudio(15)                 # not started: no sound card here
        self.assertEqual(audio.engine.params.amp, 0.0)
        self.assertEqual(audio.switch_ms, 1.0)
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as out:
            doc = audio.report("o4-f", "20261025-000000", Path(d))
            self.assertTrue(Path(doc["file"] + ".npz").exists())
        self.assertIn("[hands-o4-f]", out.getvalue())
        self.assertIn("mandatory_lost_blocks", doc["verdicts"])

    def test_module_import_does_not_load_cv2_or_mediapipe(self):
        code = (
            "import importlib.util, sys\n"
            f"spec = importlib.util.spec_from_file_location('hp', r'{TOOLS / 'hand_probe.py'}')\n"
            "spec.loader.exec_module(importlib.util.module_from_spec(spec))\n"
            "print('cv2' in sys.modules, 'mediapipe' in sys.modules)\n"
        )
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), "False False")


@unittest.skipIf(cv2 is None, "needs OpenCV")
class PipelineTest(unittest.TestCase):
    def test_camera_and_tracker_threads_fill_the_record(self):
        rec = handrec.HandRecorder(500)
        cam = C.CameraSource(PacedCapture(60), rec, warmup_s=0.1)
        tracker = FakeTracker(delay=0.015)      # slower than the frames: some are skipped
        loop = hp.TrackerLoop(cv2, cam, tracker, rec, tracking.TimestampMapper(time.perf_counter()),
                              (64, 48))
        cam.start()
        loop.start()
        deadline = time.time() + 5
        while cam.is_alive() and time.time() < deadline:
            time.sleep(0.05)
        loop.stop()
        loop.join(2)
        cam.stop()
        cam.join(2)
        self.assertIsNone(loop.error)
        a = rec.arrays()
        self.assertEqual(rec.n, 60)
        processed = a["processed"]
        self.assertGreater(processed.sum(), 10)
        self.assertLess(processed.sum(), 60)      # newest-frame policy skipped some
        self.assertTrue(np.all(np.diff(a["ts_ms"][processed]) > 0))
        self.assertTrue(np.all(a["t_inf0"][processed] >= a["t_take"][processed]))
        self.assertEqual(set(a["n_hands"][processed]), {2})
        self.assertTrue((a["roles"][processed] == [features.ROLE_VOLUME, features.ROLE_PITCH]).all())
        self.assertEqual(loop.latest.result.n, 2)
        t = hp.hand_analysis.timing_summary(a)
        self.assertGreater(t["skipped"], 0)
        self.assertAlmostEqual(t["inference"]["p50"], 15.0, delta=8.0)

    def test_tracker_error_is_reported(self):
        class Broken:
            def detect(self, rgb, ts):
                raise RuntimeError("boom")
        rec = handrec.HandRecorder(50)
        cam = C.CameraSource(PacedCapture(5), rec, warmup_s=0.0)
        loop = hp.TrackerLoop(cv2, cam, Broken(), rec, tracking.TimestampMapper(0.0), (64, 48))
        cam.start()
        loop.start()
        loop.join(3)
        cam.stop()
        cam.join(2)
        self.assertIn("boom", loop.error)


@unittest.skipIf(cv2 is None, "needs OpenCV")
class DrawTest(unittest.TestCase):
    def live(self):
        res = two_hands()
        hands, conflict = features.frame_features(res.landmarks[:2], res.labels[:2], res.scores[:2], 640, 480)
        view = np.full((480, 640, 3), 100, np.uint8)
        return hp.LiveResult(3, 1.0, view, res, hands, conflict, 12.3, 11.0, 18.0)

    def test_painter_draws_frame_and_panel(self):
        p = hp.Painter(cv2, (640, 480), 1.0)
        p.frame(self.live())
        cam = C.CameraSource(PacedCapture(0), None)
        lines = hp.panel_lines(self.live(), cam, {"mediapipe": "1.1.0", "running_mode": "video"},
                               "on", 5.0, 120.0, p.pitch_map, 640)
        p.panel(lines)
        self.assertEqual(p.canvas.shape, (480, 640 + hp.PANEL_W, 3))
        self.assertGreater(int(np.abs(p.canvas[:, :640].astype(int) - 100).sum()), 0)   # overlay drawn
        text = "\n".join(s for s, _ in lines)
        text.encode("ascii")
        self.assertIn("PITCH", text)
        self.assertIn("VOLUME", text)
        self.assertIn("cent/px", text)

    def test_scaled_display_for_720p(self):
        s = hp.display_scale((1280, 720), (0, 0, 1536, 816))   # 125 % on 1920x1080
        self.assertLess(s, 1.0)
        p = hp.Painter(cv2, (1280, 720), s)
        p.frame(self.live()._replace(view=np.zeros((720, 1280, 3), np.uint8)))
        self.assertLessEqual(p.canvas.shape[1], 1536 - 40)
        self.assertEqual(hp.display_scale((640, 480), None), 1.0)

    def test_scenario_banner_states(self):
        from theremin import scenario as S
        cam = C.CameraSource(PacedCapture(0), None)
        stages = S.build("still", ("a2",), reps=1)
        r = S.Runner(stages)
        p = hp.Painter(cv2, (640, 480), 1.0)
        texts = []
        for t, act in ((0.0, None), (1.0, "start"), (7.0, None), (8.0, "hold"), (40.0, None)):
            if act == "start":
                r.start(t)
            elif act == "hold":
                r.toggle_hold(t)
            big, small = hp.scenario_banner(r.update(t), len(stages), 5.0, cam, 60)
            p.banner(big, small)
            texts.append(big[0])
            for line, _ in small:
                line.encode("ascii")
                self.assertLessEqual(len(line), 60)
        self.assertEqual(texts[0], "Press S to start")
        self.assertTrue(texts[1].startswith("GET READY  a2.1"))
        self.assertTrue(texts[2].startswith("a2.1  "))
        self.assertTrue(texts[3].startswith("HOLD"))
        self.assertEqual(hp.scenario_banner(None, 1, 0.0, cam, 60), (None, []))
        self.assertEqual(hp.scenario_banner(r.update(0.0), 1, -1.0, cam, 60)[0][0], "HOLD  next a2.1")

    def test_panel_shows_camera_warning(self):
        cam = C.CameraSource(PacedCapture(0), None)
        cam.warning = True
        lines = hp.panel_lines(None, cam, {"mediapipe": "x", "running_mode": "video"}, "off", -1.0, 0.0,
                               hp.PitchMap(), 640)
        self.assertTrue(any(s.startswith("CAMERA SLOW") for s, _ in lines))


@unittest.skipIf(cv2 is None, "needs OpenCV")
class FramesTest(unittest.TestCase):
    def test_saver_and_frame_list(self):
        with tempfile.TemporaryDirectory() as d:
            saver = hp.FrameSaver(cv2, Path(d) / "frames", t0=10.0)
            saver.start()
            img = np.random.default_rng(0).integers(0, 256, (48, 64, 3), dtype=np.uint8)
            for i in range(4):
                saver.put(C.Frame(i, 10.0 + i / 30 - 0.03, 10.0 + i / 30, 10.0 + i / 30, img, False, i == 0))
            saver.close()
            seqs, times, warm = hp.read_frame_list(Path(d) / "frames")
            self.assertEqual(list(seqs), [0, 1, 2, 3])
            np.testing.assert_allclose(times, np.arange(4) / 30, atol=1e-6)
            self.assertEqual(list(warm), [True, False, False, False])
            self.assertTrue((Path(d) / "frames" / "000003.jpg").exists())
            self.assertEqual(saver.saved, 4)

    def test_match_hands_swaps_slots(self):
        a = two_hands().landmarks[:2]
        b = a[::-1].copy()
        self.assertAlmostEqual(hp.match_hands(a, b, 640, 480), 0.0)
        b[0, :, 0] += 1 / 640
        self.assertAlmostEqual(hp.match_hands(a, b, 640, 480), 1.0, places=4)

    def test_compare_records(self):
        recs = []
        for shift in (0.0, 2 / 640):
            rec = handrec.HandRecorder(5)
            for i in range(5):
                rec.camera_frame(i, float(i), float(i), False, False, 0.0)
                r = two_hands()
                r.landmarks[:2, :, 0] += shift
                rec.tracker_frame(i, 0.0, 0.0, 0.01, 0.01, i, False, r, [2, 1], False)
            recs.append(rec.arrays())
        c = hp.compare_records(recs[0], recs[1], (640, 480))
        self.assertEqual(c["frames_both"], 5)
        self.assertAlmostEqual(c["landmark_max_px_p50"], 2.0, places=3)
        self.assertEqual(c["same_hand_count"], 1.0)


class ReanalyzeTest(unittest.TestCase):
    def test_reanalyze_prints_summary(self):
        rec = handrec.HandRecorder(100)
        for i in range(100):
            t = 1000.0 + i / 30
            rec.camera_frame(i, t, t + 0.002, False, i < 10, 100.0)
            rec.tracker_frame(i, t + 0.003, t + 0.003, t + 0.013, t + 0.014, i * 33, False, two_hands(),
                              [2, 1], False)
        arrays = rec.arrays()
        arrays["pulse_t"] = np.array([1001.0])
        arrays["pulse_late"] = np.array([0.0001])
        with tempfile.TemporaryDirectory() as d:
            handrec.save(Path(d) / "hands_t_1", arrays,
                         {"label": "t", "events": [], "gil_pulse": PulseSchedule("on")._asdict()})
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = hp.reanalyze([str(Path(d) / "hands_*.npz")])
        self.assertEqual(rc, 0)
        self.assertIn("inference     : p50 10.00", out.getvalue())
        self.assertIn("GIL pulse (on)", out.getvalue())

    def test_reanalyze_missing_file(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(hp.reanalyze(["/nonexistent/x.npz"]), 1)


if __name__ == "__main__":
    unittest.main()
