# CLAUDE.md

Guidance for Claude (and other contributors) working in this repository.

## Project

Sanal Theremin: a local, webcam-based theremin. Right hand = continuous pitch,
left hand = volume. Owner: Emir. Current state: **Phase 0 done** (environment
and measurements; tools in `tools/`, results in `docs/olcumler.md`), Phase 1
(audio engine) next; no application code yet.

## Read first

- `docs/arge.md` - research, architecture, model choice, latency budget.
- `docs/plan-faz0-faz1.md` - Phase 0 steps and Phase 1 audio engine design.
- `docs/kararlar.md` - decision log. Decisions recorded there are settled;
  do not reopen them without the owner.
- `docs/olcumler.md` - measured numbers. Never invent measurements.

The docs are in Turkish. README, code comments and commit messages are in
English.

## Repository layout

```
.gitattributes          LF everywhere, CRLF for *.ps1
.gitignore
.vscode/settings.json   only tracked VS Code file
requirements.txt        direct dependencies, lower bounds
requirements-*.lock     exact versions per platform (windows now, linux in Phase 3)
scripts/
  setup_venv.ps1        Windows setup (main platform), ASCII only
  setup_venv.sh         Ubuntu setup (secondary)
  check_env.py          Python version, sys.path isolation, single OpenCV package
tools/                  standalone measurement scripts (one file each, argparse,
                        no imports from src/theremin); run guide: docs/faz0.md
  camera_probe.py       camera format/fps/buffer readback, open time, frame intervals
  cam_latency.py        cam-to-screen latency: automatic flash mode, ms counter mode
  audio_probe.py        WASAPI latency, underflows, loopback click round trip,
                        separate input/output modes (--test inout),
                        separate input and output streams (--test split)
tests/                  unittest, hardware-free (python -m unittest discover -s tests)
docs/                   design documents (Turkish); faz0.md = Phase 0 run guide
```

Planned (not created yet): `src/theremin/` (application),
`models/` (`*.task` files, git-ignored), `data/` (git-ignored).

## Setup and run

Windows 11, PowerShell, from the repository root:

```powershell
py -0p                                                   # list installed Pythons; 3.12 required
powershell -ExecutionPolicy Bypass -File scripts\setup_venv.ps1
.\.venv\Scripts\Activate.ps1
python scripts\check_env.py
python -m unittest discover -s tests -v
```

Ubuntu 24.04:

```bash
sudo apt install python3.12-venv libportaudio2
bash scripts/setup_venv.sh
source .venv/bin/activate      # also unsets PYTHONPATH (ROS 2 isolation)
python scripts/check_env.py
```

The setup scripts install from `requirements-<platform>.lock` when it exists;
otherwise they install from `requirements.txt` and write the lock file.

## Rules

- Python 3.12, venv + pip. Dependencies go in `requirements.txt` (direct only,
  lower bound); regenerate the platform lock after changing it.
- Do not add an OpenCV package: mediapipe pulls in `opencv-contrib-python`,
  and two OpenCV packages break `cv2`. `check_env.py` fails if two are
  installed.
- MediaPipe: use the Tasks API (`HandLandmarker`). The legacy
  `mp.solutions` API does not exist in current releases.
- Platform-independent code: `pathlib` for paths, OS-specific code in one place.
- Audio callback: no locks, I/O, `print`, per-sample Python loops or
  allocations. See `docs/plan-faz0-faz1.md`, section 3.5.
- Hardware (camera, sound card) is not available in cloud sessions: test what
  runs without it and mark the rest "to be tested on Windows".
- Git: one branch per step (`faz<N>/<topic>` from `main`), one draft PR,
  Conventional Commits. No direct pushes to `main`, no force-push; the owner
  merges.
