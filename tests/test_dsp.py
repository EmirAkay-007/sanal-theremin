"""Hardware-free tests for the DSP core (src/theremin/audio/dsp.py).

Run from the repository root:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import math
import tracemalloc
import unittest

import numpy as np

from theremin.audio import analysis
from theremin.audio.dsp import BLOCK_SIZE, SAMPLE_RATE, Renderer, render_sequence
from theremin.mapping import Params, PitchMap, VolumeMap

FS = SAMPLE_RATE
PEAK = 10 ** (-12 / 20)  # u_v = 1
CEILING = 10 ** (-6 / 20)


def reference_iir(y0: float, targets: list[float], taus: list[float], n: int) -> np.ndarray:
    """Per-sample one-pole filter y += a*(h - y), a = 1 - exp(-1/(tau*fs)), one target per block."""
    out = np.empty(len(targets) * n)
    y = y0
    k = 0
    for h, tau in zip(targets, taus):
        a = 1.0 - math.exp(-1.0 / (tau * FS))
        for _ in range(n):
            y += a * (h - y)
            out[k] = y
            k += 1
    return out


class TestPhaseContinuity(unittest.TestCase):
    def test_constant_pitch_matches_analytic_sine(self):
        # 10 s at G4: block-by-block rendering equals one analytic sine.
        log2f = math.log2(392.0)
        f = 2.0 ** log2f
        r = Renderer()
        r.amp = 0.25
        n_blocks = int(10 * FS / BLOCK_SIZE)
        x = render_sequence(r, [Params(log2f, 0.25, 1)] * n_blocks)
        n = np.arange(1, len(x) + 1)
        expected = 0.25 * np.sin(2 * np.pi * (f / FS) * n)
        self.assertLess(np.max(np.abs(x - expected)), 1e-9)

    def test_block_size_does_not_change_output(self):
        # Targets change every 512 samples, i.e. at block starts for 128/256/512.
        rng = np.random.default_rng(3)
        n_seg = 200
        lf = rng.uniform(math.log2(196), math.log2(1568), n_seg)
        amp = rng.uniform(0.0, PEAK, n_seg)
        outs = {}
        for n in (128, 256, 512):
            r = Renderer(block_size=n)
            per = 512 // n
            seq = [Params(lf[i], amp[i], 0) for i in range(n_seg) for _ in range(per)]
            outs[n] = render_sequence(r, seq)
        self.assertLess(np.max(np.abs(outs[128] - outs[256])), 1e-9)
        self.assertLess(np.max(np.abs(outs[512] - outs[256])), 1e-9)

    def test_fast_sweep_has_no_discontinuity(self):
        # 3 octaves up and down in 0.2 s at full level: the largest step
        # between samples stays within what a sine at f_max can do.
        pm = PitchMap()
        r = Renderer(initial_log2f=pm.log2f(0.0))
        r.amp = PEAK
        n_blocks = 75
        seq = [
            Params(pm.log2f(abs(((b / 37.5) % 2) - 1)), PEAK, 0) for b in range(n_blocks)
        ]
        x = render_sequence(r, seq)
        max_step = 2 * math.pi * pm.f_max / FS * PEAK
        self.assertLessEqual(np.max(np.abs(np.diff(x))), max_step * 1.001)

    def test_phase_stays_wrapped(self):
        r = Renderer()
        for _ in range(1000):
            r.render(Params(math.log2(1568), 0.1, 0))
            self.assertTrue(0.0 <= r.phase < 1.0)


class TestSmoothing(unittest.TestCase):
    def test_pitch_closed_form_equals_per_sample_filter(self):
        rng = np.random.default_rng(5)
        targets = list(rng.uniform(7.0, 11.0, 40))
        r = Renderer(glide_tau_s=0.015, initial_log2f=9.0)
        got = []
        for h in targets:
            r.render(Params(h, 0.0, 0))
            got.append(r.lf.copy())
        got = np.concatenate(got)
        ref = reference_iir(9.0, targets, [0.015] * len(targets), BLOCK_SIZE)
        self.assertLess(np.max(np.abs(got - ref)), 1e-12)

    def test_gain_closed_form_with_attack_and_release(self):
        rng = np.random.default_rng(6)
        targets = list(rng.choice([0.0, 0.01, 0.1, PEAK], 60))
        r = Renderer(attack_tau_s=0.010, release_tau_s=0.040)
        got = []
        taus = []
        y = 0.0
        for h in targets:
            taus.append(0.010 if h > y else 0.040)
            r.render(Params(9.0, h, 0))
            got.append(r.gain.copy())
            y = r.amp
        ref = reference_iir(0.0, targets, taus, BLOCK_SIZE)
        self.assertLess(np.max(np.abs(np.concatenate(got) - ref)), 1e-12)

    def test_vibrato_and_step_ratios_match_fc_formula(self):
        # docs/kararlar.md, correction 2: kept ratio 1/sqrt(1 + (f/fc)^2).
        for tau in (0.010, 0.015, 0.020, 0.030):
            for f in (6.0, 30.0):
                with self.subTest(tau=tau, f=f):
                    self.assertAlmostEqual(
                        analysis.measured_ratio(f, tau), analysis.predicted_ratio(f, tau), delta=0.01
                    )

    def test_glide_reduces_zipper_of_30hz_steps(self):
        # Content >= 20 Hz of a 30 Hz stepped vibrato, smoothed vs raw.
        # Measured 2026-10-19 (this test's code): 7.5 / 10.4 / 12.6 / 15.9 dB
        # for tau 10 / 15 / 20 / 30 ms. The 30 Hz step alone predicts at least
        # -20*log10(ratio(30 Hz)): 6.6 / 9.5 / 11.8 / 15.2 dB.
        previous = 0.0
        for tau in (0.010, 0.015, 0.020, 0.030):
            with self.subTest(tau=tau):
                db = analysis.zipper_reduction_db(tau)
                self.assertGreaterEqual(db, -20 * math.log10(analysis.predicted_ratio(30.0, tau)))
                self.assertGreater(db, previous)
                previous = db

    def test_gain_settles_exactly_and_never_goes_subnormal(self):
        r = Renderer()
        r.render(Params(9.0, PEAK, 0))
        tiny = np.finfo(np.float64).tiny
        for _ in range(int(40 * FS / BLOCK_SIZE)):  # 40 s of silence
            r.render(Params(9.0, 0.0, 0))
            g = r.gain
            self.assertTrue(np.all((g == 0.0) | (np.abs(g) >= tiny)))
        self.assertEqual(r.amp, 0.0)


class TestSnap(unittest.TestCase):
    def test_snap_applies_once_per_id(self):
        r = Renderer(initial_log2f=8.0)
        r.render(Params(8.0, 0.0, 0))
        r.render(Params(10.0, 0.0, 1))
        self.assertEqual(r.lf[0], 10.0)  # jumped, no glide
        self.assertEqual(r.snaps, 1)
        r.render(Params(9.0, 0.0, 1))  # same id: normal glide
        self.assertGreater(r.lf[0], 9.0)
        self.assertLess(r.lf[-1], 10.0)
        self.assertEqual(r.snaps, 1)
        r.render(Params(7.5, 0.0, 2))
        self.assertEqual(r.lf[0], 7.5)
        self.assertEqual(r.snaps, 2)

    def test_snap_does_not_touch_gain(self):
        r = Renderer()
        r.render(Params(9.0, 0.0, 1))
        r.render(Params(9.5, PEAK, 2))
        self.assertLess(r.gain[0], PEAK * 0.01)  # attack starts from 0


class TestLimiter(unittest.TestCase):
    def test_full_range_sweep_at_full_level_never_hits_limiter(self):
        pm, vm = PitchMap(), VolumeMap()
        r = Renderer(initial_log2f=pm.log2f(0.0))
        n_blocks = int(6 * FS / BLOCK_SIZE)
        seq = [Params(pm.log2f(b / n_blocks), vm.gain(1.0), 0) for b in range(n_blocks)]
        x = render_sequence(r, seq)
        self.assertEqual(r.clip_blocks, 0)
        self.assertEqual(r.nonfinite_blocks, 0)
        self.assertLessEqual(np.max(np.abs(x)), PEAK * (1 + 1e-12))

    def test_overload_is_clipped_to_ceiling(self):
        r = Renderer()
        x = render_sequence(r, [Params(9.0, 4.0, 0)] * 50)
        self.assertLessEqual(np.max(np.abs(x)), CEILING)
        self.assertGreater(r.clip_blocks, 0)

    def test_nan_target_gives_silent_block_and_recovers(self):
        r = Renderer()
        render_sequence(r, [Params(9.0, 0.2, 0)] * 10)
        x = r.render(Params(float("nan"), 0.2, 0)).copy()
        self.assertTrue(np.all(x == 0.0))
        self.assertEqual(r.nonfinite_blocks, 1)
        x = r.render(Params(9.0, float("inf"), 0)).copy()
        self.assertTrue(np.all(x == 0.0))
        self.assertEqual(r.nonfinite_blocks, 2)
        x = r.render(Params(30.0, 0.2, 0)).copy()  # 1 GHz: above Nyquist
        self.assertTrue(np.all(x == 0.0))
        self.assertEqual(r.nonfinite_blocks, 3)
        x = render_sequence(r, [Params(9.0, 0.2, 0)] * 10)
        self.assertTrue(np.all(np.isfinite(x)))
        self.assertGreater(np.max(np.abs(x)), 0.1)
        self.assertEqual(r.nonfinite_blocks, 3)

    def test_nonfinite_output_is_silenced_and_state_reset(self):
        # A corrupted state (here a NaN phase) is caught by the output check.
        r = Renderer()
        r.phase = float("nan")
        x = r.render(Params(9.0, 0.2, 0)).copy()
        self.assertTrue(np.all(x == 0.0))
        self.assertEqual(r.nonfinite_blocks, 1)
        self.assertEqual(r.phase, 0.0)
        x = r.render(Params(9.0, 0.2, 0)).copy()
        self.assertTrue(np.all(np.isfinite(x)))


class TestRealtimeRules(unittest.TestCase):
    def test_render_allocates_no_arrays(self):
        # One float64 block is 2 KB; the peak traced allocation during
        # rendering must stay well below that (scalars and small objects only).
        r = Renderer()
        params = [Params(9.0 + 0.01 * i, 0.1 * (i % 3), i // 10) for i in range(100)]
        for p in params:
            r.render(p)
        tracemalloc.start()
        try:
            tracemalloc.reset_peak()
            base = tracemalloc.get_traced_memory()[0]
            for p in params:
                r.render(p)
            peak = tracemalloc.get_traced_memory()[1] - base
            # Sanity: the probe does see a block-sized allocation.
            tracemalloc.reset_peak()
            base2 = tracemalloc.get_traced_memory()[0]
            np.sin(r.out)
            probe = tracemalloc.get_traced_memory()[1] - base2
        finally:
            tracemalloc.stop()
        self.assertGreaterEqual(probe, BLOCK_SIZE * 8)
        self.assertLess(peak, BLOCK_SIZE * 8 // 2)

    def test_set_taus_replaces_tables_not_contents(self):
        r = Renderer()
        old = r._d_glide
        r.set_taus(0.030, 0.010, 0.040)
        self.assertIsNot(r._d_glide, old)
        self.assertAlmostEqual(old[0], math.exp(-1 / (0.015 * FS)))


if __name__ == "__main__":
    unittest.main()
