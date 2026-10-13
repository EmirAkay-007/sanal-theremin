# Sanal Theremin

A virtual theremin that runs entirely on your own computer. A webcam tracks
both hands: the right hand sets a continuous pitch, the left hand sets the
volume. No cloud, no network; hand tracking and sound synthesis run locally.

Goals: low latency, jitter-free pitch, and an architecture that is understood
layer by layer. Main platform is Windows 11; Ubuntu 24.04 is tested later for
comparison.

## Status

**Phase 0: environment and measurements.** The repository holds the setup
scripts, the Phase 0 measurement tools (`tools/`, run guide in
[`docs/faz0.md`](docs/faz0.md)) and the design documents. No application code
yet.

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
sudo apt install python3.12-venv libportaudio2
bash scripts/setup_venv.sh
source .venv/bin/activate
```

## Documentation

Design documents are in Turkish, under [`docs/`](docs/):
[research and architecture](docs/arge.md),
[Phase 0/1 plan](docs/plan-faz0-faz1.md),
[decision log](docs/kararlar.md),
[measurements](docs/olcumler.md).
