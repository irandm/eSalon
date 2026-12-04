"""
Audio capture and segmentation pipeline.
"""

import io
import wave
import base64
import asyncio
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Optional, Callable, Awaitable
import subprocess
import numpy as np
import imageio_ffmpeg

logger = logging.getLogger("rasa.audio")

_FFMPEG_EXE: Optional[str] = None


def _get_ffmpeg_exe() -> str:
    """Resolve the ffmpeg executable path once and cache it.

    imageio_ffmpeg.get_ffmpeg_exe() does filesystem work; calling it on
    every utterance added avoidable latency to the hot path.
    """
    global _FFMPEG_EXE
    if _FFMPEG_EXE is None:
        _FFMPEG_EXE = imageio_ffmpeg.get_ffmpeg_exe()
    return _FFMPEG_EXE


@dataclass
class Utterance:
    """A captured audio segment."""
    pcm_data: np.ndarray
    sample_rate: int
    duration_seconds: float
    rms_energy: float
    timestamp: float

    def to_wav_bytes(self) -> bytes:
        """Encode as WAV bytes."""
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(self.pcm_data.tobytes())
        return buf.getvalue()

    def to_base64_wav(self) -> str:
        """Base64-encode WAV."""
        return base64.b64encode(self.to_wav_bytes()).decode("utf-8")

    def to_base64_pcm(self) -> str:
        """Base64-encode raw PCM."""
        return base64.b64encode(self.pcm_data.tobytes()).decode("utf-8")



    def to_base64_opus(self) -> str:
        """Encode to Opus and base64. Pipes WAV through ffmpeg via
        stdin/stdout (no temp files, no disk round-trip)."""
        ffmpeg_path = _get_ffmpeg_exe()

        result = subprocess.run(
            [
                ffmpeg_path,
                "-hide_banner", "-loglevel", "error",
                "-y",
                "-f", "wav",
                "-i", "pipe:0",
                "-c:a", "libopus",
                "-b:a", "24k",
                "-f", "ogg",
                "pipe:1",
            ],
            input=self.to_wav_bytes(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        if result.returncode != 0:
            raise RuntimeError(
                "ffmpeg failed\n\n"
                f"STDERR:\n{result.stderr.decode(errors='replace')}"
            )

        return base64.b64encode(result.stdout).decode("utf-8")


class AudioCapture:
    """
    Captures audio, applies activity detection and gating,
    and yields complete segments via callback.
    """

    def __init__(self, config):
        self.cfg = config.audio
        self._running = False
        self._vad_model = None
        self._torch = None
        self._vad_window = 512
        self._buffer = deque()
        self._silence_frames = 0
        self._is_speaking = False
        self._utterance_frames: list[np.ndarray] = []

        self._muted = threading.Event()

        # Optional raw-frame sink (a thread-safe queue.Queue). When set, EVERY
        # captured mic frame is forwarded to it regardless of mute/VAD — used by the
        # continuous translator to stream the live mic to the translate model.
        # ``_sink_paused`` gates that forwarding (set while the avatar is speaking the
        # translation, so the open mic doesn't hear — and re-translate — itself).
        self._raw_sink = None
        self._sink_paused = threading.Event()

        self._cooldown_until: float = 0.0
        self._cooldown_duration_s: float = (
            config.audio.post_unmute_cooldown_ms / 1000.0
        )

    def set_raw_sink(self, sink):
        """Forward every captured mic frame to ``sink`` (a queue.Queue of int16
        frames), continuously, in addition to the normal VAD pipeline."""
        self._sink_paused.clear()
        self._raw_sink = sink

    def clear_raw_sink(self):
        self._raw_sink = None
        self._sink_paused.clear()

    def pause_raw_sink(self):
        """Stop forwarding mic frames to the sink (e.g. while playing translated
        audio) so the model never hears its own output."""
        self._sink_paused.set()

    def resume_raw_sink(self):
        self._sink_paused.clear()

    def mute(self):
        """Suppress incoming audio."""
        self._muted.set()

        if self._is_speaking:
            logger.debug("Muted during active utterance — discarding partial capture")
            self._is_speaking = False
            self._silence_frames = 0
            self._utterance_frames = []

        logger.debug("Mic muted")

    def unmute(self):
        """Resume audio capture after a cooldown."""
        self._cooldown_until = time.monotonic() + self._cooldown_duration_s
        self._muted.clear()

        self._silence_frames = 0
        self._is_speaking = False
        self._utterance_frames = []

        logger.debug(
            f"Mic unmuted (cooldown {self.cfg.post_unmute_cooldown_ms}ms)"
        )

    @property
    def is_muted(self) -> bool:
        return self._muted.is_set()

    def _in_cooldown(self) -> bool:
        return time.monotonic() < self._cooldown_until

    async def _load_vad(self):
        """Lazy-load VAD model."""
        if self._vad_model is not None:
            return

        try:
            import torch
            model, utils = torch.hub.load(
                repo_or_dir="snakers4/silero-vad",
                model="silero_vad",
                force_reload=False,
                trust_repo=True,
            )
            self._torch = torch
            self._vad_model = model
            self._vad_get_speech_prob = model
            # Silero expects a fixed window: 512 samples @16k, 256 @8k.
            self._vad_window = 512 if self.cfg.sample_rate == 16000 else 256
            logger.info("Silero VAD loaded successfully")
        except Exception as e:
            logger.warning(f"Silero VAD unavailable ({e}), falling back to energy-based VAD")
            self._vad_model = None
            self._torch = None

    def _energy_vad(self, frame: np.ndarray) -> bool:
        """Energy-based activity detection."""
        rms = np.sqrt(np.mean(frame.astype(np.float32) ** 2))
        return rms > self.cfg.energy_floor

    def _silero_vad(self, frame: np.ndarray) -> bool:
        """Model-based activity detection.

        Reuses the cached torch handle (no per-frame import) and a
        preallocated float buffer to avoid per-call allocations.
        """
        torch = self._torch
        required = self._vad_window

        audio = frame.astype(np.float32)
        audio *= (1.0 / 32768.0)
        n = len(audio)
        if n > required:
            audio = audio[:required]
        elif n < required:
            audio = np.pad(audio, (0, required - n))

        tensor = torch.from_numpy(audio)
        with torch.no_grad():
            prob = self._vad_model(tensor, self.cfg.sample_rate).item()
        return prob > self.cfg.vad_threshold

    def _is_speech(self, frame: np.ndarray) -> bool:
        """Check whether a frame contains speech."""
        if self._vad_model is not None:
            return self._silero_vad(frame)
        return self._energy_vad(frame)

    @staticmethod
    def reduce_noise(pcm: np.ndarray, sr: int) -> np.ndarray:
        """Apply noise reduction."""
        try:
            import noisereduce as nr
            reduced = nr.reduce_noise(
                y=pcm.astype(np.float32),
                sr=sr,
                stationary=True,
                prop_decrease=0.75,
            )
            return reduced.astype(np.int16)
        except ImportError:
            logger.warning("noisereduce not installed — skipping noise reduction")
            return pcm

    async def start(self, on_utterance: Callable[["Utterance"], Awaitable[None]]):
        """Begin capturing and dispatching segments."""
        import sounddevice as sd

        await self._load_vad()

        frame_samples = int(self.cfg.sample_rate * self.cfg.chunk_duration_ms / 1000)
        max_frames = int(
            self.cfg.max_recording_seconds * 1000 / self.cfg.chunk_duration_ms
        )
        silence_frames_needed = int(
            self.cfg.silence_threshold_ms / self.cfg.chunk_duration_ms
        )

        audio_queue: asyncio.Queue[np.ndarray] = asyncio.Queue()

        def _audio_callback(indata, frames, time_info, status):
            if status:
                logger.warning(f"Audio status: {status}")
            frame = indata[:, 0].copy()
            audio_queue.put_nowait(frame)
            # Continuous tap for the translator (independent of mute/VAD), unless
            # gated while the avatar is speaking. Drop on overrun rather than block.
            sink = self._raw_sink
            if sink is not None and not self._sink_paused.is_set():
                try:
                    sink.put_nowait(frame)
                except Exception:
                    pass

        self._running = True
        stream = sd.InputStream(
            samplerate=self.cfg.sample_rate,
            channels=self.cfg.channels,
            dtype=self.cfg.dtype,
            blocksize=frame_samples,
            callback=_audio_callback,
        )

        logger.info(
            f"Audio capture started: {self.cfg.sample_rate}Hz, "
            f"frame={self.cfg.chunk_duration_ms}ms, "
            f"post_unmute_cooldown={self.cfg.post_unmute_cooldown_ms}ms, "
            f"min_utterance_rms={self.cfg.min_utterance_rms}"
        )

        loop = asyncio.get_event_loop()
        use_silero = self._vad_model is not None

        with stream:
            while self._running:
                try:
                    frame = await asyncio.wait_for(audio_queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue

                if self._muted.is_set() or self._in_cooldown():
                    continue

                # Energy VAD is cheap (pure numpy) — run inline. Silero is a
                # torch model; run it in a thread so it doesn't stall the loop
                # and delay detection of the silence that ends an utterance.
                if use_silero:
                    speech_detected = await loop.run_in_executor(
                        None, self._silero_vad, frame
                    )
                else:
                    speech_detected = self._energy_vad(frame)

                if speech_detected:
                    if not self._is_speaking:
                        self._is_speaking = True
                        self._utterance_frames = []
                        self._capture_start = time.time()
                        logger.debug("Speech started")

                    self._utterance_frames.append(frame)
                    self._silence_frames = 0

                    if len(self._utterance_frames) >= max_frames:
                        await self._finalize_utterance(on_utterance)

                elif self._is_speaking:
                    self._silence_frames += 1
                    self._utterance_frames.append(frame)

                    if self._silence_frames >= silence_frames_needed:
                        await self._finalize_utterance(on_utterance)

    async def _finalize_utterance(
        self, callback: Callable[["Utterance"], Awaitable[None]]
    ):
        """Package and dispatch a completed segment."""
        pcm = np.concatenate(self._utterance_frames)

        # Reset capture state immediately so the loop can resume listening
        # while any heavy post-processing runs off the event loop.
        self._is_speaking = False
        self._silence_frames = 0
        self._utterance_frames = []

        duration = len(pcm) / self.cfg.sample_rate

        # Cheap energy gate FIRST — discard quiet segments before paying for
        # noise reduction (which can cost hundreds of ms per utterance).
        rms = float(np.sqrt(np.mean(pcm.astype(np.float32) ** 2)))
        if rms < self.cfg.min_utterance_rms:
            logger.debug(
                f"Segment discarded: {duration:.2f}s, "
                f"RMS={rms:.1f} < {self.cfg.min_utterance_rms}"
            )
            return

        if self.cfg.noise_reduce_stationary:
            loop = asyncio.get_event_loop()
            pcm = await loop.run_in_executor(
                None, self.reduce_noise, pcm, self.cfg.sample_rate
            )
            # Recompute energy after denoising for accurate reporting.
            rms = float(np.sqrt(np.mean(pcm.astype(np.float32) ** 2)))

        utterance = Utterance(
            pcm_data=pcm,
            sample_rate=self.cfg.sample_rate,
            duration_seconds=round(duration, 2),
            rms_energy=round(rms, 1),
            timestamp=getattr(self, "_capture_start", time.time()),
        )

        logger.info(
            f"Utterance captured: {utterance.duration_seconds}s, "
            f"RMS={utterance.rms_energy}"
        )

        await callback(utterance)

    def stop(self):
        """Stop the capture loop."""
        self._running = False
        logger.info("Audio capture stopping")
