"""Hardware-free tests for src/theremin/mapping.py."""

from __future__ import annotations

import math
import unittest

from theremin.mapping import G3_HZ, HandGate, Params, PitchMap, VolumeMap


def dbfs(gain: float) -> float:
    return 20 * math.log10(gain)


class TestPitchMap(unittest.TestCase):
    def test_default_range_is_g3_to_g6(self):
        pm = PitchMap()
        self.assertAlmostEqual(2 ** pm.log2f(0.0), 196.0, delta=0.01)
        self.assertAlmostEqual(2 ** pm.log2f(1.0), 1568.0, delta=0.05)
        self.assertAlmostEqual(pm.f_max, G3_HZ * 8)

    def test_equal_distance_is_equal_interval(self):
        pm = PitchMap()
        self.assertAlmostEqual(pm.log2f(0.5) - pm.log2f(0.25), pm.log2f(0.75) - pm.log2f(0.5))
        self.assertAlmostEqual(pm.cents_to_u(3600), 1.0)

    def test_clamps_and_nan(self):
        pm = PitchMap()
        self.assertEqual(pm.log2f(-0.5), pm.log2f(0.0))
        self.assertEqual(pm.log2f(1.5), pm.log2f(1.0))
        self.assertEqual(pm.log2f(float("nan")), pm.log2f(0.0))

    def test_adjustable_range(self):
        pm = PitchMap(f_min=110.0, octaves=2.0)
        self.assertAlmostEqual(pm.f_max, 440.0)


class TestVolumeMap(unittest.TestCase):
    def test_levels(self):
        vm = VolumeMap()
        self.assertAlmostEqual(dbfs(vm.gain(1.0)), -12.0)
        self.assertAlmostEqual(dbfs(vm.gain(vm.dead_zone + 1e-12)), -52.0, places=6)
        self.assertAlmostEqual(dbfs(vm.gain(0.515)), -32.0)  # middle of the range in dB

    def test_dead_zone_is_silence(self):
        vm = VolumeMap(dead_zone=0.03)
        for u in (0.0, 0.01, 0.03, -1.0, float("nan")):
            self.assertEqual(vm.gain(u), 0.0)
        self.assertGreater(vm.gain(0.0301), 0.0)
        self.assertGreater(VolumeMap(dead_zone=0.0).gain(1e-9), 0.0)

    def test_monotonic(self):
        vm = VolumeMap()
        gains = [vm.gain(i / 1000) for i in range(1001)]
        self.assertTrue(all(b >= a for a, b in zip(gains, gains[1:])))

    def test_peak_must_stay_below_limiter(self):
        with self.assertRaises(ValueError):
            VolumeMap(peak_dbfs=-6.0)


class TestHandGate(unittest.TestCase):
    def setUp(self):
        self.gate = HandGate(hold_s=0.100)

    def frames(self, start, end, hand, dt=1 / 30):
        t = start
        last = None
        while t < end - 1e-9:
            last = self.gate.update(t, *(hand if hand else (None, None)))
            t += dt
        return last

    def test_first_sighting_snaps(self):
        p = self.gate.update(0.0, 0.5, 0.8)
        self.assertEqual(p.snap_id, 1)
        self.assertGreater(p.amp, 0.0)

    def test_short_loss_holds_without_snap(self):
        before = self.frames(0.0, 1.0, (0.5, 0.8))
        held = self.frames(1.0, 1.08, None)
        self.assertEqual(held, before)  # within hold: targets unchanged
        back = self.gate.update(1.1, 0.6, 0.8)
        self.assertEqual(back.snap_id, before.snap_id)

    def test_long_loss_releases_then_snaps_on_return(self):
        before = self.frames(0.0, 1.0, (0.5, 0.8))
        lost = self.frames(1.0, 1.5, None)
        self.assertEqual(lost.amp, 0.0)
        self.assertEqual(lost.log2f, before.log2f)  # pitch held while silent
        back = self.gate.update(1.5, 0.2, 0.8)
        self.assertEqual(back.snap_id, before.snap_id + 1)
        self.assertEqual(back.log2f, PitchMap().log2f(0.2))

    def test_params_is_immutable_tuple(self):
        p = Params(9.0, 0.1, 0)
        with self.assertRaises(AttributeError):
            p.amp = 0.2  # type: ignore[misc]


if __name__ == "__main__":
    unittest.main()
