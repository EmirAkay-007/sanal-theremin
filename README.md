# Sanal Theremin

A virtual theremin that runs entirely on your own computer. A webcam tracks
both hands: the right hand sets a continuous pitch, the left hand sets the
volume. No cloud, no network; hand tracking and sound synthesis run locally.

Goals: low latency, jitter-free pitch, and an architecture that is understood
layer by layer. Main platform is Windows 11; Ubuntu 24.04 is tested later for
comparison.

## Status

**Phase 0 (environment and measurements) and Phase 1 (audio engine, played
with the mouse) are done; Phase 2 (hand tracking, no sound) is in progress.** The repository
holds the setup scripts, the Phase 0 measurement tools (`tools/`, run guide in
[`docs/faz0.md`](docs/faz0.md)), the measured
numbers ([`docs/olcumler.md`](docs/olcumler.md)) and the design documents.
Phase 0 settled WASAPI shared mode, 256-sample blocks at 48000 Hz and the
DSHOW camera backend at 640x480 ([`docs/kararlar.md`](docs/kararlar.md)).

Phase 1 built the pure DSP core and mapping (`src/theremin/`), a camera
simulation, an offline renderer that writes a WAV and a spectrogram without a
sound card (`python tools/render_offline.py scenario`), the real-time audio
engine (`theremin.audio.engine`, a sounddevice stream around the DSP core)
with a headless probe for lost blocks and callback timing
(`tools/engine_probe.py`), and the mouse-played theremin
(`tools/mouse_theremin.py`: pitch on x, volume on y, outside the window =
hand lost, switchable camera simulation, blind A/B and ABX tests of the glide
time constant, lost-block counter and closing summary). It was accepted after
a 10-minute run under everyday use (window dragging, browser, minimizing, Task
Manager) with no lost blocks; the ear tests chose glide 15 ms, attack 10 ms
and release 40 ms as a pre-selection. Run guide for all of Phase 1:
[`docs/faz1.md`](docs/faz1.md).

Phase 2 measures the tracking side before hands drive the sound: a camera
thread that always hands over the newest frame with per-frame timestamps,
MediaPipe Hand Landmarker in VIDEO mode on the CPU, the palm centre, single
landmarks and the hand size as control features, and
`tools/hand_probe.py` (overlay, stage times, raw per-frame record,
`--reanalyze`). The model is downloaded once with
`python scripts/fetch_model.py` (SHA-256 checked). Run guide:
[`docs/faz2.md`](docs/faz2.md).

| Phase | Scope |
|---|---|
| 0 | Environment, camera and audio latency measurements |
| 1 | Audio engine on its own, played with the mouse (with a camera simulation mode) |
| 2 | Hand tracking on its own (MediaPipe Hand Landmarker, Tasks API) |
| 3 | Integration: hands drive the sound |

## Planned architecture

```
camera thread -> hand landmarks (MediaPipe) -> control signal -> filter -> mapping
                                                                             |
                                                  target pitch / volume (shared state)
                                                                             v
                                              audio engine (real-time callback, sounddevice)
```

- Vision runs at camera rate (~30-60 Hz), audio at sample rate. The audio
  callback never blocks; it reads the latest target and glides to it per
  sample.
- Pitch is mapped exponentially (equal hand distance = equal musical interval).
- Every layer runs on its own: the audio engine can be played with the mouse,
  tracking can run silently.

## Setup

Python 3.12 is required.

Windows (PowerShell, from the repository root):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_venv.ps1
.\.venv\Scripts\Activate.ps1
```

Ubuntu 24.04:

```bash
sudo apt install python3.12-venv libportaudio2 libegl1
bash scripts/setup_venv.sh
source .venv/bin/activate
```

## Documentation

Design documents are in Turkish, under [`docs/`](docs/):
[research and architecture](docs/arge.md),
[Phase 0/1 plan](docs/plan-faz0-faz1.md),
[Phase 1 run guide](docs/faz1.md),
[decision log](docs/kararlar.md),
[measurements](docs/olcumler.md).
