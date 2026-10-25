"""Tests for theremin.tracking (Phase 2).

Timestamps and result conversion use fake objects. The real HandLandmarker
runs when the model file is present (python scripts/fetch_model.py) and
mediapipe imports; otherwise those tests are skipped. They check the API
and the threading behaviour on synthetic images, not timings: the cloud CPU
is not the Windows laptop.
"""

from __future__ import annotations

import threading
import time
import types
import unittest

import numpy as np

from theremin import features, model, tracking
from theremin.gilpulse import GilPulse, PulseSchedule

try:
    import cv2
except ImportError:
    cv2 = None

try:
    model.verify()
    import mediapipe  # noqa: F401
    HAVE_TRACKER = cv2 is not None
except (model.ModelError, ImportError, OSError):
    HAVE_TRACKER = False


def fake_result(hands):
    """hands: list of (label, score, (21, 3) array)."""
    lm = [[types.SimpleNamespace(x=p[0], y=p[1], z=p[2]) for p in arr] for _, _, arr in hands]
    hd = [[types.SimpleNamespace(category_name=lab, score=sc)] for lab, sc, _ in hands]
    return types.SimpleNamespace(hand_landmarks=lm, handedness=hd)


class TimestampTest(unittest.TestCase):
    def test_ms_since_t0_rounded(self):
        m = tracking.TimestampMapper(10.0)
        self.assertEqual(m.map(10.0334), (33, False))
        self.assertEqual(m.map(10.0667), (67, False))

    def test_repeat_is_bumped_and_counted(self):
        m = tracking.TimestampMapper(0.0)
        m.map(0.0331)
        self.assertEqual(m.map(0.0332), (34, True))
        self.assertEqual(m.map(0.0100), (35, True))     # never backwards
        self.assertEqual(m.bumps, 2)


class ResultTest(unittest.TestCase):
    def test_two_hands(self):
        a = np.random.default_rng(0).uniform(0, 1, (21, 3))
        b = np.random.default_rng(1).uniform(0, 1, (21, 3))
        r = tracking.result_to_arrays(fake_result([("Left", 0.9, a), ("Right", 0.8, b)]))
        self.assertEqual(r.n, 2)
        np.testing.assert_allclose(r.landmarks[1], b, rtol=1e-6)
        self.assertEqual(list(r.labels), [features.LABEL_LEFT, features.LABEL_RIGHT])
        self.assertAlmostEqual(float(r.scores[0]), 0.9, places=6)

    def test_mirrored_labels_are_swapped(self):
        # Session O1 (mediapipe 1.1.0, mirrored frames): the right hand came
        # back "Left", the left hand "Right". The record must name the user's hand.
        self.assertTrue(tracking.MIRRORED_LABELS_SWAPPED)
        self.assertTrue(tracking.swaps_labels(True))
        self.assertFalse(tracking.swaps_labels(False))
        a = np.zeros((21, 3))
        raw = fake_result([("Left", 0.87, a), ("Right", 0.98, a)])
        r = tracking.result_to_arrays(raw, swap=True)
        self.assertEqual(list(r.labels), [features.LABEL_RIGHT, features.LABEL_LEFT])
        self.assertAlmostEqual(float(r.scores[0]), 0.87, places=6)    # score stays with its hand
        r = tracking.result_to_arrays(fake_result([("Left", 0.9, a)]), swap=True)
        self.assertEqual(list(r.labels), [features.LABEL_RIGHT, features.LABEL_NONE])
        self.assertEqual(tracking.swap_label(features.LABEL_NONE), features.LABEL_NONE)

    def test_empty_slots_are_nan(self):
        r = tracking.result_to_arrays(fake_result([("Right", 0.7, np.zeros((21, 3)))]))
        self.assertEqual(r.n, 1)
        self.assertTrue(np.isnan(r.landmarks[1]).all())
        self.assertEqual(int(r.labels[1]), features.LABEL_NONE)
        self.assertEqual(tracking.result_to_arrays(fake_result([])).n, 0)


@unittest.skipIf(cv2 is None, "needs OpenCV")
class PrepareTest(unittest.TestCase):
    def test_mirror_and_rgb(self):
        img = np.zeros((4, 6, 3), np.uint8)
        img[0, 0] = (255, 0, 0)                        # blue in BGR, top left
        view, rgb = tracking.prepare(cv2, img, mirror=True)
        self.assertEqual(tuple(view[0, 5]), (255, 0, 0))  # now top right
        self.assertEqual(tuple(rgb[0, 5]), (0, 0, 255))   # RGB order
        view, _ = tracking.prepare(cv2, img, mirror=False)
        self.assertEqual(tuple(view[0, 0]), (255, 0, 0))


@unittest.skipUnless(HAVE_TRACKER, "needs models/hand_landmarker.task and mediapipe")
class RealTrackerTest(unittest.TestCase):
    def test_video_mode_on_blank_frames(self):
        frame = np.full((480, 640, 3), 128, np.uint8)
        with tracking.HandTracker() as t:
            info = t.info()
            self.assertEqual(info["running_mode"], "video")
            self.assertEqual(info["model_sha256"], model.MODEL_SHA256)
            self.assertEqual(info["labels"], tracking.LABEL_CONVENTION)
            self.assertTrue(info["labels_swapped"])
            for k in range(3):
                _, rgb = tracking.prepare(cv2, frame)
                r = t.detect(rgb, 33 * k)
                self.assertEqual(r.n, 0)

    def test_inference_releases_the_gil(self):
        # A 1 ms pulse thread keeps waking up during inference: lateness of the
        # wake-ups inside an inference stays far below the inference time.
        frame = np.random.default_rng(0).integers(0, 256, (480, 640, 3), dtype=np.uint8)
        with tracking.HandTracker(config=tracking.TrackerConfig(running_mode="image")) as t:
            _, rgb = tracking.prepare(cv2, frame)
            t.detect(rgb, 0)                            # first call initializes
            pulse = GilPulse(PulseSchedule("on"), capacity=20000)
            pulse.start()
            spans = []
            for _ in range(10):
                t0 = time.perf_counter()
                t.detect(rgb, 0)
                spans.append((t0, time.perf_counter()))
            pulse.stop()
            pulse.join()
        ts, late = pulse.arrays()
        inside = np.zeros(ts.size, bool)
        for a, b in spans:
            inside |= (ts >= a) & (ts + 0.001 + late <= b)
        infer_ms = np.median([b - a for a, b in spans]) * 1000.0
        self.assertGreater(inside.sum(), 10)
        self.assertLess(np.median(late[inside]) * 1000.0, max(2.0, 0.2 * infer_ms))

    def test_live_stream_delivers_by_timestamp(self):
        frame = np.full((480, 640, 3), 90, np.uint8)
        with tracking.HandTracker(config=tracking.TrackerConfig(running_mode="live_stream")) as t:
            _, rgb = tracking.prepare(cv2, frame)
            for k in range(3):
                t.submit(rgb, 100 + 40 * k)
                time.sleep(0.15)
            deadline = time.time() + 5
            got = []
            while time.time() < deadline and len(got) < 3:
                got += t.take_async()
                time.sleep(0.05)
        self.assertEqual(sorted(ts for ts, _, _ in got), [100, 140, 180])


if __name__ == "__main__":
    unittest.main()
