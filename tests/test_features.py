"""Hardware-free tests for theremin.features (Phase 2): synthetic landmark arrays."""

from __future__ import annotations

import math
import unittest

import numpy as np

from theremin import features as F
from theremin.mapping import PitchMap, VolumeMap


def synthetic_hand(cx: float, cy: float, scale: float = 0.1, rng=None, noise: float = 0.0) -> np.ndarray:
    """(21, 3) normalized landmarks: wrist below, MCPs in a row above it."""
    lm = np.zeros((21, 3))
    lm[:, 0] = cx
    lm[:, 1] = cy
    lm[0, 1] = cy + scale                              # wrist
    for k, dx in zip((5, 9, 13, 17), (-0.03, -0.01, 0.01, 0.03)):
        lm[k, 0] = cx + dx
        lm[k, 1] = cy
    for k in range(1, 21):
        if k not in (5, 9, 13, 17):
            lm[k, 1] = cy - 0.05
    if rng is not None:
        lm[:, :2] += rng.normal(0.0, noise, (21, 2))
    return lm


class PixelTest(unittest.TestCase):
    def test_to_px_scales_x_by_width_and_y_by_height(self):
        lm = np.array([[0.5, 0.25, 0.1]] * 21)
        px = F.to_px(lm, 640, 480)
        self.assertEqual(px.shape, (21, 2))
        np.testing.assert_allclose(px[0], [320.0, 120.0])

    def test_palm_center_is_mean_of_wrist_and_mcps(self):
        rng = np.random.default_rng(1)
        px = rng.uniform(0, 640, (21, 2))
        np.testing.assert_allclose(F.palm_center(px), px[[0, 5, 9, 13, 17]].mean(axis=0))

    def test_palm_center_batched(self):
        px = np.random.default_rng(2).uniform(0, 640, (7, 2, 21, 2))
        self.assertEqual(F.palm_center(px).shape, (7, 2, 2))

    def test_hand_size_is_wrist_to_middle_mcp_in_pixels(self):
        # 0.1 of the height at 480 px = 48 px, not 0.1 of the width.
        lm = synthetic_hand(0.5, 0.5, scale=0.1)
        lm[9, 0] = 0.5
        px = F.to_px(lm, 640, 480)
        self.assertAlmostEqual(float(F.hand_size(px)), 48.0)


class RoleTest(unittest.TestCase):
    def test_one_hand_by_half(self):
        roles, conflict = F.assign_roles([500.0], 640)
        self.assertEqual(list(roles), [F.ROLE_PITCH])
        self.assertFalse(conflict)
        roles, _ = F.assign_roles([100.0], 640)
        self.assertEqual(list(roles), [F.ROLE_VOLUME])
        roles, _ = F.assign_roles([320.0], 640)           # centre counts as right
        self.assertEqual(list(roles), [F.ROLE_PITCH])

    def test_two_hands_in_different_halves(self):
        roles, conflict = F.assign_roles([100.0, 500.0], 640)
        self.assertEqual(list(roles), [F.ROLE_VOLUME, F.ROLE_PITCH])
        self.assertFalse(conflict)

    def test_two_hands_same_half_rightmost_is_pitch_and_conflict(self):
        roles, conflict = F.assign_roles([600.0, 400.0], 640)
        self.assertEqual(list(roles), [F.ROLE_PITCH, F.ROLE_VOLUME])
        self.assertTrue(conflict)
        roles, conflict = F.assign_roles([50.0, 150.0], 640)
        self.assertEqual(list(roles), [F.ROLE_VOLUME, F.ROLE_PITCH])
        self.assertTrue(conflict)

    def test_no_hand_and_too_many(self):
        roles, conflict = F.assign_roles([], 640)
        self.assertEqual(roles.size, 0)
        self.assertFalse(conflict)
        with self.assertRaises(ValueError):
            F.assign_roles([1.0, 2.0, 3.0], 640)


class UnitTest(unittest.TestCase):
    def test_cents_per_px_for_the_two_regions(self):
        # docs/arge.md: 3 octaves over 400 px = 9 cent/px; 320 px = 11.25.
        self.assertAlmostEqual(F.cents_per_px(400.0), 9.0)
        self.assertAlmostEqual(F.cents_per_px(320.0), 11.25)
        regions = [F.PitchRegion(f, 640) for f in F.REGION_FRACTIONS]
        self.assertEqual([r.px for r in regions], [400.0, 320.0])
        self.assertAlmostEqual(regions[0].cents_per_px(), 9.0)

    def test_region_in_fraction_keeps_units_across_resolutions(self):
        # Same hand jitter as a fraction of the width -> same cents at 720p.
        a, b = F.PitchRegion(0.625, 640), F.PitchRegion(0.625, 1280)
        self.assertAlmostEqual(1.0 * a.cents_per_px(), 2.0 * b.cents_per_px())

    def test_pitch_region_u_is_linear_and_right_aligned(self):
        r = F.PitchRegion(0.625, 640)
        self.assertAlmostEqual(r.u(240.0), 0.0)
        self.assertAlmostEqual(r.u(640.0), 1.0)
        # Cent jitter is the slope times the px jitter (exponential map is linear in u).
        pm = PitchMap()
        c1 = 1200.0 * pm.log2f(r.u(400.0))
        c2 = 1200.0 * pm.log2f(r.u(401.0))
        self.assertAlmostEqual(c2 - c1, 9.0)

    def test_volume_region_db_per_px(self):
        v = F.VolumeRegion(0.625, 480)
        self.assertAlmostEqual(v.u(480.0), 0.0)
        self.assertAlmostEqual(v.u(180.0), 1.0)
        self.assertAlmostEqual(v.db_per_px(), VolumeMap().db_per_u() / 300.0)

    def test_cents_per_px_rejects_zero(self):
        with self.assertRaises(ValueError):
            F.cents_per_px(0.0)


class FrameFeaturesTest(unittest.TestCase):
    def test_two_hands(self):
        lm = np.stack([synthetic_hand(0.2, 0.5), synthetic_hand(0.8, 0.5)])
        hands, conflict = F.frame_features(lm, [F.LABEL_LEFT, F.LABEL_RIGHT], [0.9, 0.95], 640, 480)
        self.assertFalse(conflict)
        self.assertEqual([h.role for h in hands], [F.ROLE_VOLUME, F.ROLE_PITCH])
        self.assertAlmostEqual(hands[1].center[0], 0.8 * 640, places=6)
        self.assertEqual(set(hands[0].points), set(F.SINGLE_POINTS))
        self.assertAlmostEqual(hands[1].score, 0.95, places=6)

    def test_no_hand(self):
        hands, conflict = F.frame_features(np.zeros((0, 21, 3)), [], [], 640, 480)
        self.assertEqual(hands, [])
        self.assertFalse(conflict)

    def test_palm_average_beats_a_single_point_only_for_independent_noise(self):
        # The question of correction 3: with independent landmark noise the
        # palm centre (5 points) gains sqrt(5); with fully shared noise none.
        rng = np.random.default_rng(3)
        base = synthetic_hand(0.7, 0.5)
        indep = base + np.concatenate([rng.normal(0, 0.002, (4000, 21, 2)),
                                       np.zeros((4000, 21, 1))], axis=2)
        shared = base + np.concatenate([np.repeat(rng.normal(0, 0.002, (4000, 1, 2)), 21, axis=1),
                                        np.zeros((4000, 21, 1))], axis=2)
        for lm, expect in ((indep, math.sqrt(5)), (shared, 1.0)):
            px = F.to_px(lm, 640, 480)
            ratio = F.point(px, F.MIDDLE_MCP)[:, 0].std() / F.palm_center(px)[:, 0].std()
            self.assertAlmostEqual(ratio, expect, delta=0.08)

    def test_label_codes(self):
        self.assertEqual(F.label_code("Right"), F.LABEL_RIGHT)
        self.assertEqual(F.label_code("Left"), F.LABEL_LEFT)
        self.assertEqual(F.label_code("?"), F.LABEL_NONE)


if __name__ == "__main__":
    unittest.main()
