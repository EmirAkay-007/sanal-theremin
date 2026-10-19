"""Tests for the per-block record of the mouse theremin (theremin.audio.record)."""

from __future__ import annotations

import math
import threading
import time
import tracemalloc
import unittest

import numpy as np

from theremin.audio.dsp import BLOCK_SIZE, Renderer
from theremin.audio.engine import AudioEngine
from theremin.audio.record import COLUMNS, BlockRecord, RecordingRenderer
from theremin.control import ControlLoop, MouseSource, Settings
from theremin.mapping import HandGate, Params

from test_engine import OK          # status without underflow (tests/ is on sys.path under discover)

PEAK = 10 ** (-12 / 20)


def params_seq(n: int) -> list[Params]:
    return [Params(math.log2(220.0) + 0.02 * i, PEAK * ((i // 7) % 2), i // 25) for i in range(n)]


class RecordingRendererTest(unittest.TestCase):
    def test_same_output_as_renderer_and_rows_say_what_was_used(self):
        ticks = iter(range(1000))
        rec = RecordingRenderer(initial_log2f=8.0, clock=lambda: float(next(ticks)))
        ref = Renderer(initial_log2f=8.0)
        ps = params_seq(60)
        for i, p in enumerate(ps):
            if i == 30:
                rec.set_taus(0.030, 0.005, 0.080)
                ref.set_taus(0.030, 0.005, 0.080)
            np.testing.assert_array_equal(rec.render(p), ref.render(p))
        rows, nxt, lost = rec.record.read(0)
        self.assertEqual((rows.shape, nxt, lost), ((60, len(COLUMNS)), 60, 0))
        np.testing.assert_array_equal(rows[:, 0], np.arange(60.0))
        np.testing.assert_array_equal(rows[:, 1:4], np.asarray(ps, dtype=np.float64))
        np.testing.assert_array_equal(rows[:30, 4:], np.tile([0.015, 0.010, 0.040], (30, 1)))
        np.testing.assert_array_equal(rows[30:, 4:], np.tile([0.030, 0.005, 0.080], (30, 1)))

    def test_new_taus_take_effect_at_the_next_block_as_one_set(self):
        rec = RecordingRenderer()
        old = rec._d_glide
        rec.set_taus(0.030, 0.010, 0.040)
        self.assertIs(rec._d_glide, old)                  # not before the next block
        self.assertEqual(rec.glide_tau_s, 0.030)          # informational attributes at once
        rec.render(Params(9.0, 0.0, 0))
        self.assertIsNot(rec._d_glide, old)
        self.assertAlmostEqual(rec._d_glide[0], math.exp(-1 / (0.030 * 48000)))
        self.assertEqual(rec.record.read(0)[0][0, 4], 0.030)

    def test_render_allocates_no_arrays(self):
        rec = RecordingRenderer()
        ps = params_seq(100)
        for p in ps:
            rec.render(p)
        tracemalloc.start()
        try:
            tracemalloc.reset_peak()
            base = tracemalloc.get_traced_memory()[0]
            for p in ps:
                rec.render(p)
            peak = tracemalloc.get_traced_memory()[1] - base
        finally:
            tracemalloc.stop()
        self.assertLess(peak, BLOCK_SIZE * 8 // 2)


class BlockRecordTest(unittest.TestCase):
    def test_overwritten_entries_are_reported_lost(self):
        r = BlockRecord(capacity=8)
        for i in range(5):
            r.push(float(i), Params(1.0, 0.0, i), (0.015, 0.01, 0.04))
        rows, nxt, lost = r.read(0)
        self.assertEqual((len(rows), nxt, lost), (5, 5, 0))
        for i in range(5, 20):
            r.push(float(i), Params(1.0, 0.0, i), (0.015, 0.01, 0.04))
        rows, nxt, lost = r.read(nxt)
        self.assertEqual((nxt, lost), (20, 7))             # entries 5..11 overwritten
        np.testing.assert_array_equal(rows[:, 3], np.arange(12.0, 20.0))

    def test_capacity_must_be_a_power_of_two(self):
        with self.assertRaises(ValueError):
            BlockRecord(capacity=12)


class DrainTest(unittest.TestCase):
    def test_control_loop_drains_the_record_while_audio_runs(self):
        engine = AudioEngine(renderer=RecordingRenderer())
        loop = ControlLoop(engine, HandGate(), MouseSource(cursor=lambda: None, right_button=lambda: False),
                           Settings())
        out = np.empty((BLOCK_SIZE, 2), dtype=np.float32)
        stop = threading.Event()

        def audio():
            while not stop.is_set():
                engine.callback(out, BLOCK_SIZE, None, OK)
                time.sleep(0.001)

        t = threading.Thread(target=audio)
        loop.start()
        t.start()
        time.sleep(0.3)
        loop.stop()
        stop.set()
        t.join()
        loop.drain_record()
        rows = loop.log.block_rows()
        self.assertEqual(len(rows), engine.callbacks)
        self.assertEqual(loop.log.blocks_lost, 0)
        self.assertTrue(np.all(np.diff(rows[:, 0]) > 0))

    def test_plain_renderer_gives_an_empty_record(self):
        loop = ControlLoop(AudioEngine(), HandGate(), MouseSource(cursor=lambda: None), Settings())
        loop.drain_record()
        self.assertEqual(loop.log.block_rows().shape, (0, 7))


if __name__ == "__main__":
    unittest.main()
