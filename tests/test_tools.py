"""Hardware-free tests for the Phase 0 tools in tools/.

Run from the repository root:  python -m unittest discover -s tests -v

Camera and audio devices are not used: these tests cover argument parsing,
the OpenCV 5 constants the tools rely on, FOURCC decoding, interval
statistics and the loopback click detection on synthetic signals.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import unittest
from pathlib import Path

import numpy as np

TOOLS = Path(__file__).resolve().parent.parent / "tools"


def load_tool(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


camera_probe = load_tool("camera_probe")
cam_latency = load_tool("cam_latency")
audio_probe = load_tool("audio_probe")


class TestImportOrder(unittest.TestCase):
    def test_tools_do_not_import_cv2_or_sounddevice_at_module_level(self):
        # cv2 must come after the MSMF environment flag is set; sounddevice
        # only in main() so the analysis can run without an audio device.
        code = (
            "import importlib.util, sys\n"
            f"for name in ('camera_probe', 'cam_latency', 'audio_probe'):\n"
            f"    spec = importlib.util.spec_from_file_location(name, r'{TOOLS}' + '/' + name + '.py')\n"
            "    spec.loader.exec_module(importlib.util.module_from_spec(spec))\n"
            "print('cv2' in sys.modules, 'sounddevice' in sys.modules)\n"
        )
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), "False False")

    def test_msmf_flag_reaches_environment(self):
        old = os.environ.get(camera_probe.MSMF_HW_ENV)
        try:
            camera_probe.apply_msmf_flag("off")
            self.assertEqual(os.environ[camera_probe.MSMF_HW_ENV], "0")
            camera_probe.apply_msmf_flag("on")
            self.assertEqual(os.environ[camera_probe.MSMF_HW_ENV], "1")
        finally:
            if old is None:
                os.environ.pop(camera_probe.MSMF_HW_ENV, None)
            else:
                os.environ[camera_probe.MSMF_HW_ENV] = old


class TestOpenCV5Constants(unittest.TestCase):
    def test_constants_used_by_the_tools_exist(self):
        import cv2
        self.assertEqual(cv2.__version__.split(".")[0], "5")
        expected = {
            "CAP_DSHOW": 700, "CAP_MSMF": 1400, "CAP_V4L2": 200,
            "CAP_PROP_FRAME_WIDTH": 3, "CAP_PROP_FRAME_HEIGHT": 4, "CAP_PROP_FPS": 5,
            "CAP_PROP_FOURCC": 6, "CAP_PROP_SETTINGS": 37, "CAP_PROP_BUFFERSIZE": 38,
        }
        for name, value in expected.items():
            self.assertEqual(getattr(cv2, name), value, name)
        self.assertTrue(callable(cv2.VideoWriter_fourcc))
        self.assertTrue(hasattr(cv2, "WND_PROP_VISIBLE"))


class TestCameraHelpers(unittest.TestCase):
    def test_decode_fourcc(self):
        import cv2
        self.assertEqual(camera_probe.decode_fourcc(cv2.VideoWriter_fourcc(*"MJPG")), "MJPG")
        self.assertEqual(camera_probe.decode_fourcc(float(cv2.VideoWriter_fourcc(*"YUY2"))), "YUY2")
        self.assertIn("not a FOURCC", camera_probe.decode_fourcc(20))  # MSMF RGB24 output
        self.assertTrue(camera_probe.decode_fourcc(0).startswith("none"))
        self.assertTrue(camera_probe.decode_fourcc(-1).startswith("none"))

    def test_interval_stats(self):
        dt = np.full(100, 1 / 30)
        dt[::10] = 0.050  # 10 slow frames
        stamps = np.concatenate([[0.0], np.cumsum(dt)])
        s = camera_probe.interval_stats(stamps)
        self.assertAlmostEqual(s["mean_ms"], dt.mean() * 1000, places=6)
        self.assertAlmostEqual(s["p95_ms"], 50.0, places=6)
        self.assertAlmostEqual(s["max_ms"], 50.0, places=6)
        self.assertAlmostEqual(s["fps"], 100 / dt.sum(), places=6)

    def test_unique_frames_batched_vs_repeated(self):
        # Pairs 7 ms apart every 66.7 ms: 30 frames/s on average.
        pair_starts = np.arange(50) / 15.0
        stamps = np.sort(np.concatenate([pair_starts, pair_starts + 0.007]))
        # Batched delivery: every frame is new -> unique fps stays ~30.
        batched = camera_probe.unique_frame_stats(stamps, np.zeros(stamps.size, dtype=bool))
        self.assertEqual(batched["duplicates"], 0)
        self.assertGreater(batched["fps"], 29.0)
        # Repeats: the second of each pair is a copy -> unique fps ~15, p50 ~66.7 ms.
        dup = np.zeros(stamps.size, dtype=bool)
        dup[1::2] = True
        repeated = camera_probe.unique_frame_stats(stamps, dup)
        self.assertEqual(repeated["duplicates"], 50)
        self.assertAlmostEqual(repeated["fps"], 15.0, places=6)
        self.assertAlmostEqual(repeated["p50_ms"], 1000 / 15, places=6)

    def test_unique_frames_all_repeats(self):
        s = camera_probe.unique_frame_stats(np.arange(5.0), np.array([False, True, True, True, True]))
        self.assertEqual(s["duplicates"], 4)
        self.assertTrue(np.isnan(s["fps"]))

    def test_cam_latency_stats_short_input(self):
        self.assertEqual(cam_latency.interval_stats([1.0])["n"], 0)
        s = cam_latency.interval_stats([0.0, 0.01, 0.02])
        self.assertEqual(s["n"], 2)
        self.assertAlmostEqual(s["rate_hz"], 100.0)

    def test_set_order_puts_fourcc_last_on_dshow(self):
        self.assertEqual(camera_probe.SET_ORDER["dshow"][-1], "FOURCC")
        self.assertEqual(camera_probe.SET_ORDER["dshow"][0], "FPS")
        self.assertEqual(camera_probe.SET_ORDER, cam_latency.SET_ORDER)

    def test_parse_args(self):
        a = camera_probe.parse_args(["--backend", "msmf", "--msmf-hw-transforms", "off"])
        self.assertEqual((a.backend, a.msmf_hw_transforms, a.fourcc, a.buffersize), ("msmf", "off", "MJPG", 1))
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            camera_probe.parse_args(["--backend", "avfoundation"])
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            camera_probe.parse_args(["--backend", "dshow", "--fourcc", "MJP"])
        b = cam_latency.parse_args(["--backend", "dshow"])
        self.assertEqual(b.fps, 30.0)

    def test_timer_resolution_is_a_noop_off_windows(self):
        if sys.platform == "win32":
            self.skipTest("Windows: covered by running the tool")
        with cam_latency.timer_resolution_1ms():
            pass
        self.assertIsNone(cam_latency.primary_display_hz())


class TestClickDetection(unittest.TestCase):
    fs = 48000

    def simulate(self, delay_samples, noise_level, echo=True, invert=True, seed=0):
        rng = np.random.default_rng(seed)
        click = audio_probe.make_click(self.fs, -12.0)
        play, starts = audio_probe.make_playback(click, self.fs, n_clicks=5, interval_s=1.0)
        rec = np.zeros_like(play, dtype=np.float64)
        gain = -0.05 if invert else 0.05  # speaker -> mic loses ~26 dB
        rec[delay_samples:] += gain * play[:play.size - delay_samples]
        if echo:  # wall reflection 3 ms later, half as loud
            d2 = delay_samples + int(0.003 * self.fs)
            rec[d2:] += 0.5 * gain * play[:play.size - d2]
        rec += noise_level * rng.standard_normal(rec.size)
        return rec.astype(np.float32), click, starts

    def test_finds_known_delay(self):
        for delay_ms in (12.3, 45.0, 140.7):
            d = int(round(delay_ms * 1e-3 * self.fs))
            rec, click, starts = self.simulate(d, noise_level=0.002)
            for s in starts:
                lag, pnr = audio_probe.detect_click(rec, click, int(s), self.fs, 0.5)
                self.assertEqual(lag, d, f"delay {delay_ms} ms")
                self.assertGreater(pnr, audio_probe.MIN_RELIABLE_DB)

    def test_noise_only_is_unreliable(self):
        rng = np.random.default_rng(1)
        click = audio_probe.make_click(self.fs, -12.0)
        rec = (0.01 * rng.standard_normal(3 * self.fs)).astype(np.float32)
        _, pnr = audio_probe.detect_click(rec, click, 1000, self.fs, 0.5)
        self.assertLess(pnr, audio_probe.MIN_RELIABLE_DB)

    def test_summary_ignores_unreliable_clicks(self):
        s = audio_probe.summarize_delays([20.0, 22.0, 300.0], [30.0, 28.0, 5.0])
        self.assertEqual((s["n_total"], s["n_reliable"]), (3, 2))
        self.assertAlmostEqual(s["mean_ms"], 21.0)
        self.assertAlmostEqual(s["min_pnr_db"], 5.0)

    def test_click_shape_and_level(self):
        click = audio_probe.make_click(self.fs, -12.0)
        self.assertEqual(click.size, 240)  # 5 ms at 48 kHz
        self.assertAlmostEqual(float(np.max(np.abs(click))), 10 ** (-12 / 20), places=5)

    def test_parse_args_guards(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            audio_probe.parse_args(["--max-delay", "1.0", "--click-interval", "1.0"])
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            audio_probe.parse_args(["--click-level", "-3"])
        self.assertEqual(audio_probe.parse_args(["--latency", "0.01"]).latency, 0.01)


class FakeDuplexSD:
    """Stand-in for the sounddevice module: a duplex stream whose input is its
    own output delayed by `delay` samples. Exercises the loopback callback's
    bookkeeping (positions, block edges, CallbackStop) without a sound card."""

    class CallbackStop(Exception):
        pass

    class _Status:
        output_underflow = False
        input_overflow = False

    def __init__(self, delay: int, block: int):
        self.delay = delay
        self.block = block

    def WasapiSettings(self, exclusive=False):
        return {"exclusive": exclusive}

    def query_devices(self, index):
        return {"max_output_channels": 2, "max_input_channels": 1}

    def Stream(self, callback, finished_callback, channels, **kwargs):
        sd = self

        class _Stream:
            latency = (0.010, 0.020)

            def __enter__(self):
                in_ch, out_ch = channels
                history = np.zeros(0, dtype=np.float32)
                while True:
                    start = history.size
                    src = np.arange(start, start + sd.block) - sd.delay
                    indata = np.zeros((sd.block, in_ch), dtype=np.float32)
                    valid = src >= 0
                    indata[valid, 0] = 0.1 * history[src[valid]] if src[valid].size else 0
                    outdata = np.zeros((sd.block, out_ch), dtype=np.float32)
                    try:
                        callback(indata, outdata, sd.block, None, sd._Status())
                    except sd.CallbackStop:
                        finished_callback()
                        return self
                    finally:
                        history = np.concatenate([history, outdata[:, 0]])

            def __exit__(self, *exc):
                return False

        return _Stream()


class TestLoopbackBookkeeping(unittest.TestCase):
    def test_round_trip_through_fake_stream(self):
        args = audio_probe.parse_args(["--clicks", "3"])
        for block in (128, 256, 512):
            delay = 2 * block + 37  # not a multiple of the block size
            sd = FakeDuplexSD(delay=delay, block=block)
            r = audio_probe.run_loopback_test(sd, 1, 2, 48000, block, "shared", args)
            self.assertEqual(r["summary"]["n_reliable"], 3, block)
            for d in r["delays_ms"]:
                self.assertAlmostEqual(d, delay * 1000 / 48000, places=6)


if __name__ == "__main__":
    unittest.main()
