"""Hardware-free tests for tools/render_offline.py (Phase 1 offline renderer)."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import tempfile
import unittest
import wave
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"


def load_tool(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


render_offline = load_tool("render_offline")


def run(argv: list[str]) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = render_offline.main(argv)
    if code != 0:
        raise AssertionError(f"exit code {code}")
    return buf.getvalue()


class TestRenderOffline(unittest.TestCase):
    def test_scenario_writes_wav_and_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = run(["scenario", "--out-dir", tmp, "--name", "t"])
            with wave.open(str(Path(tmp) / "t.wav"), "rb") as w:
                self.assertEqual(w.getframerate(), 48000)
                self.assertEqual(w.getnchannels(), 1)
                self.assertEqual(w.getsampwidth(), 2)
                self.assertAlmostEqual(w.getnframes() / 48000, 16.0, delta=0.01)
            self.assertGreater((Path(tmp) / "t.png").stat().st_size, 1000)
        self.assertIn("limiter clip blocks 0, non-finite blocks 0, snaps 3", out)

    def test_tau_table_lists_all_taus(self):
        out = run(["tau-table", "--taus", "10", "30"])
        self.assertIn("15.92", out)  # fc for 10 ms
        self.assertIn("5.31", out)   # fc for 30 ms

    def test_dead_zone_report(self):
        out = run(["dead-zone", "--zones", "0", "0.03", "--seconds", "10"])
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("  0.0")]), 2)


if __name__ == "__main__":
    unittest.main()
