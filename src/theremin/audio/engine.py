"""Real-time audio output: a sounddevice OutputStream around the DSP Renderer.

Threads (docs/plan-faz0-faz1.md, sections 3.1, 3.2, 3.5):

  control thread (UI / camera loop, or the probe tool)
      engine.params = Params(...)        one reference assignment, no lock
  audio thread (PortAudio, every 256 samples = 5.33 ms at 48 kHz)
      callback(): read engine.params once -> Renderer.render() -> copy the
      mono block into every output channel -> one entry in the stats ring
  stats thread (StatsCollector)
      drains the ring and computes percentiles, outside the callback

Stream settings are the Phase 0 ones (docs/kararlar.md, decisions 8, 9 and
the 2026-10-19 Phase 0 decisions): 48000 Hz, block 256, float32,
latency 'low' (the setting that gave stream.latency 22.0 ms on WASAPI
shared), WASAPI shared mode (exclusive was measured 65-70 ms slower).

The callback takes no lock, does no I/O and no print, has no per-sample
loop and creates no array: the renderer writes into its own preallocated
buffers and the copy to the device buffer goes through a column view of
the renderer's output made once in __init__. An exception inside the
callback is caught and gives a silent, counted block, so the stream never
stops because of it.

Start and stop without a pop:
  start  the renderer's gain is set to 0 before the stream opens, so the
         first block attacks from silence (attack tau 10 ms).
  stop   the callback switches to a copy of the current targets with
         amp = 0 (release tau 40 ms); stop() waits until the rendered gain
         is below stop_floor_dbfs (-100 dBFS, below the 16-bit step) and
         only then stops the stream. stream.stop() lets the queued blocks
         play out, so the whole release is heard. From -12 dBFS this takes
         40 ms * ln(10^(88/20)) ~ 0.41 s.

GIL switch interval: start() sets sys.setswitchinterval(0.001) for the whole
process and stop() restores the previous value (docs/kararlar.md, PR #4
review). CPython asks a thread holding the GIL to release it after the switch
interval; with the default 5 ms a busy Python thread made the callback wait
long enough to skip 3947 blocks in 10 minutes on Windows, with 1 ms 5.7 (not
heard), and with 0.5 ms 113 (the GIL changed hands so often that the callback
itself was interrupted). Python code in other threads runs with more thread switches.

sounddevice is imported when a stream is opened, not at module import, so
the callback, the counters and the start/stop logic can be tested without
PortAudio (cloud sessions have no sound card).
"""

from __future__ import annotations

import math
import sys
import time

import numpy as np

from theremin.audio.dsp import BLOCK_SIZE, SAMPLE_RATE, Renderer
from theremin.audio.stats import DEFAULT_CAPACITY, CallbackRing
from theremin.mapping import Params, db_to_gain

DEFAULT_LATENCY = "low"
SWITCH_INTERVAL_S = 0.001
STOP_FLOOR_DBFS = -100.0
WASAPI_NAME = "Windows WASAPI"


def import_sounddevice():
    import sounddevice as sd

    return sd


def hostapi_name(sd, device) -> str:
    info = sd.query_devices(device, "output")
    return sd.query_hostapis(info["hostapi"])["name"]


def output_extra_settings(sd, device):
    """Host-API specific stream settings; the only OS-specific code of the engine.

    WASAPI: shared mode, as in Phase 0 (audio_probe.py passes the same
    WasapiSettings(exclusive=False)). Other host APIs (ALSA / PipeWire on
    Ubuntu, Phase 3): PortAudio defaults.
    """
    if hostapi_name(sd, device) == WASAPI_NAME:
        return sd.WasapiSettings(exclusive=False)
    return None


class AudioEngine:
    """Owns the renderer, the shared targets, the counters and the stream."""

    def __init__(
        self,
        device: int | str | None = None,
        renderer: Renderer | None = None,
        samplerate: int = SAMPLE_RATE,
        blocksize: int = BLOCK_SIZE,
        latency: str | float = DEFAULT_LATENCY,
        channels: int | None = None,
        ring_capacity: int = DEFAULT_CAPACITY,
        stop_floor_dbfs: float = STOP_FLOOR_DBFS,
        switch_interval_s: float | None = SWITCH_INTERVAL_S,
    ) -> None:
        self.renderer = renderer or Renderer(blocksize, samplerate)
        if self.renderer.block_size != blocksize or self.renderer.fs != samplerate:
            raise ValueError("renderer block size / sample rate differ from the stream's")
        self.device = device
        self.samplerate = samplerate
        self.blocksize = blocksize
        self.latency = latency
        self.channels = channels
        self.stop_floor = db_to_gain(stop_floor_dbfs)
        # None leaves the interpreter's switch interval alone.
        self.switch_interval_s = switch_interval_s
        self._saved_switch_interval: float | None = None

        # Shared targets: written by the control thread, read once per block.
        self.params = Params(self.renderer.log2f, 0.0, self.renderer.last_snap_id)
        # Used instead of params while stopping (written before _stopping).
        self._stop_params = self.params
        self._stopping = False

        # Counters, written only by the callback.
        self.callbacks = 0
        self.underflows = 0
        self.errors = 0
        self.bad_frames = 0
        self.ring = CallbackRing(ring_capacity)

        # (N, 1) view of the renderer's output buffer; np.copyto broadcasts
        # it into the (N, channels) device buffer without a temporary.
        self._col = self.renderer.out[:, np.newaxis]
        self.stream = None

    # --- control thread -----------------------------------------------------

    def set_params(self, params: Params) -> None:
        self.params = params

    def counters(self) -> dict[str, int]:
        r = self.renderer
        return {
            "callbacks": self.callbacks,
            "underflows": self.underflows,
            "errors": self.errors,
            "bad_frames": self.bad_frames,
            "clip_blocks": r.clip_blocks,
            "nonfinite_blocks": r.nonfinite_blocks,
            "snaps": r.snaps,
        }

    def _open_stream(self):
        sd = import_sounddevice()
        channels = self.channels or sd.query_devices(self.device, "output")["max_output_channels"]
        return sd.OutputStream(
            device=self.device,
            samplerate=self.samplerate,
            blocksize=self.blocksize,
            channels=channels,
            dtype="float32",
            latency=self.latency,
            extra_settings=output_extra_settings(sd, self.device),
            callback=self.callback,
        )

    def start(self) -> None:
        if self.stream is not None:
            raise RuntimeError("engine already started")
        # Attack from silence; the pitch state is kept (a snap or the glide
        # runs while the gain is still near 0).
        self.renderer.amp = 0.0
        self.renderer.phase = 0.0
        self._stopping = False
        if self.switch_interval_s is not None:
            self._saved_switch_interval = sys.getswitchinterval()
            sys.setswitchinterval(self.switch_interval_s)
        try:
            stream = self._open_stream()
            self.stream = stream
            stream.start()
        except BaseException:
            if self.stream is not None:
                self.stream.close()
                self.stream = None
            self._restore_switch_interval()
            raise

    def _restore_switch_interval(self) -> None:
        if self._saved_switch_interval is not None:
            sys.setswitchinterval(self._saved_switch_interval)
            self._saved_switch_interval = None

    def stop(self, timeout_s: float = 2.0) -> bool:
        """Release to below the stop floor, then stop and close the stream.

        Returns True if the floor was reached, False if the timeout hit first
        (the stream is closed either way).
        """
        stream = self.stream
        if stream is None:
            return True
        p = self.params
        self._stop_params = Params(p.log2f, 0.0, p.snap_id)
        self._stopping = True
        # A callback already running may still use the old targets; wait for
        # two more blocks before trusting the gain.
        first = self.callbacks + 2
        deadline = time.perf_counter() + timeout_s
        reached = False
        while time.perf_counter() < deadline:
            if self.callbacks >= first and self.renderer.amp <= self.stop_floor:
                reached = True
                break
            time.sleep(0.005)
        try:
            stream.stop()       # plays the queued blocks (the rest of the release)
        finally:
            stream.close()
            self.stream = None
            self._restore_switch_interval()
        return reached

    @property
    def stream_latency(self) -> float | None:
        return None if self.stream is None else self.stream.latency

    def __enter__(self) -> "AudioEngine":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop()

    # --- audio thread ---------------------------------------------------------

    def callback(self, outdata, frames, time_info, status) -> None:
        t0 = time.perf_counter()
        underflow = status.output_underflow
        try:
            if frames != self.blocksize:
                outdata.fill(0.0)
                self.bad_frames += 1
            else:
                params = self._stop_params if self._stopping else self.params
                self.renderer.render(params)
                np.copyto(outdata, self._col, casting="same_kind")
        except Exception:
            outdata.fill(0.0)
            self.errors += 1
        if underflow:
            self.underflows += 1
        self.callbacks += 1
        self.ring.push(t0, time.perf_counter() - t0, underflow)


def release_time_s(from_gain: float, floor_gain: float, release_tau_s: float) -> float:
    """Time for the one-pole release to fall from from_gain to floor_gain."""
    if from_gain <= floor_gain:
        return 0.0
    return release_tau_s * math.log(from_gain / floor_gain)
