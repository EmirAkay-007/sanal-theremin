"""Hardware-free tests for the camera simulation (src/theremin/sim.py)."""

from __future__ import annotations

import math
import unittest

import numpy as np

from theremin import sim
from theremin.audio.dsp import BLOCK_SIZE, SAMPLE_RATE, Renderer, render_sequence
from theremin.mapping import HandGate, PitchMap, VolumeMap


def count_toggles(timeline) -> tuple[int, int]:
    """(silent -> sounding transitions, frames with a non-zero gain target)."""
    toggles = 0
    sounding = 0
    prev = 0.0
    for _, p in timeline:
        if p.amp > 0.0:
            sounding += 1
            if prev == 0.0:
                toggles += 1
        prev = p.amp
    return toggles, sounding


class TestFrameIntervals(unittest.TestCase):
    def test_matches_phase0_dshow_statistics(self):
        # docs/olcumler.md, DSHOW 640x480: 29.9 fps, p50 32, p95 48, max 54-61 ms.
        rng = np.random.default_rng(0)
        model = sim.FrameIntervalModel()
        x = np.array([model.sample(rng) for _ in range(20000)])
        self.assertAlmostEqual(1000 / x.mean(), 29.9, delta=0.3)
        self.assertAlmostEqual(np.percentile(x, 50), 32.0, delta=0.5)
        self.assertAlmostEqual(np.percentile(x, 95), 48.0, delta=2.0)
        self.assertLessEqual(x.max(), 56.0)


class TestNoiseAndVibrato(unittest.TestCase):
    def test_noise_levels_in_cents_and_db(self):
        pm, vm = PitchMap(), VolumeMap()
        cam = sim.CameraSim(sim.SimConfig(seed=2), pm, vm)
        obs = np.array([cam.observe(0.0, (0.5, 0.5)) for _ in range(20000)])
        cents = (obs[:, 0] - 0.5) * 1200 * pm.octaves
        db = (obs[:, 1] - 0.5) * vm.db_per_u()
        self.assertAlmostEqual(cents.std(), 5.0, delta=0.15)
        self.assertAlmostEqual(db.std(), 0.4, delta=0.015)

    def test_pessimistic_preset(self):
        cam = sim.CameraSim(sim.SimConfig(pitch_noise_cents=sim.PESSIMISTIC_PITCH_NOISE_CENTS))
        self.assertAlmostEqual(cam.sigma_u_p * 3600, 15.0)

    def test_vibrato_6hz_30_cents(self):
        cfg = sim.SimConfig(pitch_noise_cents=0.0, volume_noise_db=0.0, vibrato=True)
        cam = sim.CameraSim(cfg)
        t = np.arange(0, 2, 0.001)
        cents = np.array([(cam.observe(ti, (0.5, 0.5))[0] - 0.5) * 3600 for ti in t])
        self.assertAlmostEqual(cents.max(), 30.0, delta=0.01)
        self.assertAlmostEqual(cents.min(), -30.0, delta=0.01)
        off = sim.CameraSim(sim.SimConfig(pitch_noise_cents=0.0, volume_noise_db=0.0))
        self.assertEqual(off.observe(0.04, (0.5, 0.5)), (0.5, 0.5))

    def test_sample_and_hold_and_lost_hand(self):
        cam = sim.CameraSim(sim.SimConfig())
        new, hand = cam.poll(0.0, None)
        self.assertTrue(new)
        self.assertIsNone(hand)
        new, _ = cam.poll(0.001, (0.5, 0.5))  # before the next frame
        self.assertFalse(new)

    def test_fixed_seed_is_reproducible(self):
        src = sim.scenario_source(sim.default_scenario())
        a = sim.simulate_params(src, 15.0, sim.SimConfig(vibrato=True))
        b = sim.simulate_params(src, 15.0, sim.SimConfig(vibrato=True))
        self.assertEqual(a, b)


class TestDeadZone(unittest.TestCase):
    """Addition 1 (2026-10-19): hand resting at the bottom must stay silent.

    Volume noise sigma 0.4 dB is ~0.01 in u_v. Without a dead zone the gain
    target flips between silence and -52 dBFS on about half of the frames.
    """

    def run_bottom(self, dead_zone: float) -> tuple[int, int, int]:
        gate = HandGate(volume_map=VolumeMap(dead_zone=dead_zone))
        timeline = sim.simulate_params(lambda t: (0.5, 0.0), 60.0, sim.SimConfig(seed=7), gate)
        return (*count_toggles(timeline), len(timeline))

    def test_default_dead_zone_keeps_resting_hand_silent(self):
        toggles, sounding, frames = self.run_bottom(VolumeMap().dead_zone)
        # Expected ~0.13% of frames above 3 sigma: ~2-3 frames in a minute.
        self.assertLessEqual(sounding, frames * 0.005)
        self.assertLessEqual(toggles, 8)

    def test_without_dead_zone_the_hand_chatters(self):
        toggles, sounding, frames = self.run_bottom(0.0)
        self.assertGreater(toggles, 300)
        self.assertGreater(sounding, frames * 0.3)

    def test_two_percent_is_in_between(self):
        toggles_2, _, _ = self.run_bottom(0.02)
        toggles_3, _, _ = self.run_bottom(0.03)
        toggles_0, _, _ = self.run_bottom(0.0)
        self.assertLess(toggles_3, toggles_2)
        self.assertLess(toggles_2, toggles_0)


class TestScenario(unittest.TestCase):
    def test_default_scenario_renders_clean(self):
        duration = 15.0
        n_blocks = int(duration * SAMPLE_RATE / BLOCK_SIZE)
        timeline = sim.simulate_params(
            sim.scenario_source(sim.default_scenario()), duration, sim.SimConfig(vibrato=True)
        )
        blocks = sim.params_per_block(timeline, n_blocks, BLOCK_SIZE, SAMPLE_RATE)
        r = Renderer(initial_log2f=PitchMap().log2f(0.0))
        x = render_sequence(r, blocks)
        self.assertEqual(r.clip_blocks, 0)
        self.assertEqual(r.nonfinite_blocks, 0)
        self.assertLessEqual(np.max(np.abs(x)), 10 ** (-12 / 20))
        # Every published snap id is applied exactly once: first sighting,
        # the 500 ms loss and the 220 ms loss.
        self.assertEqual(timeline[-1][1].snap_id, 3)
        self.assertEqual(r.snaps, 3)
        # Continuity: no sample step larger than a full-level sine at f_max.
        max_step = 2 * math.pi * PitchMap().f_max / SAMPLE_RATE * 10 ** (-12 / 20)
        self.assertLessEqual(np.max(np.abs(np.diff(x))), max_step)


if __name__ == "__main__":
    unittest.main()
