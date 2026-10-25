"""Hardware-free tests for theremin.handrec, theremin.gilpulse and theremin.hand_analysis."""

from __future__ import annotations

import math
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

from theremin import features, hand_analysis as HA, handrec, tracking
from theremin.gilpulse import GilPulse, PulseSchedule


def result(n, x=(0.2, 0.8)):
    r = tracking.empty_result()
    lm = r.landmarks
    labels = r.labels
    for i in range(n):
        lm[i] = 0.5
        lm[i, :, 0] = x[i]
        labels[i] = features.LABEL_LEFT if x[i] < 0.5 else features.LABEL_RIGHT
    return r._replace(n=n)


def synthetic_run(n_frames=300, fps=30.0, dup_every=0, warm=30, infer_s=0.012, skip_every=0, hands=2):
    """A recorder filled like a live run: camera rows, tracker rows, shown times."""
    rec = handrec.HandRecorder(n_frames + 10)
    t0 = 1000.0
    for i in range(n_frames):
        tg = t0 + i / fps
        dup = bool(dup_every and i % dup_every == 1)
        rec.camera_frame(i, tg, tg + 0.002, dup, i < warm, 120.0)
        if dup or (skip_every and i % skip_every == 3):
            continue
        r = result(hands)
        roles = [features.ROLE_VOLUME, features.ROLE_PITCH][:hands]
        rec.tracker_frame(i, tg + 0.003, tg + 0.004, tg + 0.004 + infer_s, tg + 0.0045 + infer_s,
                          int((tg - t0) * 1000), False, r, roles, False)
        rec.shown(i, tg + 0.025)
    return rec


class RecorderTest(unittest.TestCase):
    def test_rows_and_overflow(self):
        rec = handrec.HandRecorder(3)
        for i in range(5):
            rec.camera_frame(i, float(i), float(i) + 0.001, False, False, 1.0)
        self.assertEqual(rec.n, 3)
        self.assertEqual(rec.overflow, 2)
        a = rec.arrays()
        self.assertEqual(a["t_grab"].shape, (3,))
        self.assertFalse(a["processed"].any())

    def test_shown_only_first_time(self):
        rec = handrec.HandRecorder(2)
        rec.shown(0, 1.0)
        rec.shown(0, 2.0)
        self.assertEqual(rec.a["t_shown"][0], 1.0)

    def test_save_load_roundtrip(self):
        rec = synthetic_run(50, warm=5)
        rec.event(1000.5, "camera_warning_on", "x")
        with tempfile.TemporaryDirectory() as d:
            base = handrec.save(Path(d) / "sub" / "hands_test", rec.arrays(),
                                {"events": rec.events, "value": np.float32(1.5), "path": Path(d)})
            a, meta = handrec.load(base.with_suffix(".npz"))
        self.assertEqual(meta["format"], handrec.FORMAT)
        self.assertEqual(meta["value"], 1.5)
        np.testing.assert_array_equal(a["landmarks"], rec.arrays()["landmarks"])
        self.assertEqual(meta["events"][0]["kind"], "camera_warning_on")

    def test_load_swaps_raw_labels_of_old_records(self):
        # Before the handedness fix the record held MediaPipe's raw labels:
        # on mirrored frames the PITCH hand (slot 1) was labelled Left.
        rec = synthetic_run(40, warm=0)
        raw = rec.arrays()
        raw["labels"] = np.where(raw["labels"] >= 0, 1 - raw["labels"], raw["labels"]).astype(np.int8)
        self.assertEqual(HA.detection_summary(raw)["label_role_disagree_hands"], 80)
        with tempfile.TemporaryDirectory() as d:
            old = handrec.save(Path(d) / "old", raw, {"tool": "faz2-a-1", "tracker": {"mirror": True}})
            new = handrec.save(Path(d) / "new", rec.arrays(),
                               {"tracker": {"mirror": True, "labels": "user-hand"}})
            a_old, m_old = handrec.load(old)
            a_new, m_new = handrec.load(new)
        self.assertIn("labels_converted", m_old)
        self.assertNotIn("labels_converted", m_new)
        np.testing.assert_array_equal(a_old["labels"], rec.arrays()["labels"])
        np.testing.assert_array_equal(a_new["labels"], rec.arrays()["labels"])
        self.assertEqual(HA.detection_summary(a_old)["label_role_disagree_hands"], 0)

    def test_load_rejects_other_format(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d) / "x"
            np.savez(base.with_suffix(".npz"), a=np.zeros(1))
            base.with_suffix(".json").write_text('{"format": "other"}')
            with self.assertRaises(ValueError):
                handrec.load(base)


class AnalysisTest(unittest.TestCase):
    def test_camera_summary_unique(self):
        a = synthetic_run(330, dup_every=10, warm=30).arrays()
        c = HA.camera_summary(a)
        self.assertEqual(c["frames"], 300)
        self.assertEqual(c["duplicates"], 30)
        self.assertAlmostEqual(c["fps"], 30.0, places=3)
        self.assertAlmostEqual(c["unique_fps"], 27.0, delta=0.2)
        self.assertAlmostEqual(c["unique_p50_ms"], 1000 / 30, delta=0.01)
        self.assertAlmostEqual(c["unique_max_ms"], 2000 / 30, delta=0.01)

    def test_timing_summary(self):
        t = HA.timing_summary(synthetic_run(200).arrays())
        self.assertEqual(t["processed"], 170)
        self.assertAlmostEqual(t["inference"]["p50"], 12.0, places=6)
        self.assertAlmostEqual(t["retrieve"]["p50"], 2.0, places=6)
        self.assertAlmostEqual(t["wait"]["p50"], 1.0, places=6)
        self.assertAlmostEqual(t["prepare"]["p50"], 1.0, places=6)
        self.assertAlmostEqual(t["frame_to_result"]["p50"], 16.5, places=6)
        self.assertAlmostEqual(t["frame_to_shown"]["p50"], 25.0, places=6)
        self.assertEqual(t["inference_by_hands"][2]["n"], 170)
        self.assertEqual(t["skipped"], 0)

    def test_dshow_frame_time_is_t_ready(self):
        # DSHOW: grab() returns at once, retrieve() waits for the frame; the
        # frame arrived at t_ready, so frame -> result leaves the wait out.
        a = synthetic_run(200).arrays()
        self.assertEqual(HA.frame_key({"camera": {"backend": "dshow"}}), "t_ready")
        self.assertEqual(HA.frame_key({"camera": {"backend": "v4l2"}}), "t_grab")
        self.assertEqual(HA.frame_key({}), "t_grab")                    # replay records
        self.assertEqual(HA.frame_key({"frame_time": "t_grab", "camera": {"backend": "dshow"}}),
                         "t_grab")
        t = HA.timing_summary(a, "t_ready")
        self.assertAlmostEqual(t["frame_to_result"]["p50"], 14.5, places=6)
        self.assertAlmostEqual(t["frame_to_shown"]["p50"], 23.0, places=6)
        s = HA.summarize(a, {"camera": {"backend": "dshow"}})
        self.assertEqual(s["timing"]["frame_time"], "t_ready")
        text = HA.format_summary(s, {"camera": {"backend": "dshow"}})
        self.assertIn("wait for frame", text)
        self.assertNotIn("decode", text)

    def test_skipped_counts_unique_frames_not_taken(self):
        t = HA.timing_summary(synthetic_run(200, skip_every=10).arrays())
        # i % 10 == 3 for 30 <= i < 200 -> 17 frames
        self.assertEqual(t["skipped"], 17)

    def test_detection_summary_and_label_disagreement(self):
        rec = synthetic_run(60, warm=0, hands=2)
        d = HA.detection_summary(rec.arrays())
        self.assertEqual(d["hands_2"], 1.0)
        self.assertEqual(d["pitch_present"], 1.0)
        self.assertEqual(d["label_role_disagree_hands"], 0)
        # Flip the label of the pitch hand in 6 frames.
        rec.a["labels"][:6, 1] = features.LABEL_LEFT
        d = HA.detection_summary(rec.arrays())
        self.assertEqual(d["label_role_disagree_hands"], 6)
        self.assertEqual(d["hands_seen"], 120)

    def test_warning_seconds(self):
        ev = [{"t": 1.0, "kind": "camera_warning_on"}, {"t": 3.5, "kind": "camera_warning_off"},
              {"t": 9.0, "kind": "camera_warning_on"}]
        self.assertAlmostEqual(HA.warning_seconds(ev, 10.0), 3.5)
        self.assertEqual(HA.warning_seconds([], 10.0), 0.0)

    def test_pulse_inside_outside_and_ab(self):
        rec = synthetic_run(200, warm=0, infer_s=0.012)
        a = rec.arrays()
        # Wake-ups every 2 ms; those inside an inference are 10 ms late (GIL held).
        ts = np.arange(1000.0, 1000.0 + 200 / 30, 0.002)
        k = np.searchsorted(a["t_inf0"], ts) - 1
        inside = (k >= 0) & (a["t_inf1"][np.clip(k, 0, None)] > ts)
        late = np.where(inside, 0.010, 0.0001)
        sched = PulseSchedule("ab", 1000.0, 1.0)
        p = HA.pulse_summary(ts, late, a, sched)
        self.assertAlmostEqual(p["inside"]["p50"], 10.0, places=3)
        self.assertAlmostEqual(p["outside"]["p50"], 0.1, places=3)
        self.assertAlmostEqual(p["inside_fraction"], 12 / 33.33, delta=0.05)
        self.assertGreater(p["inference_pulse_on"]["n"], 0)
        self.assertGreater(p["inference_pulse_off"]["n"], 0)

    def test_summarize_and_format(self):
        rec = synthetic_run(120)
        a = rec.arrays()
        meta = {"events": [], "camera": {"backend": "dshow", "requested": "MJPG 640x480 30",
                                         "actual": "MJPG 640x480 30"}}
        s = HA.summarize(a, meta, (np.array([1001.0]), np.array([0.0002])), PulseSchedule("on"))
        text = HA.format_summary(s, meta)
        self.assertIn("inference", text)
        self.assertIn("GIL pulse (on)", text)
        text.encode("ascii")

    def test_empty_run_does_not_crash(self):
        a = handrec.HandRecorder(5).arrays()
        s = HA.summarize(a, {"events": []})
        self.assertEqual(s["camera"]["frames"], 0)
        HA.format_summary(s, {})


class PulseTest(unittest.TestCase):
    def test_schedule(self):
        s = PulseSchedule("ab", 10.0, 2.0)
        self.assertTrue(s.enabled_at(10.5))
        self.assertFalse(s.enabled_at(12.5))
        self.assertTrue(s.enabled_at(14.1))
        np.testing.assert_array_equal(s.enabled_at(np.array([10.5, 12.5])), [True, False])
        self.assertTrue(PulseSchedule("on").enabled_at(0.0))
        self.assertFalse(PulseSchedule("off").enabled_at(0.0))

    def test_pulse_records_lateness(self):
        p = GilPulse(PulseSchedule("on"), capacity=50)
        p.start()
        time.sleep(0.2)
        p.stop()
        p.join()
        t, late = p.arrays()
        self.assertEqual(t.size, 50)
        self.assertGreater(p.dropped, 0)
        self.assertTrue(np.all(late > -0.0005))

    def test_off_starts_no_loop(self):
        p = GilPulse(PulseSchedule("off"), capacity=10)
        p.start()
        p.join(1.0)
        self.assertFalse(p.is_alive())
        self.assertEqual(p.n, 0)

    def test_bad_mode(self):
        with self.assertRaises(ValueError):
            GilPulse(PulseSchedule("sometimes"), capacity=1)


if __name__ == "__main__":
    unittest.main()
