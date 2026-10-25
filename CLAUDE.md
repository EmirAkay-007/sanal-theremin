# CLAUDE.md

Guidance for Claude (and other contributors) working in this repository.

## Project

Sanal Theremin: a local, webcam-based theremin. Right hand = continuous pitch,
left hand = volume. Owner: Emir. Current state: **Phase 0 and Phase 1 done**.
Phase 0: environment and measurements (tools in `tools/`, results in
`docs/olcumler.md`). Phase 1 (audio engine played with the mouse, accepted
2026-10-25, `docs/kararlar.md` "Faz 1-C kabulü") came in three PRs:
A `faz1/dsp-core` (pure DSP core, mapping, camera simulation, offline
renderer), B `faz1/audio-engine` (sounddevice stream, shared state,
statistics, headless probe), C `faz1/mouse-ui` (`tools/mouse_theremin.py`,
control thread, ear tests, real-load measurement). **Phase 2 (hand tracking,
no sound) in progress** (plan approved 2026-10-25, `docs/plan-faz2.md`): PR A
`faz2/hand-tracking` (camera thread, MediaPipe tracker, features, raw record,
GIL pulse, model download, `tools/hand_probe.py`), then PR B
`faz2/tracking-measurements` (measurement scenarios a-f, jitter / spectrum /
loss analysis, 720p, exposure, silent audio engine).

## Read first

- `docs/arge.md` - research, architecture, model choice, latency budget.
- `docs/plan-faz0-faz1.md` - Phase 0 steps and Phase 1 audio engine design
  (section 3; 3.8, 3.9, 3.10 = what PRs A, B, C implemented; 3.11 = the
  LOST floor method).
- `docs/plan-faz2.md` - Phase 2 design: threads, VIDEO mode, features,
  measurements a-f, hypotheses, what MediaPipe does inside (GIL, tracking).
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
                        theremin importable from src/, model file (warning only)
  fetch_model.py        MediaPipe hand model -> models/, SHA-256 checked (Phase 2)
src/theremin/
  mapping.py            u_p/u_v -> log2 f / gain (G3-G6, -12 dBFS, dead zone),
                        hand-loss gate (hold, level-based snap, snap_id), Params tuple
  sim.py                camera simulation: 30 Hz sample-and-hold, noise,
                        vibrato, hand loss, frame intervals, test scenarios
                        (full ear-test scenario, 7 s tau probe)
  control.py            control thread: mouse / autoplay -> CameraSim -> HandGate ->
                        engine (100 Hz or simulated frame times), UI stall = hand
                        lost, A/B and ABX programs, Params/tau log, drains the
                        renderer's block record
  desktop.py            the only OS-specific code of the mouse UI: GetCursorPos,
                        right button, work area, timeBeginPeriod (no-ops elsewhere)
  notes.py              ASCII note names, cents offset, semitone lines
  audio/dsp.py          pure DSP core: Renderer.render(Params) -> one block
                        (closed-form smoothing, phase accumulator, limiter)
  audio/analysis.py     offline analysis (smoothing response, zipper, STFT)
  audio/engine.py       AudioEngine: sounddevice OutputStream around Renderer,
                        shared Params, allocation-free callback, start attack /
                        stop release, GIL switch interval 1 ms while running;
                        sounddevice imported lazily
  audio/stats.py        callback ring (entry time, duration, underflow) and the
                        collector thread that drains it (percentiles, lost blocks
                        between the deficit floors of the first and last 1 s,
                        loss events)
  audio/callback_model.py  synthetic WASAPI-like callback times (tests, --bias-check);
                        not a measurement
  audio/report.py       closing report and .npz/.json files shared by engine_probe
                        and mouse_theremin; small rises, event context
  audio/record.py       RecordingRenderer: Renderer that records each block's Params
                        and taus (allocation-free ring) for an exact replay; taus
                        switch at a block start
  camera.py             Phase 2: camera thread (DSHOW / V4L2, Phase 0 settings order),
                        newest frame, per-frame timestamps (arrival: t_ready on DSHOW,
                        t_grab on V4L2 / MSMF), duplicates, unique-fps
                        warning (< 25 fps or p50 > 40 ms), brightness, settings readout,
                        DSHOW exposure set / restore (log2 s)
  tracking.py           HandLandmarker (Tasks API, VIDEO, CPU, 2 hands), monotonic ms
                        timestamps, results as fixed arrays, mirrored labels swapped to the
                        user's hand (O1); mediapipe imported lazily
  features.py           palm centre (0, 5, 9, 13, 17), single points (9, 0, 8), hand size
                        (0-9), roles by screen half, px -> cent (regions 0.625 / 0.5 of
                        the width) and dB
  model.py              model URL (versioned), SHA-256, download (size check, retries,
                        Range resume), verify
  handrec.py            per-frame raw record (.npz/.json) written by three threads
  hand_analysis.py      summary: camera (validity, interval steps, brightness spectrum),
                        stage times, detection, UI stalls, GIL pulse (tails), run comparison
                        (rules c / d on a1), scenario f audio callbacks next to inference
  scenario.py           Phase 2 B: guided stages (still a0-aB, vibrato b, compare,
                        loss e1-e5 with cues), Runner driven by the UI clock (S starts,
                        P holds and repeats; boundaries at planned times)
  jitter.py             sigma_hf, Welch spectrum, cents, still / vibrato summaries, H1-H5
  handloss.py           scenario e: losses (<= / > 100 ms), label / half mismatch,
                        role switches and label flips by palm continuity, e4 IN delays, H7
  gilpulse.py           1 ms pulse thread: does inference hold the GIL? (on / off / ab)
tools/                  one file each, argparse. Phase 0 measurement tools do not
                        import src/theremin; Phase 1+ tools do.
                        Run guides: docs/faz0.md (Phase 0), docs/faz1.md (Phase 1),
                        docs/faz2.md (Phase 2)
  camera_probe.py       camera format/fps/buffer readback, open time, frame intervals
  cam_latency.py        cam-to-screen latency: automatic flash mode, ms counter mode
  audio_probe.py        WASAPI latency, underflows, loopback click round trip,
                        separate input/output modes (--test inout),
                        separate input and output streams (--test split)
  render_offline.py     Phase 1: scenario -> WAV + spectrogram PNG (data/faz1/),
                        tau table, dead-zone report, replay of a mouse session
  engine_probe.py       Phase 1 B: headless AudioEngine run, scenarios idle / cpu /
                        gil, lost blocks, callback duration and interval;
                        --reanalyze re-reports saved .npz runs (mouse sessions too);
                        --bias-check compares the two LOST methods on the model
  mouse_theremin.py     Phase 1 C: OpenCV window played with the mouse, camera
                        simulation, autoplay, A/B and blind ABX, live lost-block
                        counter, closing summary, session .npz/.json
  hand_probe.py         Phase 2: live hand tracking with overlay, stage times, closing
                        summary, raw record (data/faz2/), --save-frames,
                        --replay-frames (video / live_stream / image), --reanalyze;
                        B: --scenario, --exposure (DSHOW, restored on exit),
                        --audio-device (silent Phase 1 AudioEngine), --compare
tests/                  unittest, hardware-free (python -m unittest discover -s tests)
docs/                   design documents (Turkish); faz0.md = Phase 0 run guide
```

`models/` holds the downloaded `hand_landmarker.task` (git-ignored; created by
`scripts/fetch_model.py`). `data/` is git-ignored.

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
sudo apt install python3.12-venv libportaudio2 libegl1   # libegl1: mediapipe 1.x on Linux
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

Phase 2 hand probe (Windows, camera; guide in `docs/faz2.md`):

```powershell
python scripts\fetch_model.py                            # once
python -u tools\hand_probe.py                             # 120 s, q / Esc quits
python -u tools\hand_probe.py --duration 120 --gil-pulse ab --label o1-free
python tools\hand_probe.py --reanalyze data\faz2\hands_*.npz   # no camera
python -u tools\hand_probe.py --scenario still                  # B: guided stages, S starts
python tools\hand_probe.py --compare data\faz2\hands_o3-c-640_*.npz data\faz2\hands_o3-c-720_*.npz
```

Phase 1 C mouse theremin (Windows, sound card; guide and ear tests in
`docs/faz1.md` section 5; set the Windows volume to ~30 % first):

```powershell
python -u tools\mouse_theremin.py --output-device 15
python -u tools\mouse_theremin.py --output-device 15 --duration 600 --sim --autoplay full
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
  `mp.solutions` API does not exist in current releases. Phase 2: VIDEO mode
  on the tracker thread, CPU delegate, frames mirrored before inference;
  the model file is checked by SHA-256 on every load.
- Camera: `VideoCapture` only on the camera thread, highgui (`imshow`,
  `waitKeyEx`) only on the UI thread. Every camera setting a tool changes
  must be read first and restored on exit.
- `--save-frames` folders show the owner's face and room: never commit or
  upload them unless the owner asks.
- Platform-independent code: `pathlib` for paths, OS-specific code in one place.
- Audio callback: no locks, I/O, `print`, per-sample Python loops or
  allocations. See `docs/plan-faz0-faz1.md`, section 3.5. `Renderer.render()`,
  `RecordingRenderer.render()` and `AudioEngine.callback()` follow this
  (buffers preallocated, `out=` everywhere; tracemalloc tests guard them);
  keep it that way.
- Mouse UI: window text English and ASCII only (cv2.putText); keys only
  letters, digits and arrows (Turkish Q keyboard: no AltGr keys, no `i`).
  OpenCV calls stay on the UI thread; the control thread talks to it only
  through immutable tuples (UiState, Settings, Status).
- `tools/`: Phase 0 measurement tools stay standalone (no `theremin` import);
  Phase 1 and later tools import the package.
- Hardware (camera, sound card) is not available in cloud sessions: test what
  runs without it and mark the rest "to be tested on Windows".
- Git: one branch per step (`faz<N>/<topic>` from `main`), one draft PR,
  Conventional Commits. No direct pushes to `main`, no force-push; the owner
  merges.
