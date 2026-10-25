"""Hardware- and network-free tests for theremin.model and scripts/fetch_model.py."""

from __future__ import annotations

import hashlib
import http.client
import io
import tempfile
import unittest
from pathlib import Path

from theremin import model


class FakeResponse(io.BytesIO):
    """Body plus status / headers; cut_at: bytes after which the connection breaks."""

    def __init__(self, data: bytes, status=200, headers=None, cut_at=None, error=True):
        super().__init__(data if cut_at is None else data[:cut_at])
        self.status = status
        self.headers = headers or {}
        self.cut = cut_at is not None and error
        self.full = len(data)

    def read(self, n=-1):
        block = super().read(n)
        if not block and self.cut:
            raise http.client.IncompleteRead(b"", self.full - self.tell())
        return block

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def opener_for(data: bytes, cuts=(), honour_range=True, error=True):
    """Serves `data`; the k-th response breaks after cuts[k] bytes of its body."""
    calls = []

    def opener(req, timeout):
        rng = req.get_header("Range")
        calls.append(rng)
        k = len(calls) - 1
        cut = cuts[k] if k < len(cuts) else None
        if rng and honour_range:
            start = int(rng.split("=")[1].rstrip("-"))
            body = data[start:]
            return FakeResponse(body, 206, {"Content-Range": f"bytes {start}-{len(data) - 1}/{len(data)}",
                                            "Content-Length": str(len(body))}, cut, error)
        return FakeResponse(data, 200, {"Content-Length": str(len(data))}, cut, error)
    return opener, calls


class ModelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.data = b"model bytes" * 1000
        self.sha = hashlib.sha256(self.data).hexdigest()

    def tearDown(self):
        self.tmp.cleanup()

    def fetch(self, path, opener, **kw):
        self.logs = []
        return model.fetch(path, expected=self.sha, size=len(self.data), opener=opener,
                           sleep=lambda s: None, log=self.logs.append, **kw)

    def test_constants(self):
        self.assertIn("/float16/1/", model.MODEL_URL)        # a version, not "latest"
        self.assertEqual(len(model.MODEL_SHA256), 64)
        self.assertEqual(model.DEFAULT_MODEL_PATH.parent.name, "models")
        self.assertEqual(model.DEFAULT_MODEL_PATH.parent.parent, model.REPO_ROOT)

    def test_download_then_present(self):
        path = self.dir / "m" / "hand.task"
        opener, calls = opener_for(self.data)
        self.assertEqual(self.fetch(path, opener), ("downloaded", True))
        self.assertEqual(path.read_bytes(), self.data)
        self.assertEqual(model.verify(path, self.sha), self.sha)
        self.assertEqual(self.fetch(path, opener), ("present", False))
        self.assertEqual(len(calls), 1)

    def test_wrong_hash_leaves_no_file(self):
        path = self.dir / "hand.task"
        opener, _ = opener_for(b"X" * len(self.data))        # complete, wrong bytes
        with self.assertRaisesRegex(model.ModelError, "complete .* SHA-256"):
            self.fetch(path, opener)
        self.assertFalse(path.exists())
        self.assertFalse(path.with_name(path.name + ".part").exists())

    def test_existing_wrong_file_is_replaced(self):
        path = self.dir / "hand.task"
        path.write_bytes(b"old")
        opener, _ = opener_for(self.data)
        self.assertEqual(self.fetch(path, opener)[0], "downloaded")
        self.assertEqual(path.read_bytes(), self.data)

    def test_broken_connection_resumes_with_range(self):
        # Session O1: the first download broke at 7 429 728 of 7 819 105 bytes.
        path = self.dir / "hand.task"
        opener, calls = opener_for(self.data, cuts=(7000, 2000))
        self.assertEqual(self.fetch(path, opener), ("downloaded", True))
        self.assertEqual(path.read_bytes(), self.data)
        self.assertEqual(calls, [None, "bytes=7000-", "bytes=9000-"])
        self.assertEqual(len(self.logs), 2)
        self.assertIn("incomplete, 7000 of 11000 bytes", self.logs[0])
        self.assertIn("IncompleteRead", self.logs[0])

    def test_early_eof_is_incomplete_not_hash_mismatch(self):
        # A connection that just ends early (no exception) on every attempt.
        path = self.dir / "hand.task"
        opener, calls = opener_for(self.data, cuts=(3000, 1000, 1000, 1000), error=False)
        with self.assertRaisesRegex(model.ModelError, "download incomplete: 6000 of 11000 bytes"):
            self.fetch(path, opener)
        self.assertEqual(len(calls), model.DOWNLOAD_ATTEMPTS)
        self.assertFalse(path.exists())
        part = path.with_name(path.name + ".part")
        self.assertEqual(part.stat().st_size, 6000)      # kept: the next run resumes
        opener, calls = opener_for(self.data)
        self.assertEqual(self.fetch(path, opener)[0], "downloaded")
        self.assertEqual(calls, ["bytes=6000-"])
        self.assertEqual(path.read_bytes(), self.data)
        self.assertFalse(part.exists())

    def test_range_ignored_starts_over(self):
        path = self.dir / "hand.task"
        opener, calls = opener_for(self.data, cuts=(5000,), honour_range=False)
        self.assertEqual(self.fetch(path, opener)[0], "downloaded")
        self.assertEqual(calls, [None, "bytes=5000-"])
        self.assertEqual(path.read_bytes(), self.data)

    def test_network_error_retried_then_reported(self):
        path = self.dir / "hand.task"
        waits = []

        def opener(req, timeout):
            raise OSError("connection reset")
        with self.assertRaisesRegex(model.ModelError, "0 of 11000 bytes.*connection reset"):
            model.fetch(path, expected=self.sha, size=len(self.data), opener=opener, sleep=waits.append)
        self.assertEqual(waits, [2.0, 4.0, 8.0])

    def test_verify_errors(self):
        with self.assertRaises(model.ModelError):
            model.verify(self.dir / "missing.task", self.sha)
        bad = self.dir / "bad.task"
        bad.write_bytes(b"x")
        with self.assertRaisesRegex(model.ModelError, "expected"):
            model.verify(bad, self.sha)


if __name__ == "__main__":
    unittest.main()
