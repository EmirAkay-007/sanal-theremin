"""The MediaPipe hand landmarker model file: where it lives, download, SHA-256 check.

The model is not in git (.gitignore: models/*.task). scripts/fetch_model.py
downloads it once; the tracker checks the hash every time it loads it.

The URL names a model version ("float16/1"), not "latest", so the file and
its hash cannot change under us. On 2026-10-25 "latest" served the same
bytes (same SHA-256, 7 819 105 bytes).

Standard library only.
"""

from __future__ import annotations

import hashlib
import os
import urllib.request
from pathlib import Path

MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
             "hand_landmarker/float16/1/hand_landmarker.task")
MODEL_SHA256 = "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"
MODEL_SIZE = 7_819_105

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL_PATH = REPO_ROOT / "models" / "hand_landmarker.task"


class ModelError(RuntimeError):
    pass


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def verify(path: Path = DEFAULT_MODEL_PATH, expected: str = MODEL_SHA256) -> str:
    """Return the file's SHA-256; ModelError if it is missing or does not match."""
    path = Path(path)
    if not path.is_file():
        raise ModelError(f"model file not found: {path}. Run: python scripts/fetch_model.py")
    digest = sha256_file(path)
    if digest != expected:
        raise ModelError(f"model file {path} has SHA-256 {digest}, expected {expected}. "
                         "Delete it and run: python scripts/fetch_model.py")
    return digest


def fetch(path: Path = DEFAULT_MODEL_PATH, url: str = MODEL_URL, expected: str = MODEL_SHA256,
          opener=urllib.request.urlopen) -> tuple[str, bool]:
    """Download the model to `path` unless a file with the right hash is there.

    Writes to a temporary file next to the target and renames it only after
    the hash matched, so a broken download never leaves a model file behind.
    Returns (status, downloaded): status is "present" or "downloaded".
    """
    path = Path(path)
    if path.is_file() and sha256_file(path) == expected:
        return "present", False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    h = hashlib.sha256()
    try:
        with opener(url, timeout=60) as resp, open(tmp, "wb") as out:
            while block := resp.read(1 << 20):
                h.update(block)
                out.write(block)
        digest = h.hexdigest()
        if digest != expected:
            raise ModelError(f"downloaded file has SHA-256 {digest}, expected {expected}; not saved")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    return "downloaded", True
