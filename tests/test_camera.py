"""Hardware-free tests for theremin.camera (Phase 2): fake capture, fake clock.

The real camera (DSHOW, the driver, frame rates, the settings read back) is
tested on Windows (docs/faz2.md).
"""

from __future__ import annotations

import types
import unittest

import numpy as np

from theremin import camera as C


class FakeCapture:
    """grab()/retrieve() over a script of frames; each entry: 'new', 'dup' or 'fail'."""

    def __init__(self, script, shape=(48, 64, 3), seed=0):
        self.script = list(script)
        self.shape = shape
        self.rng = np.random.default_rng(seed)
        self.prev = None
        self.i = 0
        self.sets = []
        self.props = {}

    def grab(self):
        if self.i >= len(self.script):
            return False
        if self.script[self.i] == "fail":
            self.i += 1
            return False
        return True

    def retrieve(self):
        kind = self.script[self.i]
        self.i += 1
        if kind == "dup" and self.prev is not None:
            return True, self.prev.copy()
        img = self.rng.integers(0, 256, self.shape, dtype=np.uint8)
        self.prev = img
        return True, img

    def set(self, prop, value):
        self.sets.append(prop)
        self.props[prop] = value
        return True

    def get(self, prop):
        return float(self.props.get(prop, -1.0))

    def isOpened(self):
        return True


class FakeClock:
    """Each call advances by the next interval (s); intervals repeat."""

    def __init__(self, intervals, start=100.0):
        self.intervals = list(intervals)
        self.t = start
        self.k = 0

    def __call__(self):
        t = self.t
        self.t += self.intervals[self.k % len(self.intervals)]
        self.k += 1
        return t


class FakeRecorder:
    def __init__(self):
        self.rows = []
        self.events = []

    def camera_frame(self, *row):
        self.rows.append(row)

    def event(self, t, kind, text=""):
        self.events.append((t, kind, text))


def fake_cv2():
    names = ["FPS", "FRAME_WIDTH", "FRAME_HEIGHT", "FOURCC"] + list(C.SETTING_PROPS)
    ns = {f"CAP_PROP_{n}": i for i, n in enumerate(dict.fromkeys(names))}
    ns.update(CAP_DSHOW=700, CAP_MSMF=1400, CAP_V4L2=200, CAP_ANY=0)
    cap = FakeCapture([])
    ns["VideoCapture"] = lambda device, api: cap
    ns["VideoWriter_fourcc"] = lambda *c: sum(ord(ch) << (8 * i) for i, ch in enumerate(c))
    return types.SimpleNamespace(**ns), cap


def run_source(script, intervals, warmup_s=0.0, **kw):
    cap = FakeCapture(script)
    rec = FakeRecorder()
    src = C.CameraSource(cap, rec, warmup_s=warmup_s, clock=FakeClock(intervals), **kw)
    src.run()     # synchronous: the fake capture ends the loop after MAX_FAILED_READS
    return src, rec


class OpenTest(unittest.TestCase):
    def test_dshow_set_order_is_fps_width_height_fourcc(self):
        cv2, cap = fake_cv2()
        _, info = C.open_capture(cv2, C.CameraConfig(backend="dshow"))
        self.assertEqual(cap.sets, [cv2.CAP_PROP_FPS, cv2.CAP_PROP_FRAME_WIDTH,
                                    cv2.CAP_PROP_FRAME_HEIGHT, cv2.CAP_PROP_FOURCC])
        self.assertEqual(info["backend"], "dshow")
        self.assertEqual(info["settings_before"]["FOURCC"], "MJPG")
        self.assertIn("640x480", info["actual"])
        self.assertIn("AUTO_EXPOSURE", info["settings_before"])

    def test_default_backend_per_platform(self):
        self.assertEqual(C.default_backend("win32"), "dshow")
        self.assertEqual(C.default_backend("linux"), "v4l2")
        self.assertEqual(C.default_backend("darwin"), "any")

    def test_fourcc_decoding(self):
        mjpg = sum(ord(ch) << (8 * i) for i, ch in enumerate("MJPG"))
        self.assertEqual(C.decode_fourcc(mjpg), "MJPG")
        self.assertTrue(C.decode_fourcc(22).startswith("0x"))
        self.assertTrue(C.decode_fourcc(-1).startswith("none"))


class MonitorTest(unittest.TestCase):
    def feed(self, fps, seconds=3.0, dup_every=0):
        m = C.UniqueMonitor()
        n = int(fps * seconds)
        for i in range(n):
            m.update(i / fps, dup=bool(dup_every and i % dup_every == 0))
        return m

    def test_normal_camera_no_warning(self):
        m = self.feed(29.9)
        fps, p50 = m.stats()
        self.assertEqual(m.snapshot, (fps, p50))
        self.assertAlmostEqual(fps, 29.9, delta=0.1)
        self.assertAlmostEqual(p50, 1000 / 29.9, delta=0.1)
        self.assertFalse(m.warning())

    def test_dark_scene_20_fps_warns(self):
        self.assertTrue(self.feed(19.96).warning())

    def test_duplicates_lower_unique_fps(self):
        # 30 fps with every second frame a copy = 15 unique fps -> warning.
        m = self.feed(30.0, dup_every=2)
        self.assertAlmostEqual(m.stats()[0], 15.0, delta=0.6)
        self.assertTrue(m.warning())

    def test_no_warning_before_window_full(self):
        self.assertFalse(self.feed(10.0, seconds=1.0).warning())


class SourceTest(unittest.TestCase):
    def test_duplicates_counted_and_not_published(self):
        script = ["new", "dup", "new", "new", "dup", "new"]
        src, rec = run_source(script, [0.001, 0.032])
        self.assertEqual(src.frames, 6)
        self.assertEqual(src.duplicates, 2)
        self.assertEqual([r[3] for r in rec.rows], [False, True, False, False, True, False])
        self.assertEqual(src.latest.seq, 5)
        self.assertFalse(src.latest.dup)
        self.assertIsNotNone(src.error)        # the fake ran out of frames

    def test_timestamps_grab_before_ready(self):
        src, rec = run_source(["new"] * 5, [0.002, 0.031])
        for seq, t_grab, t_ready, dup, warmup, bright in rec.rows:
            self.assertLess(t_grab, t_ready)
            self.assertTrue(0.0 <= bright <= 255.0)
        self.assertEqual([r[0] for r in rec.rows], list(range(5)))

    def test_frame_time_by_backend(self):
        # DSHOW: retrieve() waits for the frame, so t_ready is the arrival.
        src, _ = run_source(["new"] * 3, [0.031, 0.002], backend="dshow")
        self.assertEqual(src.latest.t_frame, src.latest.t_ready)
        src, _ = run_source(["new"] * 3, [0.031, 0.002], backend="v4l2")
        self.assertEqual(src.latest.t_frame, src.latest.t_grab)
        self.assertEqual(C.frame_time_key("dshow"), "t_ready")
        self.assertEqual(C.frame_time_key(None), "t_grab")

    def test_warmup_flag(self):
        src, rec = run_source(["new"] * 40, [0.001, 0.032], warmup_s=0.5)
        warm = [r[4] for r in rec.rows]
        self.assertTrue(warm[0])
        self.assertFalse(warm[-1])
        self.assertEqual(sum(warm), 16)          # 0.5 s / 33 ms

    def test_isolated_failures_are_counted(self):
        src, rec = run_source(["new", "fail", "new"], [0.001, 0.032])
        # One isolated failure, then the end of the script: MAX + 1 in a row stop the thread.
        self.assertEqual(src.failed_reads, 1 + C.MAX_FAILED_READS + 1)
        self.assertEqual(src.frames, 2)

    def test_warning_events_on_slow_camera(self):
        src, rec = run_source(["new"] * 120, [0.001, 0.049])       # 20 fps
        self.assertTrue(src.warning)
        self.assertEqual(rec.events[0][1], "camera_warning_on")

    def test_new_frame_event_and_on_frame(self):
        seen = []
        src, _ = run_source(["new", "dup", "new"], [0.001, 0.032], on_frame=seen.append)
        self.assertEqual([f.seq for f in seen], [0, 2])
        self.assertTrue(src.new_frame.is_set())

    def test_brightness_of_constant_frame(self):
        self.assertEqual(C.brightness(np.full((48, 64, 3), 77, np.uint8)), 77.0)

    def test_warning_text_is_ascii(self):
        C.warning_text(19.96, 48.0).encode("ascii")


class ExposureTest(unittest.TestCase):
    def setUp(self):
        self.cv2 = types.SimpleNamespace(CAP_PROP_AUTO_EXPOSURE=21, CAP_PROP_EXPOSURE=15)
        self.cap = FakeCapture([])
        self.cap.props[15] = -5.0                                  # driver value before the run

    def test_units(self):
        self.assertAlmostEqual(C.exposure_ms(-6), 15.625)
        self.assertAlmostEqual(C.exposure_ms(-7), 7.8125)

    def test_fixed_then_restore_auto(self):
        before = self.cap.get(15)
        r = C.set_exposure(self.cv2, self.cap, "dshow", -7)
        self.assertEqual((r["set_manual"], r["set_value"], r["exposure_read"]), (True, True, -7.0))
        self.assertEqual(self.cap.props[21], 0)                    # Manual flag first, then the value
        self.assertEqual(self.cap.sets, [21, 15])
        back = C.restore_exposure(self.cv2, self.cap, "dshow", "auto", before)
        self.assertTrue(back["restored"])
        self.assertEqual(self.cap.props[21], 1)

    def test_restore_manual_value(self):
        before = self.cap.get(15)
        C.set_exposure(self.cv2, self.cap, "dshow", -6)
        back = C.restore_exposure(self.cv2, self.cap, "dshow", "manual", before)
        self.assertEqual((back["restored"], back["exposure_read"]), (True, -5.0))

    def test_auto_and_other_backends(self):
        r = C.set_exposure(self.cv2, self.cap, "dshow", "auto")
        self.assertTrue(r["set_auto"])
        self.assertNotIn("set_value", r)
        with self.assertRaises(ValueError):
            C.set_exposure(self.cv2, self.cap, "v4l2", -6)
        self.assertEqual(C.restore_exposure(self.cv2, self.cap, "v4l2", "auto", -5.0), {"restored": False})


if __name__ == "__main__":
    unittest.main()
