"""Download the MediaPipe hand landmarker model to models/ and check its SHA-256.

Run once after the setup script, with the venv active:
    python scripts/fetch_model.py

The file is not in git (.gitignore: models/*.task). URL, expected hash and
size are in src/theremin/model.py; the download goes to a temporary file
(.part) that is renamed only when the size and the hash match. A broken
connection is retried (4 attempts, resuming with an HTTP Range request); an
incomplete download keeps its .part, and running the script again resumes
it. An existing file with the right hash is not downloaded again. Exit code
0 on success, 1 otherwise.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from theremin import model


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--path", type=Path, default=model.DEFAULT_MODEL_PATH, help="target file")
    args = p.parse_args(argv)
    print(f"Model: {model.MODEL_URL}")
    print(f"Target: {args.path}")
    try:
        status, _ = model.fetch(args.path, log=print)
    except (OSError, model.ModelError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"{status}: SHA-256 {model.MODEL_SHA256} OK ({args.path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
