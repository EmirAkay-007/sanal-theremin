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
import http.client
import os
import time
import urllib.request
from pathlib import Path

MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
             "hand_landmarker/float16/1/hand_landmarker.task")
MODEL_SHA256 = "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"
MODEL_SIZE = 7_819_105
DOWNLOAD_ATTEMPTS = 4
RETRY_WAIT_S = 2.0        # doubled after each failed attempt: 2, 4, 8 s
CHUNK = 1 << 16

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


def _expected_total(resp, start: int) -> int | None:
    """Full file size the server reports (Content-Range on 206, else Content-Length)."""
    headers = getattr(resp, "headers", None) or {}
    rng = headers.get("Content-Range")
    if rng and "/" in rng and rng.rsplit("/", 1)[1].strip().isdigit():
        return int(rng.rsplit("/", 1)[1])
    length = headers.get("Content-Length")
    return start + int(length) if length and length.strip().isdigit() else None


def fetch(path: Path = DEFAULT_MODEL_PATH, url: str = MODEL_URL, expected: str = MODEL_SHA256,
          size: int = MODEL_SIZE, opener=urllib.request.urlopen, attempts: int = DOWNLOAD_ATTEMPTS,
          sleep=time.sleep, log=None) -> tuple[str, bool]:
    """Download the model to `path` unless a file with the right hash is there.

    The bytes go to `path`.part, which is renamed only after the size and the
    hash matched, so a broken download never leaves a model file behind. A
    connection that breaks (the first download in session O1 stopped at
    7 429 728 of 7 819 105 bytes) is retried up to `attempts` times; each
    retry asks for the rest with an HTTP Range header and appends it (or
    starts over if the server ignores the range). An incomplete download is
    reported as such, never as a hash mismatch, and its .part stays for the
    next run to resume. Returns (status, downloaded): status is "present" or
    "downloaded".
    """
    path = Path(path)
    if path.is_file() and sha256_file(path) == expected:
        return "present", False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    have = tmp.stat().st_size if tmp.exists() else 0
    if have > size:
        tmp.unlink()
        have = 0
    reported = None
    problem = None
    for attempt in range(1, attempts + 1):
        if have == size:
            break
        problem = None
        headers = {"Range": f"bytes={have}-"} if have else {}
        try:
            with opener(urllib.request.Request(url, headers=headers), timeout=60) as resp:
                status = getattr(resp, "status", 200)
                if have and status != 206:          # range ignored: the whole file comes again
                    have = 0
                start = have
                reported = _expected_total(resp, start) or reported
                with open(tmp, "ab" if start else "wb") as out:
                    while block := resp.read(CHUNK):
                        out.write(block)
                        have += len(block)
        except (http.client.HTTPException, OSError) as exc:   # IncompleteRead, reset, timeout, HTTP errors
            problem = f"{type(exc).__name__}: {exc}"
        have = tmp.stat().st_size if tmp.exists() else 0
        if have > size:
            tmp.unlink()
            raise ModelError(f"download larger than expected: {have} bytes, expected {size}; not saved")
        if have == size:
            break
        if log:
            log(f"attempt {attempt}/{attempts}: download incomplete, {have} of {size} bytes"
                + (f" ({problem})" if problem else " (connection closed early)"))
        if attempt < attempts:
            sleep(RETRY_WAIT_S * 2 ** (attempt - 1))
    if have != size:
        note = f"; the server reports {reported} bytes" if reported not in (None, size) else ""
        note += f"; last error {problem}" if problem else ""
        raise ModelError(f"download incomplete: {have} of {size} bytes after {attempts} attempts{note}. "
                         f"Run the script again to resume ({tmp.name} is kept)")
    digest = sha256_file(tmp)
    if digest != expected:
        tmp.unlink()
        raise ModelError(f"downloaded file is complete ({size} bytes) but has SHA-256 {digest}, "
                         f"expected {expected}; not saved")
    os.replace(tmp, path)
    return "downloaded", True
