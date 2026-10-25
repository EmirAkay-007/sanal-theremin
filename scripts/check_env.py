"""Environment checks run by scripts/setup_venv.ps1 and scripts/setup_venv.sh.

Run with the venv's interpreter:  python scripts/check_env.py

Checks:
  1. Python version is 3.12 and the interpreter runs inside a venv.
  2. sys.path holds only venv or base-installation paths, so nothing leaks in
     from PYTHONPATH (e.g. ROS 2 on Ubuntu). sys.path[0] is exempt: it is the
     script's directory, or '' when run with -c. This repository's src/ is
     allowed too: the editable install of the theremin package
     ("pip install -e .") puts it on sys.path through a .pth file.
  3. Exactly one package provides cv2. mediapipe depends on
     opencv-contrib-python; a second OpenCV package overwrites the same cv2
     module.
  4. The theremin package is importable from this repository's src/
     (editable install done by the setup scripts).
  5. The MediaPipe model file (models/hand_landmarker.task, Phase 2) is
     there and its SHA-256 matches. Only a warning: the setup scripts run
     before "python scripts/fetch_model.py".

Exit code 0 when all checks pass, 1 otherwise. sounddevice is not imported
here: on Linux it needs the system library libportaudio2, which is not a
venv installation error.
"""

from __future__ import annotations

import importlib.util
import sys
from importlib import metadata
from pathlib import Path

REQUIRED_PYTHON = (3, 12)

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"

# Every distribution on PyPI that installs a cv2 module.
OPENCV_PACKAGES = (
    "opencv-python",
    "opencv-contrib-python",
    "opencv-python-headless",
    "opencv-contrib-python-headless",
)


def _is_within(path: Path, roots: list[Path]) -> bool:
    return any(path == root or root in path.parents for root in roots)


def check_python() -> list[str]:
    errors = []
    if sys.version_info[:2] != REQUIRED_PYTHON:
        errors.append(
            f"Python {sys.version_info.major}.{sys.version_info.minor} found, "
            f"{REQUIRED_PYTHON[0]}.{REQUIRED_PYTHON[1]} required."
        )
    if sys.prefix == sys.base_prefix:
        errors.append(f"Not running inside a venv (sys.prefix = {sys.prefix}).")
    return errors


def check_sys_path() -> list[str]:
    # On Ubuntu the base prefix is /usr, so this check catches paths such as
    # /opt/ros/... or ~/..., not a PYTHONPATH that points elsewhere under /usr.
    roots = {
        Path(p).resolve()
        for p in (sys.prefix, sys.exec_prefix, sys.base_prefix, sys.base_exec_prefix)
    }
    allowed = sorted(roots) + [SRC_DIR]
    foreign = [
        entry
        for entry in sys.path[1:]
        if not _is_within(Path(entry).resolve(), allowed)
    ]
    return [f"sys.path entry outside the venv and base Python: {entry}" for entry in foreign]


def _distribution_names() -> set[str]:
    names = set()
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        if name:
            names.add(name.lower().replace("_", "-"))
    return names


def check_opencv() -> list[str]:
    installed = _distribution_names()
    found = [pkg for pkg in OPENCV_PACKAGES if pkg in installed]
    print(f"  OpenCV packages installed: {', '.join(found) or 'none'}")

    try:
        mp_requires = metadata.requires("mediapipe") or []
    except metadata.PackageNotFoundError:
        return ["mediapipe is not installed."]
    mp_opencv = [
        req for req in mp_requires
        if any(req.lower().startswith(pkg) for pkg in OPENCV_PACKAGES)
    ]
    print(f"  mediapipe requires: {', '.join(mp_opencv) or 'no OpenCV package'}")

    if len(found) > 1:
        return [
            "More than one OpenCV package is installed: "
            + ", ".join(found)
            + ". They overwrite the same cv2 module; keep only the one mediapipe requires."
        ]
    if not found:
        return [
            "No OpenCV package is installed. mediapipe no longer pulls one in; "
            "add opencv-python to requirements.txt."
        ]
    return []


def check_package() -> list[str]:
    spec = importlib.util.find_spec("theremin")
    if spec is None or spec.origin is None:
        return ["The theremin package is not installed. Run: python -m pip install --no-deps -e ."]
    origin = Path(spec.origin).resolve()
    print(f"  theremin imported from {origin.parent}")
    if not _is_within(origin, [SRC_DIR]):
        return [f"theremin is imported from {origin.parent}, not from {SRC_DIR}."]
    return []


def check_model() -> list[str]:
    """Warning only (printed, never an error): the model is fetched after setup."""
    try:
        from theremin import model
    except ImportError:
        print("  WARNING: theremin not importable, model not checked")
        return []
    try:
        model.verify()
        print(f"  {model.DEFAULT_MODEL_PATH} SHA-256 OK")
    except model.ModelError as exc:
        print(f"  WARNING: {exc}")
    return []


def main() -> int:
    print(f"Python {sys.version.split()[0]} at {sys.executable}")
    errors: list[str] = []
    for title, check in (
        ("Python version and venv", check_python),
        ("sys.path isolation", check_sys_path),
        ("OpenCV packages", check_opencv),
        ("theremin package (editable install)", check_package),
        ("hand landmarker model (Phase 2)", check_model),
    ):
        print(f"[check] {title}")
        result = check()
        for err in result:
            print(f"  ERROR: {err}")
        if not result:
            print("  OK")
        errors.extend(result)

    if errors:
        print(f"\n{len(errors)} check(s) failed.")
        return 1
    print("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
