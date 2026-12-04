"""
Complex-scenario cue player.

Plays short, pre-recorded cues (in رَسا's own voice) at the gating decision
points of the turn pipeline — "one at a time please", "come closer", "you're
back!", "one moment, finishing up". Unlike the latency-cover FillerPlayer
(which streams under a running turn with a grace window), a scene cue is a
deliberate one-shot that REPLACES a turn: the caller stops the filler, plays the
cue, and resumes listening.

Layout on disk (baked by ``core.generate_scene_cues``):

    assets/scene_cues/<category>/cue_NN.wav      # 24 kHz mono PCM-16

Design mirrors FillerPlayer's robustness:
  * per-category bag-shuffle, never repeating a clip back-to-back;
  * decoded to the exact TTS playback format (24 kHz mono int16);
  * safe to fail — a missing directory, an empty category, or no audio device
    all degrade to a silent no-op; the player never raises into the pipeline.
"""

import glob
import logging
import os
import random
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from .filler_player import TARGET_SR, _resample_int16

logger = logging.getLogger("rasa.scene_cue")

_MIN_CLIP_MS = 200


class SceneCuePlayer:
    """Loads categorized cue clips and plays one (blocking) on request.

    ``play(category)`` is blocking and meant to be called off the event loop
    (``await loop.run_in_executor(None, ...)``), exactly like
    ``tts_client.play_audio`` and the pipeline's beep.
    """

    def __init__(self, config=None):
        scfg = getattr(config, "scene_cues", None)
        directory = (
            os.environ.get("RASA_SCENE_CUES_DIR")
            or (getattr(scfg, "directory", None) if scfg is not None else None)
            or str(Path(__file__).resolve().parent / "assets" / "scene_cues")
        )
        self._directory = Path(directory)

        # category -> list of int16 mono clips, plus per-category shuffle state.
        self._clips: Dict[str, List[np.ndarray]] = {}
        self._bags: Dict[str, List[int]] = {}
        self._last_idx: Dict[str, int] = {}

        self._load_all()

        if self._clips:
            summary = ", ".join(f"{c}:{len(v)}" for c, v in sorted(self._clips.items()))
            logger.info("Scene-cue player ready: %s (from %s)", summary, self._directory)
        else:
            logger.warning(
                "Scene-cue player disabled: no clips under %s. "
                "Run `python -m rasa.core.generate_scene_cues` to create them.",
                self._directory,
            )

    # loading
    def _load_all(self):
        if not self._directory.is_dir():
            return
        try:
            import soundfile as sf
        except Exception as e:  # pragma: no cover - environment dependent
            logger.warning("Scene-cue player disabled: soundfile unavailable (%s)", e)
            return

        min_samples = int(TARGET_SR * _MIN_CLIP_MS / 1000)
        for cat_dir in sorted(p for p in self._directory.iterdir() if p.is_dir()):
            clips: List[np.ndarray] = []
            for p in sorted(glob.glob(str(cat_dir / "*.wav"))):
                try:
                    data, sr = sf.read(p, dtype="int16", always_2d=False)
                except Exception as e:
                    logger.warning("Skipping unreadable cue %s: %s", os.path.basename(p), e)
                    continue
                if data.ndim == 2:                       # stereo → mono
                    data = data.mean(axis=1).astype(np.int16)
                data = _resample_int16(data, sr, TARGET_SR)
                if data.size < min_samples:
                    continue
                clips.append(np.ascontiguousarray(data, dtype=np.int16))
            if clips:
                self._clips[cat_dir.name] = clips
                self._last_idx[cat_dir.name] = -1

    # query
    def available(self, category: str) -> bool:
        """True when at least one usable clip exists for ``category``."""
        return bool(self._clips.get(category))

    @property
    def categories(self) -> List[str]:
        return sorted(self._clips.keys())

    # selection (per-category bag shuffle, no immediate repeats)
    def _next_clip(self, category: str) -> Optional[np.ndarray]:
        clips = self._clips.get(category)
        if not clips:
            return None
        bag = self._bags.get(category) or []
        if not bag:
            bag = list(range(len(clips)))
            random.shuffle(bag)
            if len(bag) > 1 and bag[-1] == self._last_idx.get(category, -1):
                bag[-1], bag[0] = bag[0], bag[-1]
        idx = bag.pop()
        self._bags[category] = bag
        self._last_idx[category] = idx
        return clips[idx]

    # playback (blocking; call via run_in_executor)
    def play(self, category: str) -> bool:
        """Play one clip from ``category`` to completion. Returns True if a clip
        was actually played, False if the category is empty or audio failed."""
        clip = self._next_clip(category)
        if clip is None:
            return False
        try:
            import sounddevice as sd
            sd.play(clip, samplerate=TARGET_SR)
            sd.wait()
            return True
        except Exception as e:
            logger.debug("Scene-cue playback failed (%s): %s", category, e)
            return False
