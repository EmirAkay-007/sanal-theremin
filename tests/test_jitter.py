"""Tests for theremin.jitter and the scenario / UI parts of hand_analysis (Phase 2 B).

Synthetic records with known noise, sines and gaps; no camera, no MediaPipe.
"""

from __future__ import annotations

import math
import unittest

import numpy as np

from theremin import features, hand_analysis as HA, handrec, jitter as J, scenario as S
from theremin.tracking import empty_result

W, H = 640, 480
FPS = 30.0


def hand_landmarks(cx: float, cy: float, size: float) -> np.ndarray:
    """(21, 3) normalized landmarks: palm points around (cx, cy) px, wrist-to-9 = size."""
    px = np.zeros((21, 2))
    px[:] = (cx, cy)
    px[features.WRIST] = (cx, cy + 0.6 * size)
    px[features.MIDDLE_MCP] = (cx, cy - 0.4 * size)
    px[5] = (cx - 0.1 * size, cy - 0.4 * size)
    px[13] = (cx + 0.1 * size, cy - 0.4 * size)
    px[17] = (cx, cy + 0.6 * size)
    # palm centre of these five = (cx, cy) exactly
    px[features.INDEX_TIP] = (cx - 0.1 * size, cy - 1.2 * size)
    lm = np.zeros((21, 3), np.float32)
    lm[:, 0] = px[:, 0] / W
    lm[:, 1] = px[:, 1] / H
    return lm


def record(stages, x_of_t, size_of_t=lambda t: 100.0, missing=lambda t: False, t0=50.0):
    """Recorder + meta for a scenario run: the PITCH hand at x_of_t(t), VOLUME hand fixed."""
    total = sum(s.pause_s + s.duration_s for s in stages) + 2.0
    n = int(total * FPS)
    rec = handrec.HandRecorder(n + 5)
    ev = []
    runner = S.Runner(stages, lambda t, k, txt: ev.append({"t": t, "kind": k, "text": txt}))
    runner.start(t0)
    for i in range(n):
        t = t0 + i / FPS
        runner.update(t)
        rec.camera_frame(i, t - 0.03, t, False, False, 100.0)
        r = empty_result()
        if missing(t):
            r.landmarks[0] = hand_landmarks(150.0, 300.0, 100.0)
            r = r._replace(n=1)
            roles = [features.ROLE_VOLUME]
        else:
            r.landmarks[0] = hand_landmarks(150.0, 300.0, 100.0)
            r.landmarks[1] = hand_landmarks(x_of_t(t), 250.0, size_of_t(t))
            r = r._replace(n=2)
            roles = [features.ROLE_VOLUME, features.ROLE_PITCH]
        rec.tracker_frame(i, t + 0.001, t + 0.002, t + 0.014, t + 0.015, i * 33, False, r, roles, False)
        rec.shown(i, t + 0.02)
    meta = {"camera": {"backend": "dshow"}, "size": [W, H], "events": ev,
            "scenario": {"name": "x", "stages": [list(s) for s in stages]}}
    return rec.arrays(), meta


class SignalTest(unittest.TestCase):
    def test_sigma_hf_removes_slow_drift(self):
        t = np.arange(0, 30, 1 / FPS)
        rng = np.random.default_rng(1)
        noise = rng.normal(0, 1.0, t.size)
        drift = 20.0 * np.sin(2 * np.pi * 0.05 * t)          # 0.05 Hz, far below 1 Hz
        self.assertAlmostEqual(J.sigma_hf(noise + drift), J.sigma_hf(noise), delta=0.05)
        self.assertGreater(J.sigma_detrended(noise + drift), 5.0)
        self.assertAlmostEqual(J.sigma_hf(noise), 1.0, delta=0.06)

    def test_welch_amplitude_of_a_sine(self):
        t = np.arange(0, 20, 1 / FPS)
        x = 3.0 * np.sin(2 * np.pi * 5.5 * t)
        f, p = J.welch(x)
        self.assertAlmostEqual(f[1] - f[0], 0.25)
        self.assertAlmostEqual(math.sqrt(2 * J.band_power(f, p, 4.5, 6.5)), 3.0, delta=0.01)
        self.assertEqual(float(f[np.argmax(p)]), 5.5)

    def test_welch_total_power_of_noise(self):
        x = np.random.default_rng(2).normal(0, 2.0, 3000)
        f, p = J.welch(x)
        self.assertAlmostEqual(J.band_power(f, p, 0, 16), 4.0, delta=0.4)

    def test_resample_reports_gaps(self):
        t = np.arange(0, 10, 1 / FPS)
        x = t.copy()
        x[(t > 4) & (t < 4.5)] = np.nan
        g, det, gap = J.resample(t, x, 1.0, 9.0)
        self.assertAlmostEqual(gap, 0.533, delta=0.04)
        self.assertLess(det, 0.95)
        np.testing.assert_allclose(g, np.arange(1.0, 9.0, 1 / FPS), atol=1e-9)    # bridged linearly
        self.assertEqual(J.resample(t, np.full(t.size, np.nan), 1, 9)[0], None)


class StillScenarioTest(unittest.TestCase):
    def test_noise_levels_ratio_and_cents(self):
        stages = S.build("still", ("a0", "a2", "aB"), reps=2, seconds=12.0)
        rng = np.random.default_rng(3)
        ref = {}

        def x_of_t(t):
            k = round(t * FPS)
            if k not in ref:
                # a0 quiet (0.8 px), a2 noisy (2 px); the stage is known from the time
                name = which(t)
                ref[k] = 480.0 + rng.normal(0, 0.8 if name == "a0" else 2.0)
            return ref[k]

        starts = []
        t = 50.0 + max(stages[0].pause_s, S.FIRST_PAUSE_S)
        for s in stages:
            if s is not stages[0]:
                t += s.pause_s
            starts.append((t, t + s.duration_s, s.kind))
            t += s.duration_s

        def which(t):
            for a, b, kind in starts:
                if a <= t < b:
                    return kind
            return "pause"

        def size_of_t(t):
            for a, b, kind in starts:
                if kind == "aB" and a <= t < b:
                    return 80.0 + 40.0 * (t - a) / (b - a)        # 80 -> 120 px
            return 100.0

        a, meta = record(stages, x_of_t, size_of_t)
        s = HA.summarize(a, meta)
        sc = s["scenario"]
        self.assertEqual([st["name"] for st in sc["stages"]], [st.name for st in stages])
        k = sc["still"]["kinds"]
        self.assertAlmostEqual(k["a0"]["palm_x"]["mean"], 0.8, delta=0.1)
        self.assertAlmostEqual(k["a2"]["palm_x"]["mean"], 2.0, delta=0.25)
        # All palm points move together here: single point / palm = 1.
        self.assertAlmostEqual(k["a2"]["ratio_p9_x"]["mean"], 1.0, delta=0.01)
        self.assertAlmostEqual(k["a2"]["palm_x_cents"][0.625], k["a2"]["palm_x"]["mean"] * 9.0, places=6)
        self.assertAlmostEqual(k["a2"]["palm_x_cents"][0.5], k["a2"]["palm_x"]["mean"] * 11.25, places=6)
        self.assertAlmostEqual(k["a2"]["palm_x_tremor"],
                               math.sqrt(k["a2"]["palm_x"]["mean"] ** 2 - k["a0"]["palm_x"]["mean"] ** 2),
                               places=9)
        r = sc["still"]["size_range"]
        self.assertAlmostEqual(r["p5"], 82.0, delta=0.5)
        self.assertAlmostEqual(r["p95"], 118.0, delta=0.5)
        checks = {h: ok for h, _, ok in sc["still"]["checks"]}
        self.assertTrue(checks["H1"])
        self.assertTrue(checks["H2"])
        self.assertFalse(checks["H4"])               # 2 px = 18 cent
        text = HA.format_summary(s, meta)
        self.assertIn("Scenario a", text)
        self.assertIn("H4: a2", text)
        text.encode("ascii")

    def test_gap_is_reported(self):
        stages = [S.Stage("a2.1", "a2", 10.0, "t", 5.0)]
        a, meta = record(stages, lambda t: 480.0 + 0.1 * math.sin(40 * t),
                         missing=lambda t: 60.0 < t < 60.5)
        st = J.analyze(a, meta, "t_ready")["stages"][0]["stats"]
        self.assertGreater(st["max_gap_s"], 0.45)
        self.assertLess(st["detection"], 0.96)
        self.assertIn("NOTE: detection", J.format_scenario(J.analyze(a, meta, "t_ready")))


class VibratoScenarioTest(unittest.TestCase):
    def test_peak_amplitude_and_level_over_steady(self):
        stages = S.build("vibrato", reps=2)
        vib_windows = []
        t = 50.0 + max(stages[0].pause_s, S.FIRST_PAUSE_S)
        for s in stages:
            if s is not stages[0]:
                t += s.pause_s
            if s.kind == "vib":
                vib_windows.append((t, t + s.duration_s))
            t += s.duration_s
        rng = np.random.default_rng(4)

        def x_of_t(t):
            on = any(a <= t < b for a, b in vib_windows)
            return 480.0 + (2.0 * math.sin(2 * math.pi * 5.0 * t) if on else 0.0) + rng.normal(0, 0.2)

        a, meta = record(stages, x_of_t)
        vb = HA.summarize(a, meta)["scenario"]["vibrato"]
        self.assertEqual(len(vb["rounds"]), 2)
        for r in vb["rounds"]:
            self.assertAlmostEqual(r["palm"]["peak_hz"], 5.0, delta=0.26)
            self.assertAlmostEqual(r["palm"]["amplitude_cents"], 18.0, delta=1.0)   # 2 px * 9 cent/px
            self.assertGreater(r["palm"]["db_over_steady"], 15.0)
        self.assertTrue(all(ok for _, _, ok in vb["checks"]))


class UiSummaryTest(unittest.TestCase):
    def test_stall_and_unshown_frames(self):
        stages = [S.Stage("x.1", "x", 5.0, "t", 5.0)]
        a, meta = record(stages, lambda t: 480.0)
        t = a["t_ready"]
        ui = np.arange(t[0], t[-1], 0.005)
        stall = (ui > t[100]) & (ui < t[100] + 0.5)
        ui = ui[~stall]
        a["t_shown"][101:115] = np.nan            # results ready during the stall were never shown
        a["t_shown"][200] = np.nan                # one lost elsewhere
        u = HA.ui_summary(ui, a)
        self.assertEqual(u["stalls"], 1)
        self.assertAlmostEqual(u["stall_max_ms"], 500.0, delta=6.0)
        self.assertEqual(u["unshown"], 15)
        self.assertEqual(u["unshown_in_stalls"], 14)
        a["ui_t"] = ui
        text = HA.format_summary(HA.summarize(a, meta), meta)
        self.assertIn("UI stalls     : 1 > 100 ms", text)
        self.assertIn("VALID", text)


class CameraAdditionsTest(unittest.TestCase):
    def test_interval_steps(self):
        x = np.array([33.0, 34.0, 33.5, 40.2, 49.0, 67.0, 101.0, 33.4])
        st = HA.interval_steps(x)
        self.assertEqual(list(st), ["33.3", "40.0", "50.0", "66.7", "100.0"])
        self.assertAlmostEqual(st["33.3"], 4 / 8)
        self.assertAlmostEqual(sum(st.values()), 1.0)
        self.assertEqual(HA.interval_steps(np.array([np.nan])), {})

    def test_brightness_flicker_peak(self):
        # 100 Hz flicker seen at 30 fps aliases to 10 Hz (H10).
        t = np.arange(0, 20, 1 / FPS)
        b = 100.0 + 1.5 * np.sin(2 * np.pi * 10.0 * t)
        bs = HA.brightness_spectrum(t, b)
        self.assertAlmostEqual(bs["peak_hz"], 10.0, delta=0.26)
        self.assertAlmostEqual(bs["rms_8_12"], 1.5 / math.sqrt(2), delta=0.02)


class CompareTest(unittest.TestCase):
    def run_row(self, label, a2_noise):
        stages = S.build("compare", ("a0", "a2"), reps=1, seconds=12.0)
        rng = np.random.default_rng(5)
        t = 50.0 + max(stages[0].pause_s, S.FIRST_PAUSE_S) + stages[0].duration_s + stages[1].pause_s
        a2 = (t, t + stages[1].duration_s)
        a, meta = record(stages, lambda t: 480.0 + rng.normal(0, a2_noise if a2[0] <= t < a2[1] else 0.5))
        meta["label"] = label
        return HA.run_metrics(HA.summarize(a, meta), meta)

    def test_rules_and_missing_values(self):
        base = self.run_row("640", 2.0)
        better = self.run_row("lower", 1.2)
        rules = dict((r, ok) for r, _, ok in HA.compare_rules(base, better))
        self.assertTrue(rules["rule c (resolution)"])
        self.assertTrue(rules["rule d (exposure)"])
        worse = dict((r, ok) for r, _, ok in HA.compare_rules(base, self.run_row("higher", 3.0)))
        self.assertFalse(worse["rule c (resolution)"])
        self.assertFalse(worse["rule d (exposure)"])
        free = dict(base, label="free", a2_cents=math.nan, a2_detection=math.nan)
        text = HA.format_compare([base, free])
        self.assertIn("rule c (resolution): a2 jitter x- ", text)
        self.assertNotIn("nan", text)
        self.assertIn("-> -", text)
        text.encode("ascii")


if __name__ == "__main__":
    unittest.main()
