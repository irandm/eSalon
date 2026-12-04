"""
Recognition service — the proactive bridge between seeing a face and knowing who
it is, so a known person is recognised before they speak.

It:
  - configures the store's matcher from the loaded engine at startup;
  - runs a throttled loop that embeds each live face track and binds the
    track → person_id, so the binding exists by the time the person speaks;
  - fires on_known_appeared(person_id, track_id) the first time a named person is
    recognised, so the orchestrator can greet them without waiting for speech;
  - exposes identify_crop() for the utterance path — a fast, deterministic
    "who is this + their embedding" call.

Defensive: a missing camera/engine or an unencodable face degrades to "unknown",
never a crash.
"""

from __future__ import annotations

import base64
import logging
import os
import threading
import time
from typing import Callable, Dict, Optional, Tuple

try:  # package import (production)
    from .face_recognition_engine import FaceRecognitionEngine, build_engine
    from .identity_store import RecognitionResult
except ImportError:  # standalone / tests
    from face_recognition_engine import FaceRecognitionEngine, build_engine
    from identity_store import RecognitionResult

logger = logging.getLogger("rasa.recognition")


class RecognitionService:
    def __init__(self, config, vision, identity_store,
                 engine: Optional[FaceRecognitionEngine] = None):
        self.cfg = getattr(config, "identity", config)
        self.vision = vision
        self.store = identity_store
        self.engine = engine or build_engine(self.cfg)

        # Push the engine's metric/threshold into the store so matching is
        # backend-correct.
        p = self.engine.profile
        self.store.configure_matcher(
            metric=p.metric, threshold=p.threshold, margin=p.margin,
            dim=p.dim, backend=p.backend,
        )
        if not self.engine.production_grade:
            logger.warning("RecognitionService active on a NON-production face backend.")

        # Per-track embedding cache + cooldown (don't re-embed every frame).
        self._cooldown_s = float(getattr(self.cfg, "recognition_cooldown_s", 1.5))
        self._track_state: Dict[int, Dict] = {}   # tid -> {ts, person_id, sim}
        self._lock = threading.Lock()

        # Bookkeeping so we greet a known face at most once per appearance.
        self._greeted: Dict[str, float] = {}      # person_id -> last greet ts
        self._greet_repeat_s = float(getattr(self.cfg, "greet_repeat_seconds", 120.0))
        self.on_known_appeared: Optional[Callable[[str, int], None]] = None

        self._running = False
        self._thread: Optional[threading.Thread] = None

    # lifecycle
    def start(self):
        if self._running:
            return
        # Repair records (typically manual dashboard adds) that have a photo on
        # disk but no embedding, so they become recognisable on this run.
        self.backfill_missing_embeddings()
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="recognition", daemon=True)
        self._thread.start()
        logger.info("Recognition service started (backend=%s)", self.engine.profile.backend)

    def backfill_missing_embeddings(self) -> int:
        """For each active record with a photo on disk but no embedding, read the
        image, embed it, and attach the vector. Returns the number repaired."""
        try:
            targets = self.store.embedding_backfill_targets()
        except Exception as exc:
            logger.debug("backfill target scan failed: %s", exc)
            return 0
        if not targets:
            return 0
        fixed = 0
        for pid, path in targets:
            try:
                with open(path, "rb") as fh:
                    b64 = base64.b64encode(fh.read()).decode("ascii")
                emb = self.engine.embed(b64)
                if emb and self.store.add_embedding(pid, emb, crop_b64=None, quality=0.8):
                    fixed += 1
                    logger.info("Backfilled embedding for %s from %s",
                                pid, os.path.basename(path))
                else:
                    logger.warning("Backfill: no face/embedding for %s in %s",
                                   pid, os.path.basename(path))
            except Exception as exc:
                logger.warning("Backfill failed for %s: %s", pid, exc)
        logger.info("Embedding backfill complete: %d/%d record(s) repaired",
                    fixed, len(targets))
        return fixed

    def stop(self):
        self._running = False

    # the proactive loop
    def _loop(self):
        period = 1.0 / max(0.5, float(getattr(self.cfg, "recognition_fps", 3.0)))
        while self._running:
            try:
                self._tick()
            except Exception as exc:
                logger.debug("recognition tick error: %s", exc)
            time.sleep(period)

    def _tick(self):
        scene = self.vision.get_scene_state()
        if scene.count == 0:
            return
        # Recognise the nominated speaker first, then any other unbound tracks.
        order = []
        if scene.nominated_speaker_track is not None:
            order.append(scene.nominated_speaker_track)
        for p in scene.people:
            if p.track_id not in order:
                order.append(p.track_id)

        now = time.time()
        for tid in order:
            st = self._track_state.get(tid)
            if st and (now - st["ts"]) < self._cooldown_s:
                continue
            res, _emb = self._identify_track(tid)
            if res is None:
                continue
            # Bind the track so the utterance path inherits the identity.
            if res.person_id:
                self.vision.bind_track(tid, res.person_id)
            self._maybe_greet(res, tid)

    def _identify_track(self, track_id: int) -> Tuple[Optional[RecognitionResult], Optional[list]]:
        crop = self.vision.crop_b64(track_id)
        if not crop:
            return None, None
        emb = self.engine.embed(crop)
        res = self.store.recognize(emb) if emb else RecognitionResult(reason="no_face_embedding")
        with self._lock:
            self._track_state[track_id] = {
                "ts": time.time(),
                "person_id": res.person_id,
                "sim": res.similarity,
                "embedding": emb,
            }
        return res, emb

    def _maybe_greet(self, res: RecognitionResult, track_id: int):
        if not (res.confident and res.person_id and self.on_known_appeared):
            return
        rec = self.store.get(res.person_id)
        if not rec or not rec.name:        # only greet *named* people proactively
            return
        now = time.time()
        last = self._greeted.get(res.person_id, 0.0)
        if now - last < self._greet_repeat_s:
            return
        self._greeted[res.person_id] = now
        try:
            self.on_known_appeared(res.person_id, track_id)
        except Exception as exc:
            logger.debug("on_known_appeared callback error: %s", exc)

    # utterance-time API (used by the orchestrator)
    def identify_crop(self, crop_b64: Optional[str]) -> Tuple[RecognitionResult, Optional[list]]:
        """Deterministically identify a face crop and return (result, embedding).

        This is the call the orchestrator makes at the start of a turn instead of
        building an LLM contact-sheet. ``embedding`` is returned so the same
        vector can be reused for enrollment / online enrichment without
        re-encoding."""
        if not crop_b64:
            return RecognitionResult(reason="no_crop"), None
        emb = self.engine.embed(crop_b64)
        if not emb:
            return RecognitionResult(reason="no_face_embedding"), None
        return self.store.recognize(emb), emb

    def identify_crop_attrs(self, crop_b64: Optional[str]):
        """Like ``identify_crop`` but also returns coarse on-device demographics
        ``(result, embedding, attrs)`` in a single embed pass. Used by the turn
        path to populate the soft age/gender profile locally — replacing the LLM's
        former image-based guess now that no frame is uploaded."""
        if not crop_b64:
            return RecognitionResult(reason="no_crop"), None, {}
        emb, attrs = self.engine.embed_attrs(crop_b64)
        if not emb:
            return RecognitionResult(reason="no_face_embedding"), None, attrs
        return self.store.recognize(emb), emb, attrs

    def identify_track(self, track_id: Optional[int]) -> Tuple[RecognitionResult, Optional[list]]:
        """Identify by track id, reusing a fresh cached result when available."""
        if track_id is None:
            return RecognitionResult(reason="no_track"), None
        with self._lock:
            st = self._track_state.get(track_id)
        if st and (time.time() - st["ts"]) < self._cooldown_s and st.get("embedding"):
            emb = st["embedding"]
            return self.store.recognize(emb), emb
        res, emb = self._identify_track(track_id)
        return (res or RecognitionResult(reason="no_track")), emb

    def note_interaction(self, person_id: str):
        """Mark that we already engaged this person this session (suppresses a
        duplicate proactive greeting right after a spoken turn)."""
        if person_id:
            self._greeted[person_id] = time.time()
