"""
Local speech-to-text (both backends).

Wraps ``faster-whisper`` to transcribe a captured utterance's PCM into text. In
BOTH the remote ("api") and offline ("local") backends the audio is transcribed
on-device and only the text is sent onward, so raw audio is never uploaded to a
third party — it is the local replacement for the remote model's built-in ASR.

The model is loaded LAZILY on the first transcription so startup pays nothing,
and a missing dependency degrades gracefully (a clear log + empty transcript)
instead of crashing the turn.
"""

import io
import logging
import threading
import wave

import numpy as np

logger = logging.getLogger("rasa.stt")

_TRANSIENT_KEYWORDS = ("timeout", "timed out", "connection", "reset",
                       "500", "502", "503", "504")


def _is_transient(exc: Exception) -> bool:
    s = str(exc).lower()
    t = type(exc).__name__.lower()
    return (any(k in s for k in _TRANSIENT_KEYWORDS)
            or any(k in t for k in ("timeout", "connection")))


def _pcm_to_wav(pcm_int16: np.ndarray, sample_rate: int) -> bytes:
    """Wrap int16 mono PCM as WAV bytes for an audio file upload."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(np.asarray(pcm_int16, dtype=np.int16).tobytes())
    return buf.getvalue()


class WhisperSTT:
    """Lazy faster-whisper transcriber. One model instance, loaded on first use."""

    def __init__(self, config):
        self.cfg = config.stt
        self._model = None
        self._load_failed = False
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        """True unless a previous load attempt failed (e.g. package missing)."""
        return not self._load_failed

    def warm(self):
        """Eagerly load the model (call at startup) so the first visitor doesn't
        pay the one-time load latency mid-turn. Safe to call from a background
        thread; a no-op once loaded."""
        self._ensure_model()

    def _ensure_model(self):
        """Load the Whisper model once (thread-safe). Returns the model or None."""
        if self._model is not None or self._load_failed:
            return self._model
        with self._lock:
            if self._model is not None or self._load_failed:
                return self._model
            try:
                from faster_whisper import WhisperModel
            except ImportError:
                logger.error(
                    "faster-whisper is not installed — offline transcription is "
                    "unavailable. Install it with: pip install faster-whisper")
                self._load_failed = True
                return None
            device, compute_type = self._resolve_device()
            try:
                logger.info("Loading faster-whisper model=%s device=%s compute=%s …",
                            self.cfg.model_size, device, compute_type)
                self._model = WhisperModel(
                    self.cfg.model_size, device=device, compute_type=compute_type)
                logger.info("faster-whisper ready.")
            except Exception as e:
                logger.error("Failed to load faster-whisper model: %s", e)
                self._load_failed = True
        return self._model

    def _resolve_device(self) -> tuple[str, str]:
        """Resolve 'auto' device/compute_type to concrete values."""
        device = (self.cfg.device or "auto").lower()
        compute = (self.cfg.compute_type or "auto").lower()
        if device == "auto":
            device = "cpu"
            try:
                import torch
                if torch.cuda.is_available():
                    device = "cuda"
            except Exception:
                pass
        if compute == "auto":
            compute = "float16" if device == "cuda" else "int8"
        return device, compute

    def transcribe(self, pcm_int16: np.ndarray, sample_rate: int) -> str:
        """Transcribe int16 mono PCM to text. Returns '' on any failure so the
        turn can continue (the orchestrator treats '' like [inaudible])."""
        model = self._ensure_model()
        if model is None or pcm_int16 is None or len(pcm_int16) == 0:
            return ""
        try:
            # faster-whisper wants float32 in [-1, 1], 16 kHz mono. The capture
            # pipeline already produces 16 kHz mono int16 (AudioConfig).
            audio = np.asarray(pcm_int16, dtype=np.int16).astype(np.float32) / 32768.0
            if sample_rate != 16_000:
                audio = self._resample(audio, sample_rate, 16_000)
            segments, _info = model.transcribe(
                audio,
                language=(self.cfg.language or None),
                beam_size=max(1, int(self.cfg.beam_size or 1)),
                vad_filter=True,
            )
            text = "".join(seg.text for seg in segments).strip()
            logger.info("STT transcript (%.1fs audio): %r",
                        len(audio) / 16_000, text)
            return text
        except Exception as e:
            logger.error("Transcription failed: %s", e)
            return ""

    @staticmethod
    def _resample(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
        """Cheap linear resample (utterances are short; quality is sufficient)."""
        if src_sr == dst_sr:
            return audio
        n_dst = int(round(len(audio) * dst_sr / float(src_sr)))
        if n_dst <= 0:
            return audio
        x_old = np.linspace(0.0, 1.0, num=len(audio), endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=n_dst, endpoint=False)
        return np.interp(x_new, x_old, audio).astype(np.float32)


class RemoteSTT:
    """Speech-to-text via a remote OpenAI-compatible transcription model
    (e.g. ``gpt-4o-mini-transcribe``).

    NOTE: this UPLOADS the utterance audio to the endpoint each turn — unlike the
    local ``WhisperSTT`` path, the audio leaves the device. Same ``transcribe``
    contract (returns '' on any failure so the turn continues)."""

    def __init__(self, config, pool):
        self.cfg = config.stt
        self.pool = pool
        self.model = getattr(self.cfg, "api_model", "gpt-4o-mini-transcribe")
        self.language = (getattr(self.cfg, "language", "") or "").strip()
        logger.info("Remote STT ready: model=%s keys=%d",
                    self.model, getattr(pool, "key_count", 0))

    @property
    def available(self) -> bool:
        return True

    def warm(self):
        """No local model to preload (remote backend)."""
        return

    def transcribe(self, pcm_int16: np.ndarray, sample_rate: int) -> str:
        if pcm_int16 is None or len(pcm_int16) == 0:
            return ""
        wav = _pcm_to_wav(pcm_int16, sample_rate)
        last_exc = None
        for _ in range(max(1, self.pool.retry_budget)):
            client, ks = self.pool.get_client()
            try:
                params = dict(
                    model=self.model,
                    file=("utterance.wav", wav, "audio/wav"),
                    response_format="text",
                )
                if self.language:
                    params["language"] = self.language
                resp = client.audio.transcriptions.create(**params)
                self.pool.report_success(ks)
                # response_format="text" yields a plain string; be tolerant of an
                # object with a .text attribute too.
                text = resp if isinstance(resp, str) else (getattr(resp, "text", "") or "")
                text = text.strip()
                logger.info("Remote STT transcript (%.1fs audio): %r",
                            len(pcm_int16) / max(1, sample_rate), text)
                return text
            except Exception as e:
                last_exc = e
                s = str(e).lower()
                if "429" in s or "rate" in s or "quota" in s:
                    self.pool.report_rate_limit(ks, exception=e)
                    continue
                if _is_transient(e):
                    self.pool.report_error(ks)
                    continue
                self.pool.report_error(ks)
                break
        logger.error("Remote STT failed: %s", last_exc)
        return ""


def build_stt(config, pool=None):
    """Pick the STT backend from ``config.stt.backend``:
      - "api"   → ``RemoteSTT`` (uploads audio to api_model). Falls back to local
                  if no key pool was provided.
      - "local" → ``WhisperSTT`` (on-device faster-whisper).
    """
    backend = str(getattr(getattr(config, "stt", config), "backend", "local")).lower()
    if backend == "api" and pool is not None:
        return RemoteSTT(config, pool)
    return WhisperSTT(config)
