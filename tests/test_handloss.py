"""Tests for theremin.handloss (Phase 2 B, scenario e): losses, labels, roles, IN delays.

Synthetic records with scripted hands; no camera, no MediaPipe.
"""

from __future__ import annotations

import unittest

import numpy as np

from theremin import features, hand_analysis as HA, handloss as L, handrec, scenario as S
from theremin.tracking import empty_result

from test_jitter import FPS, H, W, hand_landmarks

P, V = features.ROLE_PITCH, features.ROLE_VOLUME
R, LF = features.LABEL_RIGHT, features.LABEL_LEFT


def record(stages, hands_of_t, t0=50.0):
    """hands_of_t(t) -> [(x_px, role, label)], at most two hands; the Runner gives the events."""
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
        hands = hands_of_t(t)
        for k, (x, _, label) in enumerate(hands):
            r.landmarks[k] = hand_landmarks(x, 250.0, 100.0)
            r.labels[k] = label
        r = r._replace(n=len(hands))
        rec.tracker_frame(i, t + 0.001, t + 0.002, t + 0.014, t + 0.015, i * 33, False, r,
                          [role for _, role, _ in hands], False)
        rec.shown(i, t + 0.02)
    meta = {"camera": {"backend": "dshow"}, "size": [W, H], "events": ev,
            "scenario": {"name": "loss", "stages": [list(s) for s in stages]}}
    return rec.arrays(), meta


def stage_window(stages, name, t0=50.0):
    t = t0 + max(stages[0].pause_s, S.FIRST_PAUSE_S)
    for s in stages:
        if s is not stages[0]:
            t += s.pause_s
        if s.name == name:
            return t, t + s.duration_s
        t += s.duration_s
    raise KeyError(name)


class LossesTest(unittest.TestCase):
    def test_runs_without_the_hand(self):
        t = np.arange(10) / FPS
        present = np.array([0, 1, 1, 0, 0, 1, 1, 0, 1, 0], bool)
        ls = L.losses(t, present)
        # A run before the first frame with the hand and one still open at the end are left out.
        self.assertEqual(len(ls), 2)
        self.assertAlmostEqual(ls[0][1], 2 / FPS)
        self.assertAlmostEqual(ls[1][1], 1 / FPS)

    def test_match_by_palm_centre(self):
        prev = np.array([[150.0, 250.0], [480.0, 250.0]])
        cur = np.array([[485.0, 250.0], [152.0, 251.0]])         # same hands, slots swapped
        self.assertEqual(sorted(L._match(prev, cur, 128.0)), [(0, 1), (1, 0)])
        far = np.array([[400.0, 250.0], [np.nan, np.nan]])
        self.assertEqual(L._match(prev, far, 50.0), [])
        self.assertEqual(L._match(prev, far, 128.0), [(1, 0)])


class ScenarioETest(unittest.TestCase):
    def test_losses_flips_switches_and_in_delays(self):
        stages = [S.Stage("e1", "e1", 20.0, "t", 5.0),
                  S.Stage("e4", "e4", 10.0, "t", 5.0, ("OUT", "IN"), 2.0)]
        e1 = stage_window(stages, "e1")
        e4 = stage_window(stages, "e4")

        def hands(t):
            out = [(150.0, V, LF)]
            u = t - e1[0]
            if 0.0 <= u < 20.0:
                if 3.0 <= u < 3.06:                    # 2 frames gone: short loss (held)
                    return out
                if 8.0 <= u < 8.5:                     # long loss (release)
                    return out
                label = LF if 12.0 <= u < 12.3 else R  # label flip and back
                if 15.0 <= u < 15.1:                   # assignment flips with the hand in place
                    return [(150.0, P, LF), (480.0, V, label)]
                return out + [(480.0, P, label)]
            v = t - e4[0]
            if 0.0 <= v < 10.0:
                gone = any(a <= v < a + 2.3 for a in (2.0, 6.0))    # OUT at 2 / 6, IN at 4 / 8, back +0.3 s
                return out if gone else out + [(480.0, P, R)]
            return out + [(480.0, P, R)]

        a, meta = record(stages, hands)
        s = HA.summarize(a, meta)
        loss = s["scenario"]["loss"]
        by = {st["name"]: st for st in loss["stages"]}
        p = by["e1"]["pitch"]
        self.assertEqual((p["short"], p["long"]), (1, 1))
        self.assertAlmostEqual(p["long_max_s"], 0.5, delta=1.5 / FPS)
        self.assertEqual(by["e1"]["volume"]["long"], 0)
        self.assertEqual(by["e1"]["label_flips"], 2)
        self.assertEqual(by["e1"]["role_switches"], 4)          # both hands, there and back
        self.assertEqual(by["e1"]["mismatch_events"], 2)        # the flip and the switch
        d = by["e4"]["in_delays"]
        self.assertEqual(len(d), 2)
        for x in d:
            self.assertAlmostEqual(x, 0.3, delta=1.5 / FPS)
        checks = [(text, ok) for h, text, ok in loss["checks"]]
        self.assertIn(("e1: label flips 2 >= 1", True), checks)
        self.assertIn(("e1: role (screen half) switches 4 == 0", False), checks)
        text = HA.format_summary(s, meta)
        self.assertIn("Scenario e", text)
        self.assertIn("e4 IN cue -> first PITCH frame", text)
        self.assertNotIn("Scenario a", text)
        text.encode("ascii")


if __name__ == "__main__":
    unittest.main()
