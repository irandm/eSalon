"""
Voice-recognition engine — utterance audio → fixed-length speaker embedding.

The audio-side twin of face_recognition_engine: turns the captured utterance into
a voiceprint that depends only on who is speaking, not on the framed face. This
lets attribution follow the voice (avoiding misattribution when vision locks the
wrong face) and flags a speaker switch a mono mic alone can't detect.

Pluggable: picks the best installed backend, in order:

  1. resemblyzer — GE2E encoder, 256-d, cosine. Lightweight and ships its weights
                   in the pip package. The recommended default.
  2. speechbrain — ECAPA-TDNN, 192-d, cosine. Higher accuracy, one-time download.
  3. mfcc (fallback) — a deterministic log-mel-statistics vector (numpy only). Not
                   real speaker recognition; exists so the store and tests run
                   with zero heavy deps, and logs a loud warning.

Each backend returns an L2-normalised float32 vector and declares its metric +
thresholds for a separate voice matcher. embed() accepts a mono PCM numpy array
(int16 or float) plus its sample rate, as audio_capture.Utterance carries.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Optional

logger = logging.getLogger("rasa.voice_engine")

# Target sample rate every backend embeds at. The capture pipeline is already
# 16 kHz mono; anything else is resampled (linear) before embedding.
_TARGET_SR = 16_000


@dataclass
class VoiceEngineProfile:
    backend: str
    metric: str            # "cosine" | "euclidean"
    dim: int
    threshold: float       # accept threshold in the metric's native units
    margin: float          # ambiguity margin (top must beat runner-up by this)
    production_grade: bool


def _to_float_mono(pcm, np) -> "object":
    """Coerce an int16/float PCM array to a 1-D float32 signal in [-1, 1]."""
    arr = np.asarray(pcm)
    if arr.ndim > 1:                        # (n, channels) -> mono
        arr = arr.mean(axis=1)
    arr = arr.astype(np.float32)
    # int16 range -> [-1, 1]; already-float signals are left as-is.
    if np.issubdtype(np.asarray(pcm).dtype, np.integer):
        arr = arr / 32768.0
    return arr


def _resample_linear(sig, sr: int, target_sr: int, np) -> "object":
    if sr == target_sr or sr <= 0 or len(sig) == 0:
        return sig
    n_out = int(round(len(sig) * target_sr / float(sr)))
    if n_out <= 1:
        return sig
    x_old = np.linspace(0.0, 1.0, num=len(sig), endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=n_out, endpoint=False)
    return np.interp(x_new, x_old, sig).astype(np.float32)


class _BaseVoiceBackend:
    profile: VoiceEngineProfile

    def embed_signal(self, sig, sr: int) -> Optional["object"]:
        raise NotImplementedError


#  Resemblyzer (GE2E) — lightweight, recommended default
class _ResemblyzerBackend(_BaseVoiceBackend):
    def __init__(self):
        import numpy as np  # noqa
        from resemblyzer import VoiceEncoder
        self._np = np
        # CPU by default; resemblyzer auto-selects CUDA when available.
        self._encoder = VoiceEncoder(verbose=False)
        # Resemblyzer cosine similarity: same-speaker typically ~0.8+, different
        # speakers ~0.5. 0.75 is a safe accept line for a cooperative kiosk.
        self.profile = VoiceEngineProfile("resemblyzer", "cosine", 256, 0.75, 0.06, True)

    def embed_signal(self, sig, sr: int):
        np = self._np
        sig = _resample_linear(sig, sr, _TARGET_SR, np)
        # embed_utterance expects a float wav at 16 kHz; we skip resemblyzer's
        # preprocess_wav so we don't pull in webrtcvad. Light peak-normalise.
        peak = float(np.max(np.abs(sig))) if len(sig) else 0.0
        if peak > 0:
            sig = sig / peak
        vec = self._encoder.embed_utterance(sig)
        v = np.asarray(vec, dtype="float32")
        n = float(np.linalg.norm(v)) or 1.0
        return v / n


#  SpeechBrain ECAPA-TDNN — higher accuracy, one-time model download
class _SpeechBrainBackend(_BaseVoiceBackend):
    def __init__(self):
        import numpy as np  # noqa
        import torch  # noqa
        try:                                # package moved in newer speechbrain
            from speechbrain.inference.speaker import EncoderClassifier
        except Exception:
            from speechbrain.pretrained import EncoderClassifier
        self._np = np
        self._torch = torch
        self._model = EncoderClassifier.from_hparams(
            source="speechbrain/spkrec-ecapa-voxceleb",
            run_opts={"device": "cpu"},
        )
        # ECAPA cosine: EER cut-off sits around 0.25-0.30 on VoxCeleb.
        self.profile = VoiceEngineProfile("speechbrain", "cosine", 192, 0.30, 0.05, True)

    def embed_signal(self, sig, sr: int):
        np, torch = self._np, self._torch
        sig = _resample_linear(sig, sr, _TARGET_SR, np)
        wav = torch.from_numpy(np.ascontiguousarray(sig, dtype=np.float32)).unsqueeze(0)
        with torch.no_grad():
            emb = self._model.encode_batch(wav).squeeze().cpu().numpy()
        v = np.asarray(emb, dtype="float32").reshape(-1)
        n = float(np.linalg.norm(v)) or 1.0
        return v / n


#  MFCC / log-mel statistics fallback — deterministic, dependency-free, DEV/TEST
class _MfccBackend(_BaseVoiceBackend):
    """Frames the signal, runs an FFT, bins energy into triangular mel-ish bands,
    and summarises each band's log-energy by mean + std across frames. Same audio
    ⇒ identical vector (good for testing the store / fusion), different voices ⇒
    different vector. It does NOT generalise across sessions/recording conditions,
    so it is unsuitable for real recognition."""

    def __init__(self, n_mels: int = 32, frame_ms: float = 25.0, hop_ms: float = 10.0):
        import numpy as np  # noqa
        self._np = np
        self._n_mels = n_mels
        self._frame = int(_TARGET_SR * frame_ms / 1000.0)
        self._hop = int(_TARGET_SR * hop_ms / 1000.0)
        self._fb = self._mel_filterbank(self._frame, n_mels, _TARGET_SR, np)
        # mean + std per band.
        self.profile = VoiceEngineProfile("mfcc", "cosine", n_mels * 2, 0.85, 0.03, False)
        logger.warning(
            "Voice engine running on the MFCC fallback — this is NOT real speaker "
            "recognition. Install 'resemblyzer' (recommended) or 'speechbrain' "
            "for production voice-to-profile matching."
        )

    @staticmethod
    def _mel_filterbank(frame, n_mels, sr, np):
        n_fft = 1
        while n_fft < frame:
            n_fft <<= 1
        n_bins = n_fft // 2 + 1
        f_max = sr / 2.0
        mel = lambda f: 2595.0 * np.log10(1.0 + f / 700.0)
        inv = lambda m: 700.0 * (10.0 ** (m / 2595.0) - 1.0)
        m_pts = np.linspace(mel(0.0), mel(f_max), n_mels + 2)
        f_pts = inv(m_pts)
        bins = np.floor((n_fft + 1) * f_pts / sr).astype(int)
        bins = np.clip(bins, 0, n_bins - 1)
        fb = np.zeros((n_mels, n_bins), dtype=np.float32)
        for i in range(1, n_mels + 1):
            l, c, r = bins[i - 1], bins[i], bins[i + 1]
            for k in range(l, c):
                if c > l:
                    fb[i - 1, k] = (k - l) / (c - l)
            for k in range(c, r):
                if r > c:
                    fb[i - 1, k] = (r - k) / (r - c)
        return fb

    def embed_signal(self, sig, sr: int):
        np = self._np
        sig = _resample_linear(sig, sr, _TARGET_SR, np)
        if len(sig) < self._frame:
            sig = np.pad(sig, (0, self._frame - len(sig)))
        n_fft = self._fb.shape[1]
        n_fft = (n_fft - 1) * 2
        window = np.hanning(self._frame).astype(np.float32)
        feats = []
        for start in range(0, len(sig) - self._frame + 1, self._hop):
            frame = sig[start:start + self._frame] * window
            spec = np.abs(np.fft.rfft(frame, n=n_fft)) ** 2
            energy = self._fb @ spec
            feats.append(np.log(energy + 1e-8))
        if not feats:
            return None
        feats = np.asarray(feats, dtype=np.float32)
        v = np.concatenate([feats.mean(axis=0), feats.std(axis=0)]).astype("float32")
        n = float(np.linalg.norm(v)) or 1.0
        return v / n


#  Public engine
class VoiceRecognitionEngine:
    """Chooses and wraps the best available speaker-embedding backend. Thread-safe
    for embedding (the underlying models are used read-only per call)."""

    def __init__(self, prefer: str = "auto"):
        self._np = None
        self._backend: Optional[_BaseVoiceBackend] = None
        self._warned_embed_error = False
        self._build(prefer)

    def _build(self, prefer: str):
        import numpy as np
        self._np = np
        if prefer and prefer != "auto":
            order = [prefer]
        else:
            order = ["resemblyzer", "speechbrain", "mfcc"]
        for name in order:
            try:
                if name == "resemblyzer":
                    self._backend = _ResemblyzerBackend()
                elif name == "speechbrain":
                    self._backend = _SpeechBrainBackend()
                elif name == "mfcc":
                    self._backend = _MfccBackend()
                else:
                    continue
                logger.info("Voice engine backend: %s (metric=%s dim=%d thr=%.3f)",
                            self.profile.backend, self.profile.metric,
                            self.profile.dim, self.profile.threshold)
                return
            except Exception as exc:
                logger.info("Voice backend '%s' unavailable: %s", name, exc)
        self._backend = _MfccBackend()

    @property
    def profile(self) -> VoiceEngineProfile:
        return self._backend.profile

    @property
    def production_grade(self) -> bool:
        return self._backend.profile.production_grade

    def embed(self, pcm, sample_rate: int) -> Optional[List[float]]:
        """Return the speaker embedding for ``pcm`` (a mono int16/float numpy
        array) as a plain ``list[float]`` (JSON-friendly for the store), or
        ``None`` if the signal is empty / the backend could not run."""
        np = self._np
        if pcm is None:
            return None
        try:
            sig = _to_float_mono(pcm, np)
        except Exception as exc:
            logger.debug("voice pcm coercion failed: %s", exc)
            return None
        if len(sig) == 0:
            return None
        try:
            vec = self._backend.embed_signal(sig, int(sample_rate or _TARGET_SR))
        except Exception as exc:
            # Surface a systemic failure (bad model install, wrong dtype) ONCE so
            # it isn't silently swallowed on every utterance, then stay quiet.
            if not self._warned_embed_error:
                self._warned_embed_error = True
                logger.warning("Voice embedding raised (%s: %s) — voice matching "
                               "will be degraded until resolved.",
                               type(exc).__name__, exc)
            else:
                logger.debug("voice embed failed: %s", exc)
            return None
        if vec is None:
            return None
        return [float(x) for x in vec.tolist()]


def build_voice_engine(voice_cfg=None) -> VoiceRecognitionEngine:
    """Construct an engine from the voice config (``backend``), falling back to
    auto-detection."""
    prefer = getattr(voice_cfg, "backend", "auto") if voice_cfg else "auto"
    return VoiceRecognitionEngine(prefer=prefer or "auto")
