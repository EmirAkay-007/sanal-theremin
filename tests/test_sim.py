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
    Seed 7 gives 449 / 38 / 2 toggles per minute for dead zone 0 / 0.02 / 0.03.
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
    def render_scenario(self, seed: int = 1):
        config = sim.SimConfig(vibrato=True, seed=seed)
        segments = sim.default_scenario(config)
        duration = segments[-1].end
        n_blocks = int(duration * SAMPLE_RATE / BLOCK_SIZE)
        timeline = sim.simulate_params(sim.scenario_source(segments), duration, config)
        blocks = sim.params_per_block(timeline, n_blocks, BLOCK_SIZE, SAMPLE_RATE)
        r = Renderer(initial_log2f=PitchMap().log2f(0.0))
        x = np.empty(n_blocks * BLOCK_SIZE)
        gain_before = np.empty(n_blocks)  # renderer gain at each block start
        snaps_after = np.empty(n_blocks, dtype=int)
        for b, p in enumerate(blocks):
            gain_before[b] = r.amp
            x[b * BLOCK_SIZE:(b + 1) * BLOCK_SIZE] = r.render(p)
            snaps_after[b] = r.snaps
        return segments, timeline, r, x, gain_before, snaps_after

    def test_default_scenario_renders_clean(self):
        segments, timeline, r, x, _, _ = self.render_scenario()
        self.assertEqual(r.clip_blocks, 0)
        self.assertEqual(r.nonfinite_blocks, 0)
        self.assertLessEqual(np.max(np.abs(x)), 10 ** (-12 / 20))
        # Every published snap id is applied exactly once: first sighting,
        # the 500 ms loss and the return 150 ms into the release.
        self.assertEqual(timeline[-1][1].snap_id, 3)
        self.assertEqual(r.snaps, 3)
        # Continuity: no sample step larger than a full-level sine at f_max.
        max_step = 2 * math.pi * PitchMap().f_max / SAMPLE_RATE * 10 ** (-12 / 20)
        self.assertLessEqual(np.max(np.abs(np.diff(x))), max_step)

    def test_tau_probe_scenario_renders_clean(self):
        segments = sim.tau_probe_scenario()
        self.assertAlmostEqual(segments[-1].end, 7.0)
        self.assertEqual(sim.segment_at(segments, 1.0), 1)
        self.assertIsNone(sim.segment_at(segments, 7.5))
        config = sim.SimConfig(vibrato=False)
        timeline = sim.simulate_params(sim.scenario_source(segments), 7.0, config)
        n = int(7.0 * SAMPLE_RATE / BLOCK_SIZE)
        r = Renderer(initial_log2f=PitchMap().log2f(0.0))
        x = render_sequence(r, sim.params_per_block(timeline, n, BLOCK_SIZE, SAMPLE_RATE))
        self.assertEqual((r.clip_blocks, r.nonfinite_blocks), (0, 0))
        self.assertEqual(r.snaps, 2)                     # first sighting, back after 500 ms
        max_step = 2 * math.pi * PitchMap().f_max / SAMPLE_RATE * 10 ** (-12 / 20)
        self.assertLessEqual(np.max(np.abs(np.diff(x))), max_step)
        # The vibrato is in the hand path: +-30 cent around the middle.
        hand = sim.scenario_source(segments)
        cents = [1200 * 3 * (hand(t)[0] - 0.5) for t in np.arange(0.5, 2.5, 0.001)]
        self.assertAlmostEqual(max(cents), 30.0, delta=0.1)
        self.assertAlmostEqual(min(cents), -30.0, delta=0.1)

    def test_return_during_release_glides_or_snaps_by_level(self):
        # Decision 2026-10-19: back 20 ms into the release -> glide; back
        # 150 ms into the release -> snap, because the gain is below 5 %.
        # Checked on the rendered gain, for several seeds (frame times differ).
        for seed in (1, 2, 3, 4, 5):
            with self.subTest(seed=seed):
                segments, _, _, _, gain_before, snaps_after = self.render_scenario(seed)
                labels = [seg.label for seg in segments]
                back_a = segments[labels.index("back elsewhere, gain still high: glide + attack")]
                back_b = segments[labels.index("back elsewhere, gain below 5 %: snap + attack")]
                level = VolumeMap().gain(0.8)  # level released from (scenario u_v = 0.8)
                block = lambda t: int(t * SAMPLE_RATE / BLOCK_SIZE)

                # Segment a: no snap from its start to the next segment.
                a0, a1 = block(back_a.start), block(back_a.end)
                self.assertEqual(snaps_after[a1] - snaps_after[a0 - 1], 0)
                # The gain never fell near the threshold before the hand was seen.
                self.assertGreater(gain_before[a0:a1].min(), 0.05 * level)

                # Segment b: exactly one snap, and at that block the gain is < 5 %.
                b0, b1 = block(back_b.start), block(back_b.end)
                self.assertEqual(snaps_after[b1] - snaps_after[b0 - 1], 1)
                snap_block = b0 + int(np.argmax(snaps_after[b0:b1] > snaps_after[b0 - 1]))
                self.assertLess(gain_before[snap_block], 0.05 * level)


if __name__ == "__main__":
    unittest.main()
