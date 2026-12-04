"""
Latency-cover filler player.

Plays short, pre-recorded "thinking out loud" clips to bridge the silence between
a visitor stopping and the real LLM+TTS reply being ready.

  - Seamless: clips are decoded to the TTS playback format (24 kHz mono int16) and
    streamed through the same sounddevice output.
  - Immediate, non-overlapping stop: when the real audio is ready the filler is
    cut within tens of ms (a ~12 ms anti-click ramp) and its stream is closed
    before the reply begins.
  - No false positives: a short grace delay means a filler is only heard if the
    gap exceeds it; a fast reply fires stop() during the grace window, silently.
  - Non-repetitive: a shuffled bag yields every clip once before reshuffling.
  - Safe to fail: a missing directory, zero clips, or no audio device degrade to
    a silent no-op.

Lifecycle (cheap, safe to call from the asyncio loop):
    player.start()   # spawn the playback thread
    player.stop()    # ramp out + join (returns well under 200 ms)
"""

import os
import glob
import random
import logging
import threading
from pathlib import Path
from typing import Optional

import numpy as np

logger = logging.getLogger("rasa.filler")

# Must match the TTS playback format (see tts_client.GEMINI_TTS_SAMPLE_RATE).
TARGET_SR = 24_000

# Defaults — overridable via a `config.fillers` namespace or RASA_FILLER_* env vars.
_DEFAULT_GRACE_MS = 2300     # don't emit a filler unless the gap exceeds this
_DEFAULT_GAP_MS = 280       # silence between consecutive fillers in one window
_DEFAULT_FADE_MS = 12       # anti-click ramp on interrupt — short, so the stop
                            # is perceptually immediate (not a stylistic fade)
_DEFAULT_BLOCK_MS = 10      # small blocks => the stop is reacted to within ~10ms
_MIN_CLIP_MS = 200          # discard clips shorter than this (likely empty)


def _resample_int16(pcm: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """Linear-resample mono int16 PCM. Safety net only; clips are authored at 24 kHz."""
    if src_sr == dst_sr or pcm.size == 0:
        return pcm
    duration = pcm.size / float(src_sr)
    dst_n = max(1, int(round(duration * dst_sr)))
    src_x = np.linspace(0.0, 1.0, num=pcm.size, endpoint=False)
    dst_x = np.linspace(0.0, 1.0, num=dst_n, endpoint=False)
    out = np.interp(dst_x, src_x, pcm.astype(np.float32))
    return np.clip(out, -32768, 32767).astype(np.int16)


class FillerPlayer:
    """
    Plays pre-recorded filler clips to cover response latency.

    Args:
        config: Application config. Optional `config.fillers` namespace may
                provide `directory`, `grace_ms`, `gap_ms`, `fade_ms`.
    """

    def __init__(self, config=None):
        fcfg = getattr(config, "fillers", None)

        def _opt(name: str, default):
            """env (RASA_FILLER_<NAME>) > config.fillers.<name> > default."""
            env = os.environ.get(f"RASA_FILLER_{name.upper()}")
            if env is not None and env != "":
                try:
                    return type(default)(env)
                except (TypeError, ValueError):
                    logger.warning(f"Bad RASA_FILLER_{name.upper()}={env!r}; using {default}")
            if fcfg is not None and getattr(fcfg, name, None) is not None:
                return getattr(fcfg, name)
            return default

        # Directory resolution: env > config > package-relative default.
        directory = (
            os.environ.get("RASA_FILLER_DIR")
            or (getattr(fcfg, "directory", None) if fcfg is not None else None)
            or str(Path(__file__).resolve().parent / "assets" / "fillers")
        )
        self._directory = Path(directory)

        self._grace_s = max(0.0, _opt("grace_ms", _DEFAULT_GRACE_MS) / 1000.0)
        self._gap_s = max(0.0, _opt("gap_ms", _DEFAULT_GAP_MS) / 1000.0)
        self._fade_s = max(0.0, _opt("fade_ms", _DEFAULT_FADE_MS) / 1000.0)
        self._block = max(1, int(TARGET_SR * _DEFAULT_BLOCK_MS / 1000))

        # Playback control.
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._stream = None  # sd.OutputStream, owned by the playback thread

        # Bag-shuffle state (persists across windows for session-wide variety).
        self._bag: list[int] = []
        self._last_idx: int = -1

        self._clips: list[np.ndarray] = self._load_clips()
        self._playing_clip: bool = False

        if self._clips:
            logger.info(
                f"Filler player ready: {len(self._clips)} clip(s) from "
                f"{self._directory} (grace={self._grace_s*1000:.0f}ms, "
                f"gap={self._gap_s*1000:.0f}ms, fade={self._fade_s*1000:.0f}ms)"
            )
        else:
            logger.warning(
                f"Filler player disabled: no usable .wav clips in {self._directory}. "
                f"Run `python -m rasa.core.generate_scene_cues --only filler` to create them."
            )

    # ------------------------------------------------------------------ #
    # Loading
    # ------------------------------------------------------------------ #
    def _load_clips(self) -> list[np.ndarray]:
        if not self._directory.is_dir():
            return []
        try:
            import soundfile as sf
        except Exception as e:  # pragma: no cover - environment dependent
            logger.warning(f"Filler player disabled: soundfile unavailable ({e})")
            return []

        paths = sorted(glob.glob(str(self._directory / "*.wav")))
        clips: list[np.ndarray] = []
        min_samples = int(TARGET_SR * _MIN_CLIP_MS / 1000)

        for p in paths:
            try:
                data, sr = sf.read(p, dtype="int16", always_2d=False)
            except Exception as e:
                logger.warning(f"Skipping unreadable filler {os.path.basename(p)}: {e}")
                continue

            if data.ndim == 2:  # stereo -> mono
                data = data.mean(axis=1).astype(np.int16)
            data = _resample_int16(data, sr, TARGET_SR)

            if data.size < min_samples:
                logger.debug(f"Skipping too-short filler {os.path.basename(p)} ({data.size} samples)")
                continue

            clips.append(np.ascontiguousarray(data, dtype=np.int16))

        return clips

    @property
    def available(self) -> bool:
        """True when there is at least one usable clip to play."""
        return bool(self._clips)

    @property
    def is_playing_clip(self) -> bool:
        """True if the filler is actively playing an audio clip."""
        return getattr(self, "_playing_clip", False)

    # ------------------------------------------------------------------ #
    # Clip selection (bag shuffle, no immediate repeats)
    # ------------------------------------------------------------------ #
    def _next_clip(self) -> np.ndarray:
        if not self._bag:
            self._bag = list(range(len(self._clips)))
            random.shuffle(self._bag)
            # Avoid repeating the last-played clip as the first of a new bag.
            if len(self._bag) > 1 and self._bag[0] == self._last_idx:
                self._bag[0], self._bag[1] = self._bag[1], self._bag[0]
        idx = self._bag.pop()
        self._last_idx = idx
        return self._clips[idx]

    # ------------------------------------------------------------------ #
    # Control surface (called from the asyncio event loop — must be cheap)
    # ------------------------------------------------------------------ #
    def start(self, on_start=None, on_finished=None):
        """Begin covering latency. Non-blocking; no-op if disabled or already running."""
        if not self._clips:
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run, args=(on_start, on_finished), name="filler-player", daemon=True
            )
            self._thread.start()

    def stop(self):
        """
        Stop covering and return promptly. Fades out any audible clip so the
        real reply can follow seamlessly. Idempotent and safe if never started.
        """
        with self._lock:
            thread = self._thread
            self._thread = None
        if thread is None:
            return

        self._stop_event.set()
        thread.join(timeout=2.0)

        if thread.is_alive():
            # Belt-and-suspenders: force the device closed if the fade overran.
            logger.warning("Filler thread did not exit in time; aborting stream")
            try:
                if self._stream is not None:
                    self._stream.abort(ignore_errors=True)
            except Exception:
                pass
            thread.join(timeout=1.0)

    # ------------------------------------------------------------------ #
    # Playback thread
    # ------------------------------------------------------------------ #
    def _run(self, on_start, on_finished):
        # Grace window: wait `self._grace_s` (env RASA_FILLER_GRACE_MS /
        # config.fillers.grace_ms / default). If stop() is called by a fast LLM
        # during this wait, exit cleanly and nothing is ever heard — behaviour
        # is byte-for-byte identical to the original silent pipeline.
        if self._stop_event.wait(timeout=self._grace_s):
            return
            
        self._playing_clip = True
        if on_start:
            on_start()
            
        try:
            import sounddevice as sd
        except Exception as e:  # pragma: no cover - environment dependent
            logger.debug(f"Filler playback unavailable (sounddevice): {e}")
            return

        stream = None
        try:
            # 'low' latency minimises device buffering, so when we stop there is
            # almost no already-queued audio to drain — the cut is immediate.
            # Some backends reject the hint; fall back to the default.
            try:
                stream = sd.OutputStream(
                    samplerate=TARGET_SR, channels=1, dtype="int16",
                    blocksize=self._block, latency="low",
                )
            except Exception:
                stream = sd.OutputStream(
                    samplerate=TARGET_SR, channels=1, dtype="int16",
                    blocksize=self._block,
                )
            stream.start()
            self._stream = stream

            # Play one clip. If stop() already fired during the grace wait above
            # (fast reply), the stop_event is set and _play_clip returns at once
            # having written nothing audible.
            if self._play_clip(stream, self._next_clip()):
                return
                
            self._playing_clip = False
            if on_finished and not self._stop_event.is_set():
                on_finished()
                
            while not self._stop_event.is_set():
                self._write_silence(stream, 0.5)

        except Exception as e:
            logger.debug(f"Filler playback error (non-critical): {e}")
        finally:
            self._playing_clip = False
            self._stream = None

            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except Exception:
                    pass

    def _play_clip(self, stream, clip: np.ndarray) -> bool:
        """
        Write one clip in small blocks. Returns True if interrupted (a short
        anti-click ramp was written), False if it finished naturally.
        """
        n = clip.size
        pos = 0
        fade_n = int(TARGET_SR * self._fade_s)

        while pos < n:
            if self._stop_event.is_set():
                # Immediate cut: ramp the next ~12 ms to zero (using the real
                # following samples) so there's no click, then stop. This is a
                # click guard, not a stylistic fade — the filler is gone in a
                # few tens of milliseconds, before the reply starts.
                tail = clip[pos:pos + fade_n].astype(np.float32)
                if tail.size > 0:
                    ramp = np.linspace(1.0, 0.0, num=tail.size, dtype=np.float32)
                    faded = np.ascontiguousarray((tail * ramp).astype(np.int16))
                    stream.write(faded)
                return True
            block = np.ascontiguousarray(clip[pos:pos + self._block])
            stream.write(block)
            pos += block.size
        return False

    def _write_silence(self, stream, seconds: float) -> bool:
        """Feed `seconds` of silence in blocks. Returns True if interrupted."""
        remaining = int(TARGET_SR * seconds)
        silence = np.zeros(self._block, dtype=np.int16)
        while remaining > 0:
            if self._stop_event.is_set():
                return True
            chunk = silence if remaining >= self._block else np.zeros(remaining, dtype=np.int16)
            stream.write(chunk)
            remaining -= chunk.size
        return False
