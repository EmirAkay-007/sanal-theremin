"""Hardware-free tests for the audio engine (Phase 1 B).

The PortAudio stream is replaced by a fake that calls AudioEngine.callback()
from its own thread, as PortAudio does; everything the callback touches is
the real code. Real-time behaviour (underflows, callback timing on the sound
card) is measured on Windows with tools/engine_probe.py.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import math
import sys
import threading
import time
import tracemalloc
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from theremin.audio.dsp import BLOCK_SIZE, SAMPLE_RATE, Renderer
from theremin.audio.engine import AudioEngine, release_time_s
from theremin.audio.stats import CallbackRing, Percentiles, StatsCollector
from theremin.mapping import RELEASE_TAU_S, Params, db_to_gain

N = BLOCK_SIZE
PEAK = db_to_gain(-12.0)
OK = SimpleNamespace(output_underflow=False)
UNDERFLOW = SimpleNamespace(output_underflow=True)


def outbuf(channels: int = 2) -> np.ndarray:
    return np.full((N, channels), 9.0, dtype=np.float32)


class FakeStream:
    """Calls the callback in a thread, like PortAudio; records every block.

    stop() lets the blocks already "queued" play (here: returns after the
    thread ends); close() marks the stream closed.
    """

    def __init__(self, callback, channels: int = 2, period_s: float = 0.0) -> None:
        self.callback = callback
        self.channels = channels
        self.period_s = period_s
        self.blocks: list[np.ndarray] = []
        self.latency = 0.022
        self.closed = False
        self.amp_at_stop: float | None = None
        self._run = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _loop(self) -> None:
        buf = np.empty((N, self.channels), dtype=np.float32)
        while self._run.is_set():
            self.callback(buf, N, None, OK)
            self.blocks.append(buf.copy())
            time.sleep(self.period_s)

    def start(self) -> None:
        self._run.set()
        self._thread.start()

    def stop(self) -> None:
        self._run.clear()
        self._thread.join()

    def close(self) -> None:
        self.closed = True

    def signal(self) -> np.ndarray:
        return np.concatenate(self.blocks)[:, 0].astype(np.float64)


class FakeEngine(AudioEngine):
    def __init__(self, *a, channels: int = 2, period_s: float = 0.0, **kw) -> None:
        super().__init__(*a, channels=channels, **kw)
        self._fake_channels = channels
        self._period_s = period_s
        self.fake: FakeStream | None = None

    def _open_stream(self):
        self.fake = FakeStream(self.callback, self._fake_channels, self._period_s)
        return self.fake


class CallbackTest(unittest.TestCase):
    def test_mono_block_copied_to_every_channel(self):
        eng = AudioEngine(channels=3)
        eng.set_params(Params(math.log2(440.0), PEAK, 1))
        ref = Renderer()
        out = outbuf(3)
        for _ in range(5):
            eng.callback(out, N, None, OK)
            expected = ref.render(Params(math.log2(440.0), PEAK, 1))
        self.assertEqual(out.dtype, np.float32)
        for ch in range(3):
            np.testing.assert_allclose(out[:, ch], expected.astype(np.float32), rtol=0, atol=1e-7)

    def test_underflow_flag_counted_and_stored(self):
        eng = AudioEngine()
        out = outbuf()
        for status in (OK, UNDERFLOW, OK, UNDERFLOW, UNDERFLOW):
            eng.callback(out, N, None, status)
        self.assertEqual(eng.callbacks, 5)
        self.assertEqual(eng.underflows, 3)
        self.assertEqual(list(eng.ring.underflow[:5]), [0, 1, 0, 1, 1])
        self.assertEqual(eng.ring.count, 5)
        self.assertTrue(np.all(np.diff(eng.ring.t_enter[:5]) >= 0))
        self.assertTrue(np.all(eng.ring.duration[:5] >= 0))

    def test_limiter_counters_reach_the_engine(self):
        eng = AudioEngine()
        out = outbuf()
        eng.set_params(Params(math.log2(440.0), 2.0, 1))        # far above the ceiling
        for _ in range(40):
            eng.callback(out, N, None, OK)
        self.assertGreater(eng.counters()["clip_blocks"], 0)
        self.assertLessEqual(np.abs(out).max(), db_to_gain(-6.0) + 1e-6)
        eng.set_params(Params(float("nan"), PEAK, 1))
        eng.callback(out, N, None, OK)
        self.assertEqual(eng.counters()["nonfinite_blocks"], 1)
        self.assertEqual(np.abs(out).max(), 0.0)

    def test_exception_gives_silent_counted_block(self):
        eng = AudioEngine()
        eng.set_params(("not", "a", "tuple of numbers"))  # type: ignore[arg-type]
        out = outbuf()
        eng.callback(out, N, None, OK)
        self.assertEqual(eng.errors, 1)
        self.assertEqual(np.abs(out).max(), 0.0)
        self.assertEqual(eng.ring.count, 1)

    def test_wrong_frame_count_gives_silence(self):
        eng = AudioEngine()
        eng.set_params(Params(math.log2(440.0), PEAK, 1))
        out = np.ones((100, 2), dtype=np.float32)
        eng.callback(out, 100, None, OK)
        self.assertEqual(eng.bad_frames, 1)
        self.assertEqual(np.abs(out).max(), 0.0)
        self.assertEqual(eng.renderer.blocks, 0)

    def test_callback_allocates_nothing(self):
        eng = AudioEngine()
        out = outbuf()
        params = [Params(math.log2(200.0 + 50 * k), PEAK * (k % 3) / 2, k // 4) for k in range(30)]
        tracemalloc.start()
        try:
            # Warm-up under tracing: NumPy fills internal caches on first use
            # (seen once for cumsum, ~10 kB), which is not per-block work.
            for k in range(500):
                eng.params = params[k % 30]
                eng.callback(out, N, None, OK)
            tracemalloc.reset_peak()
            base = tracemalloc.get_traced_memory()[0]
            for k in range(2000):
                eng.params = params[k % 30]
                eng.callback(out, N, None, UNDERFLOW)
            current, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        # Only small Python objects (floats from perf_counter, ints of the
        # counters) come and go: the peak stays below half a float64 block,
        # the smallest array the callback could create, and nothing piles up.
        self.assertLess(peak - base, N * 8 // 2)
        self.assertLess(current - base, 256)

    def test_params_changed_from_another_thread(self):
        """A writer thread replaces params while the callback runs: every block
        uses one complete tuple, and the last one written is reached."""
        eng = AudioEngine()
        out = outbuf()
        values = [Params(math.log2(200.0 + k), PEAK, k) for k in range(1, 2001)]
        done = threading.Event()

        def writer():
            for p in values:
                eng.set_params(p)
            done.set()

        th = threading.Thread(target=writer)
        th.start()
        while not done.is_set():
            eng.callback(out, N, None, OK)
        th.join()
        eng.callback(out, N, None, OK)
        r = eng.renderer
        self.assertEqual(eng.errors, 0)
        self.assertEqual(r.last_snap_id, 2000)
        # Snap of the last block put the pitch exactly on the last target.
        self.assertAlmostEqual(r.log2f, values[-1].log2f, places=12)
        self.assertEqual(r.nonfinite_blocks + r.clip_blocks, 0)


class StartStopTest(unittest.TestCase):
    def test_start_attacks_from_zero(self):
        eng = FakeEngine()
        eng.renderer.amp = 0.3                                # left over from an earlier run
        eng.set_params(Params(math.log2(440.0), PEAK, 1))
        eng.start()
        while eng.callbacks < 20:
            time.sleep(0.001)
        eng.stop()
        x = eng.fake.signal()
        # First sample: attack from 0 (sin(0) = 0 and gain ~ PEAK/480).
        self.assertLess(abs(x[0]), 1e-3)
        # Envelope of the first block well below the peak, then close to it.
        self.assertLess(np.abs(x[:48]).max(), 0.2 * PEAK)
        self.assertGreater(np.abs(x[10 * N:12 * N]).max(), 0.9 * PEAK)

    def test_stop_waits_for_the_release(self):
        eng = FakeEngine(period_s=0.0005)
        eng.set_params(Params(math.log2(440.0), PEAK, 1))
        eng.start()
        while eng.callbacks < 30:
            time.sleep(0.001)
        n_before_stop = len(eng.fake.blocks)
        reached = eng.stop()
        self.assertTrue(reached)
        self.assertTrue(eng.fake.closed)
        self.assertIsNone(eng.stream)
        x = eng.fake.signal()
        tail = x[n_before_stop * N:]
        # The release took at least the one-pole time from -12 dBFS to -100 dBFS.
        min_samples = release_time_s(PEAK, eng.stop_floor, RELEASE_TAU_S) * SAMPLE_RATE
        self.assertGreater(tail.size, min_samples - 2 * N)
        # The block that crossed the floor starts at most one block of release
        # above it; its end and the renderer's gain are below the floor.
        one_block = math.exp(N / (RELEASE_TAU_S * SAMPLE_RATE))
        self.assertLess(np.abs(x[-N:]).max(), eng.stop_floor * one_block)
        self.assertLessEqual(eng.renderer.amp, eng.stop_floor)
        # No step: largest sample-to-sample change is that of the sine itself.
        sine_step = 2 * math.pi * 440.0 / SAMPLE_RATE * PEAK
        self.assertLess(np.abs(np.diff(x)).max(), 1.05 * sine_step)

    def test_stop_times_out_without_callbacks(self):
        eng = FakeEngine()
        eng._open_stream = lambda: SimpleNamespace(start=lambda: None, stop=lambda: None,
                                                   close=lambda: None, latency=0.0)
        eng.start()
        t0 = time.perf_counter()
        self.assertFalse(eng.stop(timeout_s=0.05))
        self.assertLess(time.perf_counter() - t0, 0.5)
        self.assertIsNone(eng.stream)

    def test_start_twice_is_an_error(self):
        eng = FakeEngine()
        eng.start()
        try:
            with self.assertRaises(RuntimeError):
                eng.start()
        finally:
            eng.stop()

    def test_release_time(self):
        self.assertAlmostEqual(release_time_s(PEAK, db_to_gain(-100.0), 0.040), 0.040 * math.log(10 ** 4.4))
        self.assertEqual(release_time_s(1e-6, 1e-5, 0.04), 0.0)


class StatsTest(unittest.TestCase):
    def test_ring_read_and_wrap(self):
        ring = CallbackRing(8)
        for k in range(5):
            ring.push(float(k), 0.001 * k, k == 3)
        t, d, u, nxt, lost = ring.read(0)
        np.testing.assert_array_equal(t, [0, 1, 2, 3, 4])
        np.testing.assert_array_equal(u, [0, 0, 0, 1, 0])
        self.assertEqual((nxt, lost), (5, 0))
        for k in range(5, 20):
            ring.push(float(k), 0.0, False)
        t, _, _, nxt, lost = ring.read(5)
        self.assertEqual(lost, 7)                            # 5..11 overwritten
        np.testing.assert_array_equal(t, np.arange(12, 20))
        self.assertEqual(nxt, 20)

    def test_capacity_must_be_power_of_two(self):
        with self.assertRaises(ValueError):
            CallbackRing(1000)

    def test_collector_intervals_across_drains(self):
        ring = CallbackRing(64)
        col = StatsCollector(ring)
        period = 256 / 48000
        t = 100.0
        for k in range(40):
            if k == 20:
                col.drain()
            if k == 30:
                t += 0.020                                    # one late callback
            ring.push(t, 0.0002, k == 35)
            t += period
        col.drain()
        s = col.summary()
        self.assertEqual(s.callbacks, 40)
        self.assertEqual(s.lost, 0)
        _, _, _, i = col.arrays()
        self.assertEqual(i.size, 39)                          # one interval per pair, across the drain
        self.assertAlmostEqual(s.interval_ms.p50, period * 1e3, places=6)
        self.assertAlmostEqual(s.interval_ms.max, (period + 0.020) * 1e3, places=6)
        self.assertEqual(s.intervals_over_ms[20.0], 1)
        self.assertEqual(s.underflows, 1)
        self.assertAlmostEqual(s.underflow_times_s[0], 35 * period + 0.020, places=9)
        self.assertAlmostEqual(s.duration_ms.max, 0.2, places=9)

    def test_collector_thread_with_running_callback(self):
        eng = FakeEngine(period_s=0.0002)
        eng.set_params(Params(math.log2(440.0), PEAK, 1))
        col = StatsCollector(eng.ring, period_s=0.01)
        col.start()
        eng.start()
        while eng.callbacks < 300:
            time.sleep(0.005)
        eng.stop()
        col.stop()
        s = col.summary()
        self.assertEqual(s.callbacks, eng.callbacks)
        self.assertEqual(s.lost, 0)
        self.assertEqual(s.underflows, 0)

    def test_percentiles_empty(self):
        p = Percentiles.of(np.empty(0))
        self.assertTrue(math.isnan(p.p50))


def load_probe():
    path = Path(__file__).resolve().parent.parent / "tools" / "engine_probe.py"
    spec = importlib.util.spec_from_file_location("engine_probe", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ProbeToolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probe = load_probe()

    def test_defaults(self):
        a = self.probe.parse_args(["--output-device", "15"])
        self.assertEqual((a.scenario, a.duration, a.latency, a.output_device), ("all", 600.0, "low", 15))
        self.assertIsNone(a.switch_interval_ms)

    def test_bad_arguments(self):
        for argv in (["--level-db", "-6"], ["--latency", "fast"], ["--duration", "0"],
                     ["--switch-interval-ms", "0"]):
            with self.assertRaises(SystemExit), _quiet():
                self.probe.parse_args(argv)

    def test_sweep_stays_in_range(self):
        from theremin.mapping import PitchMap
        pm = PitchMap()
        lf = [self.probe.sweep_params(t, 8.0, PEAK, pm).log2f for t in np.linspace(0, 16, 801)]
        self.assertAlmostEqual(min(lf), math.log2(pm.f_min), places=2)
        self.assertAlmostEqual(max(lf), math.log2(pm.f_max), places=2)

    def test_control_loop_drives_engine(self):
        eng = AudioEngine()
        self.probe.control_loop(eng, 0.1, 100.0, 1.0, PEAK, progress_every_s=1e9)
        self.assertEqual(eng.params.snap_id, 1)
        self.assertEqual(eng.params.amp, PEAK)

    def test_gil_load_starts_and_stops(self):
        load = self.probe.Load("gil", 1)
        load.start()
        time.sleep(0.05)
        load.stop()
        self.assertGreater(load.gil_loops[0], 0)

    def test_cpu_burn_returns_when_stopped(self):
        ev = threading.Event()
        ev.set()
        self.probe.cpu_burn(ev)                               # returns at once

    def test_report_and_verdicts(self):
        ring = CallbackRing(64)
        col = StatsCollector(ring)
        for k in range(10):
            ring.push(k * 0.005333, 0.0003, False)
        col.drain()
        s = col.summary()
        counters = {"callbacks": 10, "underflows": 0, "errors": 0, "bad_frames": 0,
                    "clip_blocks": 0, "nonfinite_blocks": 0, "snaps": 1}
        info = {"load": "no load", "switch_interval_ms": 5.0, "stream_latency_ms": 22.0,
                "duration_s": 600.0, "stop_reached": True}
        text = self.probe.format_report("idle", s, counters, info)
        self.assertIn("MANDATORY 0 underflows: PASS", text)
        self.assertIn("DIAGNOSTIC duration p99 < 1 ms: PASS", text)
        v = self.probe.verdicts("cpu", s, dict(counters, underflows=1))
        self.assertFalse(v["mandatory_0_underflow"])
        self.assertIsNone(v["diag_p99_lt_1ms"])

    def test_save_writes_npz_and_json(self):
        import json
        import tempfile
        ring = CallbackRing(64)
        col = StatsCollector(ring)
        for k in range(5):
            ring.push(10 + k * 0.005, 0.0002, k == 2)
        col.drain()
        s = col.summary()
        counters = {"underflows": 1}
        with tempfile.TemporaryDirectory() as d:
            base = self.probe.save(Path(d), "idle", "x", col, s, counters, {"a": 1})
            data = np.load(f"{base}.npz")
            self.assertEqual(data["t_enter_s"][0], 0.0)
            self.assertEqual(int(data["underflow"].sum()), 1)
            doc = json.loads(Path(f"{base}.json").read_text(encoding="utf-8"))
            self.assertFalse(doc["verdicts"]["mandatory_0_underflow"])


def _quiet():
    return contextlib.redirect_stderr(io.StringIO())


if __name__ == "__main__":
    unittest.main()
