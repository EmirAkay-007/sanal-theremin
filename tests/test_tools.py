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
import math
import os
import re
import subprocess
import time
import sys
import types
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

    def __init__(self, delay, block: int):
        # delay: samples, or a function of (in_exclusive, out_exclusive) -> samples
        self.delay = delay
        self.block = block

    def WasapiSettings(self, exclusive=False):
        return {"exclusive": exclusive}

    def query_devices(self, index):
        return {"max_output_channels": 2, "max_input_channels": 1}

    def sleep(self, ms):
        pass

    def OutputStream(self, extra_settings=None, **kwargs):
        class _Out:
            latency = 0.0057 if extra_settings["exclusive"] else 0.022

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        return _Out()

    def Stream(self, callback, finished_callback, channels, extra_settings=None, **kwargs):
        sd = self
        delay = self.delay
        if callable(delay):
            in_set, out_set = extra_settings
            delay = delay(in_set["exclusive"], out_set["exclusive"])

        class _Stream:
            latency = (0.010, 0.020)

            def __enter__(self):
                in_ch, out_ch = channels
                history = np.zeros(0, dtype=np.float32)
                while True:
                    start = history.size
                    src = np.arange(start, start + sd.block) - delay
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



class TestInOutDifferences(unittest.TestCase):
    def test_mode_differences(self):
        rt = {
            ("shared", "shared", 128): {"mean_ms": 52.0, "std_ms": 0.3},
            ("exclusive", "shared", 128): {"mean_ms": 40.0, "std_ms": 0.4},
            ("shared", "exclusive", 128): {"mean_ms": 130.0, "std_ms": 1.0},
            ("shared", "shared", 256): {"mean_ms": 58.0, "std_ms": 0.0},
        }
        d = audio_probe.mode_differences(rt)
        self.assertAlmostEqual(d[128]["out_gain"]["ms"], 12.0)
        self.assertAlmostEqual(d[128]["out_gain"]["std_ms"], 0.5)
        self.assertAlmostEqual(d[128]["in_diff"]["ms"], 78.0)
        self.assertIsNone(d[256]["out_gain"])  # exclusive run missing (e.g. refused)
        self.assertIsNone(d[256]["in_diff"])

    def test_differences_through_fake_duplex_stream(self):
        # Round trip = 2400 samples + 600 for exclusive input - 300 for exclusive output.
        args = audio_probe.parse_args(["--test", "inout", "--clicks", "3"])
        self.assertEqual(args.blocks, [128, 256])
        fs = 48000
        rt = {}
        for block in args.blocks:
            sd = FakeDuplexSD(delay=lambda in_ex, out_ex: 2400 + 600 * in_ex - 300 * out_ex, block=block)
            for out_mode, in_mode in audio_probe.INOUT_COMBOS:
                r = audio_probe.run_loopback_test(sd, 1, 2, fs, block, out_mode, args, in_mode=in_mode)
                rt[(out_mode, in_mode, block)] = r["summary"]
        for block, d in audio_probe.mode_differences(rt).items():
            self.assertAlmostEqual(d["out_gain"]["ms"], 300 * 1000 / fs, places=6)
            self.assertAlmostEqual(d["in_diff"]["ms"], 600 * 1000 / fs, places=6)

    def test_run_inout_report(self):
        args = audio_probe.parse_args(["--test", "inout", "--clicks", "2", "--blocks", "128"])
        sd = FakeDuplexSD(delay=lambda in_ex, out_ex: 2400 + 600 * in_ex - 300 * out_ex, block=128)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = audio_probe.run_inout(sd, 1, 2, 48000, args)
        text = out.getvalue()
        self.assertEqual(rc, 0, text)
        self.assertIn("exclusive output gain = RT(sh,sh) - RT(ex,sh) = +6.25", text)
        self.assertIn("exclusive input diff = RT(sh,ex) - RT(sh,sh) = +12.50", text)
        # Fake duplex output 20 ms: within one block of shared output-only (22 ms),
        # far from exclusive output-only (5.7 ms), so only (ex, sh) gets the note.
        self.assertEqual(text.count("NOTE: the duplex output latency differs"), 1)
        self.assertIn("duplex output - output-only = +14.30 ms", text)
        self.assertEqual(sum(1 for line in text.splitlines() if line.startswith("| shared")
                             or line.startswith("| exclusive")), 3)

    def test_out_and_in_mode_go_together(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            audio_probe.parse_args(["--test", "inout", "--out-mode", "exclusive"])
        a = audio_probe.parse_args(["--test", "inout", "--out-mode", "exclusive", "--in-mode", "shared"])
        self.assertEqual((a.out_mode, a.in_mode), ("exclusive", "shared"))
        self.assertEqual(audio_probe.parse_args([]).blocks, [128, 256, 512])


class TestFlashDetection(unittest.TestCase):
    """Flash mode of cam_latency.py on synthetic data."""

    def test_finds_known_latency_within_one_frame(self):
        # 30 fps camera with jitter, 10 ms exposure, known latency 70 ms
        # (display + exposure end + transfer). A frame's ROI level is the
        # fraction of its exposure window during which the screen was white.
        rng = np.random.default_rng(3)
        T, exposure, latency = 1 / 30, 0.010, 0.070
        gaps = cam_latency.change_intervals(40, 0.4, 0.7, seed=1)
        changes, t, white = [], 1.0, False
        for g in gaps:
            white = not white
            changes.append((t, +1 if white else -1))
            t += g
        end_t = t
        frame_end = np.arange(0.0, end_t + 1, T) + rng.uniform(0, 0.002, size=int((end_t + 1) / T) + 1)
        change_t = np.array([c[0] for c in changes])

        def white_fraction(t0, t1):
            # screen (as the sensor sees it) is white between change i (rising) and i+1
            ts = np.linspace(t0, t1, 50)
            idx = np.searchsorted(change_t + latency - 0.004, ts) - 1  # 4 ms transfer after exposure end
            return float(np.mean([(i >= 0 and changes[i][1] > 0) for i in idx]))

        level = np.array([white_fraction(e - exposure, e) for e in frame_end])
        arrival = frame_end + 0.004
        results = cam_latency.detect_edges(changes, arrival, level, end_t)
        lat = [r["latency"] for r in results]
        self.assertTrue(all(x is not None for x in lat))
        for x in lat:
            self.assertGreaterEqual(x, latency - 1e-9)
            self.assertLessEqual(x, latency + T + exposure)
        for d in (+1, -1):
            st = cam_latency.edge_stats([r["latency"] for r in results if r["direction"] == d])
            self.assertEqual(st["n"], 20)
            self.assertLess(abs(st["mean_ms"] / 1000 - latency), T)

    def test_unsettled_change_is_skipped(self):
        changes = [(1.0, +1), (1.02, -1)]
        frame_t = [0.9, 1.01, 1.05, 1.1]
        level = [0.0, 0.0, 1.0, 1.0]  # second change arrives before the first one is visible
        r = cam_latency.detect_edges(changes, frame_t, level, 2.0)
        self.assertIsNone(r[0]["latency"])
        self.assertEqual(r[0]["reason"], "no crossing")
        self.assertEqual(r[1]["reason"], "not settled")

    def test_find_roi_locates_flash_area(self):
        rng = np.random.default_rng(0)
        black = 20 + rng.normal(0, 2, (120, 160))
        white = black + rng.normal(0, 2, (120, 160))
        white[30:80, 40:100] += 150
        roi = cam_latency.find_roi(black, white, 20)
        x, y, w, h = roi["bbox"]
        self.assertTrue(40 <= x <= 42 and 30 <= y <= 32, roi["bbox"])
        self.assertTrue(56 <= w <= 60 and 46 <= h <= 50, roi["bbox"])
        self.assertAlmostEqual(roi["top_pct"], 100 * y / 120)
        self.assertGreater(roi["contrast"], 140)

    def test_find_roi_rejects_low_contrast(self):
        rng = np.random.default_rng(0)
        black = 20 + rng.normal(0, 2, (120, 160))
        white = black.copy()
        white[30:80, 40:100] += 8
        with self.assertRaises(cam_latency.RoiError):
            cam_latency.find_roi(black, white, 20)

    def test_flash_args(self):
        a = cam_latency.parse_args(["--backend", "dshow", "--mode", "flash"])
        self.assertEqual((a.mode, a.flashes, a.interval_min, a.interval_max), ("flash", 40, 0.4, 0.7))
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cam_latency.parse_args(["--backend", "dshow", "--interval-min", "0.8", "--interval-max", "0.5"])
        self.assertEqual(cam_latency.parse_args(["--backend", "dshow"]).mode, "counter")


class FakeScreenCamera:
    """Camera that films the flash window: each frame shows what imshow drew
    `latency` seconds before the frame is returned. Stands in for the mirror
    setup so run_flash can be exercised end to end without hardware."""

    def __init__(self, latency, fps=30.0):
        self.latency = latency
        self.period = 1.0 / fps
        self.shown: list[tuple[float, bool]] = [(0.0, False)]
        self.next_t = time.perf_counter()

    def imshow(self, name, canvas):
        self.shown.append((time.perf_counter(), bool(canvas[0, 0, 0] > 127)))

    def read(self):
        self.next_t += self.period
        wait = self.next_t - time.perf_counter()
        if wait > 0:
            time.sleep(wait)
        seen = time.perf_counter() - self.latency
        white = [w for t, w in self.shown if t <= seen][-1]
        frame = np.full((480, 640, 3), 30, dtype=np.uint8)
        frame[100:300, 200:400] = 220 if white else 30
        return True, frame

    def release(self):
        pass


class TestFlashEndToEnd(unittest.TestCase):
    def test_run_flash_with_fake_screen_camera(self):
        import cv2
        from unittest import mock
        cam = FakeScreenCamera(latency=0.08)
        keys = iter([ord(" ")])  # Space ends the setup phase; waitKey(1) blocks ~1 ms like the real one
        args = cam_latency.parse_args(["--backend", "dshow", "--mode", "flash", "--flashes", "10",
                                       "--interval-min", "0.2", "--interval-max", "0.3",
                                       "--calibration", "0.3", "--seed", "2"])
        reader = cam_latency.CameraReader(cam, cv2)
        with mock.patch.object(cv2, "imshow", cam.imshow), \
             mock.patch.object(cv2, "waitKey", lambda ms: (time.sleep(0.001), next(keys, 255))[1]), \
             mock.patch.object(cv2, "namedWindow", lambda *a: None), \
             mock.patch.object(cv2, "getWindowProperty", lambda *a: 1.0), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            reader.start()
            try:
                rc = cam_latency.run_flash(cv2, args, reader, "skipped", None)
            finally:
                reader.stop.set()
                reader.join(timeout=2)
        text = out.getvalue()
        self.assertEqual(rc, 0, text)
        rows = [line for line in text.splitlines() if line.startswith("| DSHOW")]
        self.assertEqual(len(rows), 2, text)
        for row in rows:
            cells = [c.strip() for c in row.strip("|").split("|")]
            mean_ms = float(cells[6])
            # 80 ms latency + up to one 33 ms frame + a few ms of scheduling
            self.assertGreaterEqual(mean_ms, 78, row)
            self.assertLessEqual(mean_ms, 80 + 34 + 10, row)


class FakeSplitSD:
    """Stand-in for sounddevice with a separate input and output stream, each
    on its own sample clock, run as a discrete-event simulation in perf_counter
    time (the test patches time.perf_counter to return `now`).

    Output: callback k (first frame n = k * block) enters at
    t_out0 + n / fs_out + jitter; frame c plays at t_out0 + c / fs_out + L.
    Input: frame s is captured at t_in0 + s / fs_in; the callback of a block
    enters after its last frame, + in_latency + jitter. The microphone hears
    the output `air` seconds after it plays. For each output run the fake
    records the mean of (play time - callback entry) of its blocks: the
    application-side output latency the split test should difference.
    """

    class CallbackStop(Exception):
        pass

    class _Status:
        output_underflow = False
        input_overflow = False

    def __init__(self, out_latency: dict, out_jitter: dict, in_latency=0.012, in_jitter=0.002,
                 air=0.0004, out_ppm=40.0, in_ppm=-25.0, fs=48000, fail_exclusive=False, seed=0):
        self.out_latency, self.out_jitter = out_latency, out_jitter
        self.in_latency, self.in_jitter, self.air = in_latency, in_jitter, air
        self.fs_out = fs * (1 + out_ppm * 1e-6)
        self.fs_in = fs * (1 + in_ppm * 1e-6)
        self.fail_exclusive = fail_exclusive
        self.rng = np.random.default_rng(seed)
        self.now = 100.0
        self.inp = None
        self.out = None
        self.history = np.zeros(0, dtype=np.float32)
        self.app_latency = {"shared": [], "exclusive": []}

    def WasapiSettings(self, exclusive=False):
        return {"exclusive": exclusive}

    def query_devices(self, index):
        return {"max_output_channels": 2, "max_input_channels": 2}

    # --- event loop
    def _next_in(self):
        i = self.inp
        if i is None or not i["active"]:
            return float("inf")
        return i["t0"] + (i["m"] + 1) * i["block"] / self.fs_in + self.in_latency + i["jit"]

    def _next_out(self):
        o = self.out
        if o is None or not o["active"]:
            return float("inf")
        return o["t0"] + o["k"] * o["block"] / self.fs_out + o["jit"]

    def _step_in(self):
        i, o = self.inp, self.out
        n = i["block"]
        s = i["m"] * n + np.arange(n)
        heard = np.zeros(n, dtype=np.float32)
        if o is not None:
            capture = i["t0"] + s / self.fs_in
            c = np.round((capture - self.air - o["t0"] - o["L"]) * self.fs_out).astype(np.int64)
            ok = (c >= 0) & (c < self.history.size)
            heard[ok] = 0.1 * self.history[c[ok]]
        indata = np.zeros((n, 2), dtype=np.float32)
        indata[:, 0] = heard + self.rng.normal(0, 1e-4, n).astype(np.float32)
        info = types.SimpleNamespace(inputBufferAdcTime=i["t0"] + s[0] / self.fs_in,
                                     currentTime=self.now, outputBufferDacTime=0.0)
        i["m"] += 1
        i["jit"] = self.rng.uniform(0, self.in_jitter)
        try:
            i["callback"](indata, n, info, self._Status())
        except self.CallbackStop:
            i["active"] = False

    def _step_out(self):
        o = self.out
        n = o["block"]
        first = o["k"] * n
        play_time = o["t0"] + first / self.fs_out + o["L"]
        o["app"].append(play_time - self.now)
        outdata = np.zeros((n, 2), dtype=np.float32)
        info = types.SimpleNamespace(outputBufferDacTime=play_time, currentTime=self.now,
                                     inputBufferAdcTime=0.0)
        o["k"] += 1
        o["jit"] = self.rng.uniform(0, o["J"])
        try:
            o["callback"](outdata, n, info, self._Status())
            stop = False
        except self.CallbackStop:
            stop = True
        self.history = np.concatenate([self.history, outdata[:, 0]])
        if stop:
            o["active"] = False
            self.app_latency[o["mode"]].append(float(np.mean(o["app"])))
            o["finished"]()

    def _run(self, until: float, stop_with_output: bool = False):
        while True:
            t_in, t_out = self._next_in(), self._next_out()
            t = min(t_in, t_out)
            if t > until:
                break
            self.now = t
            if t_out <= t_in:
                self._step_out()
                if stop_with_output and not self.out["active"]:
                    return
            else:
                self._step_in()
        self.now = max(self.now, until) if until != float("inf") else self.now

    def sleep(self, ms):
        self._run(self.now + ms / 1000.0)

    # --- streams
    def InputStream(self, callback, blocksize, extra_settings=None, **kwargs):
        sd = self

        class _In:
            latency = 0.022

            def __enter__(self):
                sd.inp = {"t0": sd.now, "m": 0, "block": blocksize, "callback": callback,
                          "active": True, "jit": 0.0}
                sd.out = None
                sd.history = np.zeros(0, dtype=np.float32)
                return self

            def __exit__(self, *exc):
                sd.inp["active"] = False
                return False

        return _In()

    def OutputStream(self, callback, blocksize, extra_settings=None, finished_callback=None, **kwargs):
        sd = self
        mode = "exclusive" if extra_settings["exclusive"] else "shared"
        if mode == "exclusive" and self.fail_exclusive:
            raise RuntimeError("Error opening OutputStream: Invalid device [PaErrorCode -9996]")

        class _Out:
            latency = 0.0057 if mode == "exclusive" else 0.022

            def __enter__(self):
                sd.out = {"t0": sd.now + 0.05, "k": 0, "block": blocksize, "callback": callback,
                          "active": True, "jit": 0.0, "L": sd.out_latency[mode],
                          "J": sd.out_jitter[mode], "mode": mode, "app": [],
                          "finished": finished_callback or (lambda: None)}
                sd._run(float("inf"), stop_with_output=True)
                return self

            def __exit__(self, *exc):
                return False

        return _Out()


class TestSplitStreams(unittest.TestCase):
    """--test split: separate input and output streams on perf_counter time."""

    def test_time_at_recovers_frame_time_under_jitter_and_drift(self):
        fs = 48000 * (1 + 50e-6)
        rng = np.random.default_rng(1)
        index = np.arange(0, 5 * 48000, 128, dtype=np.float64)
        times = 10.0 + index / fs + rng.uniform(0, 0.004, index.size)  # late wake-ups
        t = audio_probe.time_at(2.0 * 48000, index, times, 48000)
        # Line through the callbacks: frame time + mean lateness (2 ms).
        self.assertAlmostEqual(t, 10.0 + 2.0 * 48000 / fs + 0.002, delta=0.0002)
        self.assertTrue(math.isnan(audio_probe.time_at(9e9, index, times, 48000)))

    def test_mode_stats_gain_and_order(self):
        sh = audio_probe.split_mode_stats([55.0, 56.0, 57.0])
        ex = audio_probe.split_mode_stats([40.0, 41.0, float("nan")])
        self.assertEqual((sh["n"], ex["n"]), (3, 2))
        self.assertAlmostEqual(sh["mean_ms"], 56.0)
        self.assertAlmostEqual(sh["std_ms"], 1.0)
        g = audio_probe.split_gain(sh, ex)
        self.assertAlmostEqual(g["ms"], 56.0 - 40.5)
        self.assertAlmostEqual(g["se_ms"], math.sqrt(1.0 / 3 + 0.5 / 2))
        self.assertEqual(audio_probe.split_order(["shared", "exclusive"], 3),
                         ["shared", "exclusive"] * 3)

    def run_split(self, sd, argv):
        from unittest import mock
        args = audio_probe.parse_args(["--test", "split", "--no-duplex-check"] + argv)
        with mock.patch("time.perf_counter", lambda: sd.now), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            rc = audio_probe.run_split(sd, 1, 2, 48000, args)
        return rc, out.getvalue()

    def test_known_gain_through_fake_streams(self):
        # Shared output: 25 ms after the callback, callbacks up to 3 ms late.
        # Exclusive: 6 ms, up to 0.3 ms late. Different clocks on both sides.
        sd = FakeSplitSD(out_latency={"shared": 0.025, "exclusive": 0.006},
                         out_jitter={"shared": 0.003, "exclusive": 0.0003})
        rc, text = self.run_split(sd, ["--blocks", "128", "--runs", "2", "--clicks", "3"])
        self.assertEqual(rc, 0, text)
        m = re.search(r"exclusive output gain = RT\(out sh\) - RT\(out ex\) = ([+-][\d.]+)", text)
        self.assertIsNotNone(m, text)
        expected = (np.mean(sd.app_latency["shared"]) - np.mean(sd.app_latency["exclusive"])) * 1000
        self.assertAlmostEqual(float(m.group(1)), expected, delta=0.15, msg=text)
        # Absolute round trip: app-side output latency + air + input side.
        runs = re.findall(r"^\| 128 \| \d \| (shared|exclusive) \| ([\d.]+) ", text, re.M)
        self.assertEqual([r[0] for r in runs], ["shared", "exclusive"] * 2)
        self.assertIn("printed only, not used", text)
        self.assertNotIn("unreliable", text)

    def test_failed_output_mode_is_reported_without_fallback(self):
        sd = FakeSplitSD(out_latency={"shared": 0.025, "exclusive": 0.006},
                         out_jitter={"shared": 0.003, "exclusive": 0.0003}, fail_exclusive=True)
        rc, text = self.run_split(sd, ["--blocks", "128", "--runs", "1", "--clicks", "2"])
        self.assertEqual(rc, 0, text)
        self.assertIn("out exclusive in shared: FAILED: RuntimeError: Error opening OutputStream", text)
        self.assertNotIn("exclusive output gain", text)
        self.assertEqual(len(sd.app_latency["exclusive"]), 0)


if __name__ == "__main__":
    unittest.main()
