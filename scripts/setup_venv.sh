#!/usr/bin/env bash
# Create the project venv on Ubuntu 24.04 (secondary platform, Phase 3).
# The main platform is Windows: see scripts/setup_venv.ps1.
#
# Usage (from anywhere):  bash scripts/setup_venv.sh
#
# Steps:
#   1. python3.12 -m venv .venv   (needs the python3.12-venv apt package)
#   2. Append 'unset PYTHONPATH' to .venv/bin/activate, so ROS 2 packages
#      do not leak into the venv. It is not restored on 'deactivate';
#      open a new terminal for ROS work.
#   3. Install from requirements-linux.lock if it exists, otherwise from
#      requirements.txt and write requirements-linux.lock with
#      'pip freeze --exclude-editable' (the editable line would hold this
#      machine's path). Then install the theremin package itself in editable
#      mode without dependencies: 'pip install --no-deps -e .'.
#   4. Run scripts/check_env.py (Python version, sys.path, OpenCV, package).
#
# sounddevice also needs the system library: sudo apt install libportaudio2

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$REPO_ROOT/.venv"
LOCK="$REPO_ROOT/requirements-linux.lock"
PYTHON="python3.12"
MARKER="# sanal-theremin: keep ROS 2 PYTHONPATH out of this venv"

cd "$REPO_ROOT"

if ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo "ERROR: $PYTHON not found. Ubuntu 24.04 ships it as python3." >&2
    exit 1
fi

# 1. venv
if [[ -x "$VENV/bin/python" ]]; then
    echo "[1/4] .venv exists, reusing it"
else
    echo "[1/4] Creating .venv with $PYTHON"
    if ! "$PYTHON" -m venv "$VENV"; then
        echo "ERROR: venv creation failed. Install it with: sudo apt install python3.12-venv" >&2
        rm -rf "$VENV"
        exit 1
    fi
fi

# 2. ROS isolation in activate
if grep -qF "$MARKER" "$VENV/bin/activate"; then
    echo "[2/4] activate already unsets PYTHONPATH"
else
    echo "[2/4] Adding 'unset PYTHONPATH' to .venv/bin/activate"
    printf '\n%s\nunset PYTHONPATH\n' "$MARKER" >> "$VENV/bin/activate"
fi

# Activate in this script's shell (not the caller's), so pip and the checks
# see the same environment a user gets after 'source .venv/bin/activate'.
# shellcheck disable=SC1091
set +u
source "$VENV/bin/activate"
set -u

# 3. Dependencies
python -m pip install --upgrade pip
if [[ -f "$LOCK" ]]; then
    echo "[3/4] Installing exact versions from $(basename "$LOCK")"
    python -m pip install -r "$LOCK"
else
    echo "[3/4] No lock file; installing from requirements.txt"
    python -m pip install -r requirements.txt
    python -m pip freeze --exclude-editable > "$LOCK"
    echo "      Wrote $(basename "$LOCK")"
fi
echo "      Installing the theremin package (editable, no dependencies)"
python -m pip install --no-deps -e "$REPO_ROOT"
python -m pip show mediapipe | grep -E '^(Version|Requires):'

# 4. Checks
echo "[4/4] Checking the environment"
python scripts/check_env.py
