"""Hardware- and network-free tests for theremin.model and scripts/fetch_model.py."""

from __future__ import annotations

import hashlib
import io
import tempfile
import unittest
from pathlib import Path

from theremin import model


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def opener_for(data: bytes):
    calls = []

    def opener(url, timeout):
        calls.append(url)
        return FakeResponse(data)
    return opener, calls


class ModelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.data = b"model bytes" * 1000
        self.sha = hashlib.sha256(self.data).hexdigest()

    def tearDown(self):
        self.tmp.cleanup()

    def test_constants(self):
        self.assertIn("/float16/1/", model.MODEL_URL)        # a version, not "latest"
        self.assertEqual(len(model.MODEL_SHA256), 64)
        self.assertEqual(model.DEFAULT_MODEL_PATH.parent.name, "models")
        self.assertEqual(model.DEFAULT_MODEL_PATH.parent.parent, model.REPO_ROOT)

    def test_download_then_present(self):
        path = self.dir / "m" / "hand.task"
        opener, calls = opener_for(self.data)
        self.assertEqual(model.fetch(path, expected=self.sha, opener=opener), ("downloaded", True))
        self.assertEqual(path.read_bytes(), self.data)
        self.assertEqual(model.verify(path, self.sha), self.sha)
        self.assertEqual(model.fetch(path, expected=self.sha, opener=opener), ("present", False))
        self.assertEqual(len(calls), 1)

    def test_wrong_hash_leaves_no_file(self):
        path = self.dir / "hand.task"
        opener, _ = opener_for(b"tampered")
        with self.assertRaises(model.ModelError):
            model.fetch(path, expected=self.sha, opener=opener)
        self.assertFalse(path.exists())
        self.assertFalse(path.with_name(path.name + ".part").exists())

    def test_existing_wrong_file_is_replaced(self):
        path = self.dir / "hand.task"
        path.write_bytes(b"old")
        opener, _ = opener_for(self.data)
        self.assertEqual(model.fetch(path, expected=self.sha, opener=opener)[0], "downloaded")
        self.assertEqual(path.read_bytes(), self.data)

    def test_verify_errors(self):
        with self.assertRaises(model.ModelError):
            model.verify(self.dir / "missing.task", self.sha)
        bad = self.dir / "bad.task"
        bad.write_bytes(b"x")
        with self.assertRaisesRegex(model.ModelError, "expected"):
            model.verify(bad, self.sha)


if __name__ == "__main__":
    unittest.main()
