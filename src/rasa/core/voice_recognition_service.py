"""
Voice-recognition service — the audio-side bridge between *hearing* an utterance
and *knowing whose voice it is*.

This is the speaker-recognition twin of :class:`recognition_service.RecognitionService`.
Where that service binds camera *tracks* to people from face embeddings, this one
turns the captured *utterance audio* into a speaker embedding and matches it
against the gallery's stored voiceprints — a vision-independent answer to "who
actually spoke?".

It is intentionally thin and stateless (no background loop): voice only matters
at utterance boundaries, so the orchestrator calls :meth:`identify_utterance`
synchronously inside the turn. At startup it configures the store's dedicated
*voice* matcher from the loaded engine profile, exactly as the face service
configures the face matcher.

It is defensive: a missing backend, a too-short utterance, or an embedding
failure all degrade to "unknown / no embedding", never to a crash — so the turn
pipeline keeps working on the existing face/geometry path.
"""

from __future__ import annotations

import logging
from typing import Optional, Tuple

try:  # package import (production)
    from .voice_recognition_engine import VoiceRecognitionEngine, build_voice_engine
    from .identity_store import RecognitionResult
except ImportError:  # standalone / tests
    from voice_recognition_engine import VoiceRecognitionEngine, build_voice_engine
    from identity_store import RecognitionResult

logger = logging.getLogger("rasa.voice_recognition")


class VoiceRecognitionService:
    def __init__(self, config, identity_store,
                 engine: Optional[VoiceRecognitionEngine] = None):
        self.cfg = getattr(config, "voice", config)
        self.store = identity_store
        self.enabled = bool(getattr(self.cfg, "enabled", True))
        self._min_seconds = float(getattr(self.cfg, "min_utterance_seconds", 1.0))

        self.engine: Optional[VoiceRecognitionEngine] = None
        if not self.enabled:
            logger.info("Voice recognition disabled by config.")
            return

        self.engine = engine or build_voice_engine(self.cfg)
        p = self.engine.profile
        # Pin the store's SEPARATE voice matcher to the loaded engine.
        self.store.configure_voice_matcher(
            metric=p.metric, threshold=p.threshold, margin=p.margin,
            dim=p.dim, backend=p.backend,
        )
        if not self.engine.production_grade:
            logger.warning("VoiceRecognitionService active on a NON-production "
                           "voice backend (matching is unreliable).")

    @property
    def available(self) -> bool:
        return bool(self.enabled and self.engine is not None)

    # utterance-time API (used by the orchestrator)
    def embed_utterance(self, pcm, sample_rate: int,
                        duration_seconds: float = 0.0) -> Optional[list]:
        """Speaker embedding for an utterance, or None when voice is unavailable
        / the segment is too short to be reliable."""
        if not self.available:
            return None
        if duration_seconds and duration_seconds < self._min_seconds:
            logger.debug("Utterance %.2fs < min %.2fs — skipping voice embed",
                         duration_seconds, self._min_seconds)
            return None
        return self.engine.embed(pcm, sample_rate)

    def identify_utterance(self, pcm, sample_rate: int,
                           duration_seconds: float = 0.0
                           ) -> Tuple[RecognitionResult, Optional[list]]:
        """Embed the utterance and match it against the gallery's voiceprints.
        Returns ``(result, embedding)`` so the same vector can be reused for
        enrollment / enrichment without re-encoding."""
        emb = self.embed_utterance(pcm, sample_rate, duration_seconds)
        if not emb:
            return RecognitionResult(reason="no_voice_embedding"), None
        return self.store.recognize_voice(emb), emb
