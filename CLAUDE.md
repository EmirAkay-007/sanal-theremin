# CLAUDE.md

Guidance for Claude (and other contributors) working in this repository.

## Project

Sanal Theremin: a local, webcam-based theremin. Right hand = continuous pitch,
left hand = volume. Owner: Emir. Current state: **Phase 0 done** (environment
and measurements; tools in `tools/`, results in `docs/olcumler.md`).
**Phase 1** (audio engine played with the mouse) is split into three PRs:
A `faz1/dsp-core` (pure DSP core, mapping, camera simulation, offline
renderer), B `faz1/audio-engine` (sounddevice stream, shared state,
statistics, headless probe), C `faz1/mouse-ui` (`tools/mouse_theremin.py`,
ear tests). A is merged; B is in review.

## Read first

- `docs/arge.md` - research, architecture, model choice, latency budget.
- `docs/plan-faz0-faz1.md` - Phase 0 steps and Phase 1 audio engine design
  (section 3; 3.8 = what PR A implemented).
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
requirements-*.lock     exact versions per platform (windows now, linux in Phase 3),
                        written with 'pip freeze --exclude-editable'
pyproject.toml          the theremin package (src layout), no dependencies listed;
                        installed with 'pip install --no-deps -e .'
scripts/
  setup_venv.ps1        Windows setup (main platform), ASCII only
  setup_venv.sh         Ubuntu setup (secondary)
  check_env.py          Python version, sys.path isolation, single OpenCV package,
                        theremin importable from src/
src/theremin/
  mapping.py            u_p/u_v -> log2 f / gain (G3-G6, -12 dBFS, dead zone),
                        hand-loss gate (hold, level-based snap, snap_id), Params tuple
  sim.py                camera simulation: 30 Hz sample-and-hold, noise,
                        vibrato, hand loss, frame intervals, test scenario
  audio/dsp.py          pure DSP core: Renderer.render(Params) -> one block
                        (closed-form smoothing, phase accumulator, limiter)
  audio/analysis.py     offline analysis (smoothing response, zipper, STFT)
  audio/engine.py       AudioEngine: sounddevice OutputStream around Renderer,
                        shared Params, allocation-free callback, start attack /
                        stop release, GIL switch interval 1 ms while running;
                        sounddevice imported lazily
  audio/stats.py        callback ring (entry time, duration, underflow) and the
                        collector thread that drains it (percentiles)
tools/                  one file each, argparse. Phase 0 measurement tools do not
                        import src/theremin; Phase 1+ tools do.
                        Run guides: docs/faz0.md (Phase 0), docs/faz1.md (Phase 1)
  camera_probe.py       camera format/fps/buffer readback, open time, frame intervals
  cam_latency.py        cam-to-screen latency: automatic flash mode, ms counter mode
  audio_probe.py        WASAPI latency, underflows, loopback click round trip,
                        separate input/output modes (--test inout),
                        separate input and output streams (--test split)
  render_offline.py     Phase 1: scenario -> WAV + spectrogram PNG (data/faz1/),
                        tau table, dead-zone report
  engine_probe.py       Phase 1 B: headless AudioEngine run, scenarios idle / cpu /
                        gil, lost blocks, callback duration and interval;
                        --reanalyze re-reports saved .npz runs
tests/                  unittest, hardware-free (python -m unittest discover -s tests)
docs/                   design documents (Turkish); faz0.md = Phase 0 run guide
```

Planned (not created yet): the rest of `src/theremin/` (Phase 1 C, Phase 2),
`models/` (`*.task` files, git-ignored). `data/` is git-ignored.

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
otherwise they install from `requirements.txt` and write the lock file with
`pip freeze --exclude-editable`. Then they install this repository's package
with `pip install --no-deps -e .`, so `import theremin` works from the venv
(tests and Phase 1+ tools need it).

Phase 1 offline renderer (no sound card):

```powershell
python tools\render_offline.py scenario        # data\faz1\scenario.wav + .png
python tools\render_offline.py tau-table
python tools\render_offline.py dead-zone
```

Phase 1 B engine probe (Windows, sound card; guide in `docs/faz1.md`):

```powershell
python tools\engine_probe.py --list
python -u tools\engine_probe.py --output-device 15 --scenario all   # 3 x 10 min
python tools\engine_probe.py --reanalyze data\faz1\engine_*.npz      # no sound card
```

## Rules

- Python 3.12, venv + pip. Dependencies go in `requirements.txt` (direct only,
  lower bound), not in `pyproject.toml`; regenerate the platform lock after
  changing it (`pip freeze --exclude-editable`). The Linux lock generated in a
  cloud session is not committed; the owner commits the Windows lock.
- Do not add an OpenCV package: mediapipe pulls in `opencv-contrib-python`,
  and two OpenCV packages break `cv2`. `check_env.py` fails if two are
  installed.
- MediaPipe: use the Tasks API (`HandLandmarker`). The legacy
  `mp.solutions` API does not exist in current releases.
- Platform-independent code: `pathlib` for paths, OS-specific code in one place.
- Audio callback: no locks, I/O, `print`, per-sample Python loops or
  allocations. See `docs/plan-faz0-faz1.md`, section 3.5. `Renderer.render()`
  and `AudioEngine.callback()` follow this (buffers preallocated, `out=`
  everywhere; tracemalloc tests guard both); keep it that way.
- `tools/`: Phase 0 measurement tools stay standalone (no `theremin` import);
  Phase 1 and later tools import the package.
- Hardware (camera, sound card) is not available in cloud sessions: test what
  runs without it and mark the rest "to be tested on Windows".
- Git: one branch per step (`faz<N>/<topic>` from `main`), one draft PR,
  Conventional Commits. No direct pushes to `main`, no force-push; the owner
  merges.
