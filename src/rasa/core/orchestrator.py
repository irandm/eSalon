"""
Central pipeline coordinator — identity-aware.

Per turn: build the scene state from the VisionService, nominate the active
speaker, resolve identity + coarse demographics LOCALLY, and hand the remote LLM
audio + that textual scene/recognition material in ONE call (no image is
uploaded). Then reconcile the identity decision through confidence zones + sticky
binding, execute any whitelisted DB actions, handle photo intent, decide
new-vs-continuing conversation, and speak.
"""

import asyncio
import json
import logging
import os
import queue
import threading
import time
import re
from typing import Optional

import numpy as np

from .audio_capture import AudioCapture, Utterance
from .llm_client import RasaLLMClient, TurnResponse
from .local_llm import LocalLLMClient
from .stt import WhisperSTT, build_stt
from .tts_client import RasaTTSClient
from .session_manager import SessionManager
from .avatar_bridge import AvatarBridge
from .vision_service import VisionService
from .identity_store import IdentityStore
from .recognition_service import RecognitionService
from .voice_recognition_service import VoiceRecognitionService
from .filler_player import FillerPlayer
from .scene_cue_player import SceneCuePlayer
from .sms_client import RasaSMSClient
from .key_pool import KeyRegistry, DEFAULT_LLM_TIMEOUT, DEFAULT_TTS_TIMEOUT
from .config_store import merge_and_apply_persisted, RUNTIME_CONFIG_PATH
from .archive_store import ArchiveStore

logger = logging.getLogger("rasa.orchestrator")

GREETING_KEYWORDS = ["سلام", "درود", "خسته نباشید", "صبح بخیر", "عصر بخیر", "شب بخیر",
                     "خوبی", "چطوری", "هلو", "hello", "hi", "hey", "good morning"]
_GREETING = re.compile("|".join(re.escape(k) for k in GREETING_KEYWORDS), re.I)


def _is_greeting(text: str) -> bool:
    return bool(text and text != "[inaudible]" and _GREETING.search(text[:60].strip()))


def _generate_beep(sr=24_000, vol=0.9):
    t1 = np.linspace(0, 0.08, int(sr * 0.08), endpoint=False)
    t2 = np.linspace(0, 0.10, int(sr * 0.10), endpoint=False)
    gap = np.zeros(int(sr * 0.04))
    env = lambda t: np.concatenate([np.linspace(0, 1, int(sr * 0.01)),
                                    np.ones(len(t) - 2 * int(sr * 0.01)),
                                    np.linspace(1, 0, int(sr * 0.01))])
    a = np.sin(2 * np.pi * 880 * t1) * env(t1) * vol
    b = np.sin(2 * np.pi * 1175 * t2) * env(t2) * vol
    return (np.concatenate([a, gap, b]) * 32767).astype(np.int16), sr


_BEEP_PCM, _BEEP_SR = _generate_beep()


def _play_beep():
    try:
        import sounddevice as sd
        sd.play(_BEEP_PCM, samplerate=_BEEP_SR)
        sd.wait()
    except Exception as e:
        logger.debug("Beep failed: %s", e)


def _play_pcm(pcm_data, sample_rate):
    """Play an int16 PCM buffer as one continuous (gapless) clip. Used for the
    Gemini Live reply audio and Live-synthesised lines, so playback no longer
    depends on the (possibly absent) AvalAI TTS client."""
    if pcm_data is None or len(pcm_data) == 0:
        return
    import sounddevice as sd
    sd.play(pcm_data, samplerate=sample_rate)
    sd.wait()


# Max int16 amplitude below which a translated audio chunk is treated as SILENCE.
# The live-translate model streams silence non-stop between translations; only
# genuine speech (peaks in the thousands) counts as "the avatar is speaking", so
# the anti-feedback mic gate reopens once the real translation has finished.
_TRANSLATOR_SPEECH_LEVEL = 600


class _StreamingSpeaker:
    """Plays int16 PCM chunks through one OutputStream as they arrive, draining a
    queue on a background thread. Decouples Live-API arrival from the audio device
    so the reply starts speaking ~as soon as the first chunk lands instead of after
    the whole reply is generated — the core latency win of streaming."""

    def __init__(self, sample_rate: int):
        self.sample_rate = int(sample_rate)
        self._q: "queue.Queue" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._started = False

    def start(self):
        """Open the output stream and begin draining (idempotent)."""
        if self._started:
            return
        self._started = True
        self._thread = threading.Thread(target=self._run, name="live-speaker", daemon=True)
        self._thread.start()

    def _run(self):
        try:
            import sounddevice as sd
            with sd.OutputStream(samplerate=self.sample_rate, channels=1, dtype="int16") as stream:
                while True:
                    chunk = self._q.get()
                    if chunk is None:          # sentinel → end of reply
                        break
                    stream.write(chunk)
        except Exception as e:
            logger.error("Streaming playback error: %s", e)

    @property
    def active(self) -> bool:
        """True once the stream has been started (the reply began speaking)."""
        return self._started

    def feed(self, chunk):
        """Queue one int16 PCM chunk (non-blocking)."""
        if self._started:
            self._q.put(chunk)

    def finish(self):
        """Signal end-of-stream so the drain thread can exit once caught up."""
        if self._started:
            self._q.put(None)

    def wait(self):
        """Block until all queued audio has played. Call OFF the event loop."""
        if self._thread is not None:
            self._thread.join()


class _Focus:
    __slots__ = ("track_id", "person_id", "last_active")
    def __init__(self):
        self.track_id = None
        self.person_id = None
        self.last_active = 0.0

class RasaOrchestrator:
    def __init__(self, config):
        self.config = config
        merge_and_apply_persisted(config, RUNTIME_CONFIG_PATH)

        self.audio_capture = AudioCapture(config)

        # AvalAI-backed clients (legacy "api" turn, TTS, remote STT, the dashboard
        # CEO copilot, and the idle-roast overlay). In Live mode these may not be
        # needed, so a missing AvalAI key no longer hard-stops startup — the avatar
        # runs on Gemini and only the copilot/idle-roast degrade. (max_retries=0 so
        # the OpenAI client adds no backoff on top of the pool's per-key rotation.)
        try:
            self._key_registry = KeyRegistry(config.llm)
            llm_pool = self._key_registry.create_pool("llm", max_retries=0, timeout=DEFAULT_LLM_TIMEOUT)
            tts_pool = self._key_registry.create_pool("tts", max_retries=0, timeout=DEFAULT_TTS_TIMEOUT)
            stt_pool = self._key_registry.create_pool("stt", max_retries=0, timeout=DEFAULT_TTS_TIMEOUT)
            self.llm_client = RasaLLMClient(config, pool=llm_pool)
            self.tts_client = RasaTTSClient(config, pool=tts_pool)
            # STT backend per config.stt.backend: "api" → remote transcription
            # (gpt-4o-mini-transcribe; uploads audio), "local" → on-device
            # faster-whisper. The local model (used by offline mode too) loads lazily.
            self.stt = build_stt(config, stt_pool)
        except ValueError as e:
            # No AvalAI keys. Fine when the Live backend owns the conversation; the
            # copilot + idle-roast (which still use the OpenAI-compatible client) are
            # disabled, and STT falls back to the local (no-pool) faster-whisper.
            logger.warning("AvalAI clients unavailable (%s) — dashboard copilot and "
                           "idle-roast disabled; relying on the Gemini Live backend.", e)
            self._key_registry = None
            self.llm_client = None
            self.tts_client = None
            self.stt = build_stt(config, None)

        # Gemini Live (Google AI Studio) — the audio-to-audio backend. Built only
        # when selected; a missing google-genai package or Google key surfaces a
        # clear error here rather than mid-turn. If it can't be built we log and
        # fall back to the legacy AvalAI path so the avatar still runs.
        self.live_client = None
        if (getattr(config.llm, "use_live", False)
                and str(getattr(config.llm, "backend", "api")).lower() != "local"):
            try:
                from .live_client import RasaLiveClient
                self.live_client = RasaLiveClient(config)
            except Exception as e:
                logger.error("Gemini Live backend requested but unavailable (%s). "
                             "Falling back to the legacy AvalAI path. Set GOOGLE_API_KEY "
                             "and `pip install google-genai` to enable Live.", e)
                self.live_client = None

        self.local_llm = LocalLLMClient(config)
        self.session_mgr = SessionManager(config)
        self.avatar_bridge = AvatarBridge(config)
        self.vision = VisionService(config)
        self.identity = IdentityStore(config.identity)
        # Must be the same ArchiveStore instance the DashboardAPI reads from, so
        # __main__ passes this one through rather than building its own.
        self.archive = ArchiveStore(
        os.path.join(config.identity.store_dir, "conversations"))
        # Face recognition: binds camera tracks to person records before anyone
        # speaks, plus synchronous identify_* helpers for the utterance path.
        self.recognition = RecognitionService(config, self.vision, self.identity)
        # Voice-to-profile association: a vision-independent identity for whoever
        # actually spoke, so a wrong camera lock doesn't misattribute the utterance.
        # No-op when no backend is installed or a person has no voiceprints yet.
        self.voice = VoiceRecognitionService(config, self.identity)
        self.filler_player = FillerPlayer(config)
        # Pre-baked spoken cues for multi-speaker moments; a cue replaces an LLM
        # turn. Per-category cooldowns live in _cue_cooldowns.
        self.scene_cues = SceneCuePlayer(config)
        self._cue_cooldowns: dict[str, float] = {}
        self._focus_event = ""          # set by _focus_gate, read for cue selection
        # Outbound SMS for service-request notifications; no-op when unconfigured.
        self.sms_client = RasaSMSClient(config)

        self._running = False
        self._lock = asyncio.Lock()
        self._main_loop = None          # set in start(); used by recognition thread
        self._tasks = []
        self._last_utterance_time = time.time()
        self._last_roast_time = 0.0
        self._roast_active = False

        # Continuous translator: a persistent live-translate session, started/stopped
        # (and reconnected on a target-language change) by _translator_supervisor_loop.
        self._translator_task = None
        self._translator_stop = None
        self._translator_target = None

        # Proactive presence: welcome a visitor who steps up to the kiosk before
        # they speak, so the host feels alive rather than waiting to be addressed.
        # _welcome_seen tracks per-track dwell time; _welcomed de-dups by
        # track/person; _last_welcome_ts spaces consecutive welcomes apart.
        self._welcome_seen: dict[int, float] = {}
        self._welcomed: dict[str, float] = {}
        self._last_welcome_ts = 0.0
        self._last_welcome_line: Optional[str] = None

        # thresholds
        self._hi = config.identity.high_confidence
        self._med = config.identity.medium_confidence

    async def start(self):
        logger.info("Rabo — identity-aware host starting")
        self._main_loop = asyncio.get_event_loop()
        # Warm the local STT model in the background so the first visitor doesn't
        # wait for the one-time faster-whisper load mid-turn. Skipped in Live mode,
        # where Gemini transcribes the audio natively and Whisper is never called.
        if self.stt is not None and not self._live_mode():
            self._main_loop.run_in_executor(None, self.stt.warm)
        await self.avatar_bridge.start()
        await self.avatar_bridge.set_idle()
        self._running = True
        # Greet a known face as soon as it appears. The callback fires on the
        # recognition thread and hops back onto this loop (see _on_known_appeared).
        self.recognition.on_known_appeared = self._on_known_appeared
        self.recognition.start()
        self._tasks = [
            asyncio.create_task(self._idle_timeout_loop()),
            asyncio.create_task(self._vision_loop()),
            asyncio.create_task(self._idle_roast_loop()),
            asyncio.create_task(self._proactive_presence_loop()),
            asyncio.create_task(self._translator_supervisor_loop()),
        ]
        await self.audio_capture.start(on_utterance=self._on_utterance)

    async def stop(self):
        self._running = False
        # Tear down the continuous translator session if it's running.
        if self._translator_stop is not None:
            self._translator_stop.set()
        self.recognition.stop()
        self.audio_capture.stop()
        self.vision.stop()
        self.filler_player.stop()
        # Flush debounced identity writes (last_seen / attendance) on shutdown.
        self.identity.close()
        for t in self._tasks:
            t.cancel()
        if self._translator_task is not None:
            self._translator_task.cancel()
        await self.avatar_bridge.stop()

    # the turn
    async def _on_utterance(self, utterance: Utterance):
        async with self._lock:
            start = time.perf_counter()
            self._last_utterance_time = time.time()
            speak_task = None       # set once the reply is ready; spoken concurrently
            live_speaker = None     # streaming player, if the Live reply starts speaking
            if self._roast_active:
                self._roast_active = False
                await self.avatar_bridge.stop_camera_pip()
                await self.avatar_bridge.clear_overlay_text()

            # In translator mode the CONTINUOUS streaming session (started by the
            # supervisor) owns the live mic and plays translations in real time, so
            # the VAD-segmented utterance here is ignored — no conversational turn.
            if self._translator_mode():
                return

            try:
                self.audio_capture.mute()
                await self.avatar_bridge.set_state("thinking", 0.8)
                self.session_mgr.set_rasa_state("thinking")
                loop = asyncio.get_event_loop()

                def _started():
                    asyncio.run_coroutine_threadsafe(
                        self.avatar_bridge.set_state("speaking", 0.8), loop)

                def _finished():
                    asyncio.run_coroutine_threadsafe(
                        self.avatar_bridge.set_state("thinking", 0.8), loop)

                # Thinking-sound clips are audio; offline/text mode is silent, so
                # show a textual indicator there instead.
                if self._offline_mode():
                    await self.avatar_bridge.set_thinking_text("در حال فکر کردن")
                else:
                    self.filler_player.start(on_start=_started, on_finished=_finished)

                scene = self.vision.get_scene_state()

                # Who is speaking: correlate the VAD window with per-track lip
                # motion. Anchor to the utterance's real capture interval rather
                # than "now" (which trails by the mute + processing latency); both
                # clocks are time.time(), so lip_series timestamps line up. Clamp
                # the span to the rolling lip buffer.
                utt_dur = float(getattr(utterance, "duration_seconds", 0.0) or 0.0)
                buf = float(getattr(self.config.vision, "buffer_seconds", 3.0))
                cap_start = float(getattr(utterance, "timestamp", 0.0) or 0.0)
                if cap_start > 0.0 and utt_dur > 0.0:
                    t1 = cap_start + utt_dur
                    t0 = max(cap_start, t1 - buf)
                else:                                   # missing metadata → fallback
                    t1 = time.time()
                    t0 = t1 - min(max(utt_dur, 1.0), buf)
                active_tid, ranked = await loop.run_in_executor(
                    None, lambda: self.vision.active_speaker_during(t0, t1))

                # Was someone frontally lip-active (visibly addressing the kiosk)?
                # Captured before the geometry fallback so the listen-gate can tell
                # "addressing me" from "merely the nearest body".
                visible_speaker = active_tid is not None
                if active_tid is None:
                    active_tid = scene.nominated_speaker_track        # geometry fallback
                speaker_track = active_tid

                # Liveness: treat audio as "not live" (a recording) only when
                # FaceMesh tracked a face this window but saw essentially no lip
                # movement. The floor sits well below the active-speaker threshold
                # so a soft speaker still counts. If no face was lip-tracked, fail
                # open — we can't conclude it's a recording.
                _rows = ranked or []
                _lip_tracked = any((r.get("frontal") or 0) > 0 for r in _rows)
                _range_floor = float(getattr(self.config.vision, "lip_liveness_range_min", 0.012))
                _var_floor = float(getattr(self.config.vision, "lip_liveness_min", 0.00005))
                _min_samples = int(getattr(self.config.vision, "lip_liveness_min_samples", 3))
                # Motion = a peak-to-peak openness swing or a variance spike.
                _any_lip_motion = any(
                    (r.get("lip_range") or 0) >= _range_floor
                    or (r.get("lip_energy") or 0) >= _var_floor
                    for r in _rows)
                # Only trust a "still face" verdict with enough samples; otherwise
                # FaceMesh was starved, so fail open.
                _enough_samples = any((r.get("lip_samples") or 0) >= _min_samples
                                      for r in _rows)
                _no_live_evidence = (self.vision.lip_sensing_available and _lip_tracked
                                     and _enough_samples and not _any_lip_motion)
                speaker_live = bool(visible_speaker) or not _no_live_evidence
                if not speaker_live:
                    logger.info("Liveness verdict: not live — tracked=%s enough_samples=%s "
                                "motion=%s (range_floor=%.5f var_floor=%.5f) rows=%s",
                                _lip_tracked, _enough_samples, _any_lip_motion,
                                _range_floor, _var_floor, _rows)

                # Focus lock: ignore bystander interruptions.
                focus = getattr(self, "_focus", None)
                if focus is None:
                    self._focus = focus = _Focus()

                # Listen gate: with one mic, vision is the only "who's addressing
                # me" signal. In a crowd with a working lip signal, if no one is
                # frontally lip-active, treat it as a side conversation and stay
                # quiet (no LLM call) unless mid-conversation with a present
                # interlocutor.
                if not self._addressed_prior(visible_speaker, ranked, scene, focus):
                    logger.info("Listen-gate: no one addressing the kiosk "
                                "(count=%d ranked=%s) — staying quiet", scene.count, ranked)
                    # Rarely, note availability without intruding (opt-in, cooldowned).
                    if (getattr(self.config.scene_cues, "await_invite", False)
                            and await self._try_scene_cue("await_invite")):
                        logger.info("Scene cue 'await_invite' played (side conversation)")
                    await self._resume_listening(beep=False)
                    return

                # Who is speaking, by voice. A speaker embedding of this utterance
                # belongs to whoever produced the audio, not whichever face the
                # camera locked onto. Computed after the listen-gate (so a
                # suppressed side conversation costs nothing) and before the focus
                # gate (so a confident voice can override it).
                voice_recog, voice_emb = await loop.run_in_executor(
                    None, lambda: self.voice.identify_utterance(
                        utterance.pcm_data, utterance.sample_rate, utt_dur))
                voice_pid = (voice_recog.person_id
                             if (voice_recog.confident and voice_recog.person_id
                                 and self.identity.get(voice_recog.person_id)) else None)

                gate = self._focus_gate(focus, active_tid, scene)
                # A confident voiceprint for a different enrolled person than the
                # one we're locked on is a genuine speaker switch, not an
                # interruption — engage them. A mono mic can't tell these apart.
                if (not gate and voice_pid and voice_pid != focus.person_id
                        and getattr(self.config.voice, "allow_voice_switch", True)):
                    logger.info("Voice-switch override: locked on %s but voice is "
                                "confidently %s (a different enrolled speaker) — engaging.",
                                focus.person_id, voice_pid)
                    self._focus_event = "voice_switch"
                    gate = True

                # A pre-baked cue (one-at-a-time / come-closer / re-engage /
                # finishing-up) may replace this turn with a short spoken prompt.
                cue = self._select_scene_cue(
                    gate, self._focus_event, visible_speaker, ranked, scene)
                if cue and await self._try_scene_cue(cue):
                    logger.info("Scene cue '%s' played (event=%s) — turn replaced",
                                cue, self._focus_event)
                    await self._resume_listening()
                    return

                if not gate:
                    logger.info("Focus-lock: ignoring interruption "
                                "(focus=%s speaker=%s ranked=%s)",
                                focus.track_id, active_tid, ranked)
                    await self._resume_listening(beep=False)
                    return
                scene.nominated_speaker_track = speaker_track          # for the prompt

                # Kick off speech-to-text NOW, so it runs CONCURRENTLY with the
                # face/identity work below. Whisper runs on the GPU while
                # recognition + enrollment run on the CPU, so the two overlap
                # instead of running serially; we await the transcript just before
                # the LLM call. (Only launched once the turn is committed — past the
                # listen/focus/cue gates above — so gated-out turns cost no STT.)
                # In Live mode the audio goes to Gemini, which transcribes it
                # natively, so no local Whisper pass is launched.
                stt_future = None if self._live_mode() else loop.run_in_executor(
                    None, lambda: self.stt.transcribe(
                        utterance.pcm_data, utterance.sample_rate))

                # Face crop for the chosen speaker. Used LOCALLY for recognition +
                # enrollment only — it is never uploaded to the remote LLM (which
                # now receives audio + the textual scene state, no pixels).
                speaker_crop = await loop.run_in_executor(
                    None, lambda: self.vision.crop_b64(speaker_track))
                logger.info(
                    "Vision payload: scene.count=%d face_count=%s "
                    "speaker_crop=%s speaker_track=%s visible_speaker=%s",
                    scene.count,
                    getattr(self.vision, "face_count", "?"),
                    "none" if not speaker_crop else f"{len(speaker_crop)//1024}KB",
                    speaker_track, visible_speaker,
                )

                # Match the speaker's face against the gallery (embeddings +
                # threshold) before the LLM call. The LLM treats the verdict as
                # authoritative and only arbitrates a tentative match.
                interlocutor_id = self.session_mgr.get_interlocutor()
                # identify_crop_attrs also yields coarse age/gender from the local
                # engine, so the soft profile survives without an uploaded frame.
                recog, speaker_emb, face_attrs = await loop.run_in_executor(
                    None, lambda: self.recognition.identify_crop_attrs(speaker_crop))
                # Prefer a track-based identity if the proactive loop already
                # bound this speaker's track (steadier than a single crop).
                if speaker_track is not None and not recog.confident:
                    t_recog, t_emb = await loop.run_in_executor(
                        None, lambda: self.recognition.identify_track(speaker_track))
                    if t_recog.confident or (t_recog.person_id and not recog.person_id):
                        recog, speaker_emb = t_recog, (t_emb or speaker_emb)

                # In a multi-person frame, commit face-derived writes (enroll,
                # attach photo, bind track) only when we visually confirmed who
                # spoke; otherwise the crop is a geometry guess that could pin one
                # person's identity onto another. Reads are unaffected.
                trust_face = self._trust_speaker_face(visible_speaker, scene, ranked)
                if not trust_face:
                    logger.info("Attribution guard: speaker unconfirmed among %d "
                                "people — deferring face writes this turn", scene.count)

                #  who this is before the LLM call so a returning face is
                # greeted by name. Priority order, briefing the LLM whenever we
                # land on someone with a record:
                #   1. confident biometric match
                #   2. tentative biometric match
                #   3. the enrollment gate's match (same lenient dedup the write
                #      path uses; catches a face recognize() missed but the gate
                #      finds on file)
                #   4. the standing interlocutor (continuation / audio-only)
                resolved_pid = None
                resolved_confident = False
                resolved_from_face = False
                # 0) Confident voice match — authoritative for who spoke and
                #    independent of the framed face, so the brief follows the actual
                #    speaker rather than the locked face. Don't bind the track to
                #    this id (voice confirms the person, not which face is theirs).
                if voice_pid and getattr(self.config.voice, "voice_overrides_face", True):
                    resolved_pid, resolved_confident, resolved_from_face = voice_pid, True, False
                    if recog.confident and recog.person_id and recog.person_id != voice_pid:
                        logger.info("Identity conflict: face=%s vs voice=%s — trusting "
                                    "voice (the actual audio source).", recog.person_id, voice_pid)
                if resolved_pid is None:
                    if recog.confident and recog.person_id and self.identity.get(recog.person_id):
                        resolved_pid, resolved_confident, resolved_from_face = recog.person_id, True, True
                    elif recog.person_id and self.identity.get(recog.person_id):
                        resolved_pid, resolved_from_face = recog.person_id, True      # tentative candidate
                    elif speaker_emb:
                        # Is this face already on file?
                        should_enroll, gres = await loop.run_in_executor(
                            None, lambda: self.identity.gate_enrollment(speaker_emb))
                        if not should_enroll and gres.person_id and self.identity.get(gres.person_id):
                            resolved_pid, resolved_from_face = gres.person_id, True
                if resolved_pid is None and interlocutor_id and self.identity.get(interlocutor_id):
                    resolved_pid = interlocutor_id

                interlocutor_brief = ""
                cand_labels: dict = {}
                has_face = bool(speaker_crop) or scene.count > 0

                # The face named someone who already has a voiceprint, but the
                # spoken voice doesn't match it (a recording, a wrong face match, or
                # a different speaker). Flag it so this turn writes nothing durable
                # to their record and the model isn't told to re-label them.
                voice_contradicts = False
                if (voice_emb and resolved_pid
                        and getattr(self.config.voice, "mismatch_guard", True)):
                    vsim = self.identity.voice_similarity_to(resolved_pid, voice_emb)
                    if vsim is not None:
                        line = (self.identity.voice_accept_score()
                                - float(getattr(self.config.voice, "mismatch_margin", 0.10)))
                        if vsim < line:
                            voice_contradicts = True
                            logger.info("Voice-mismatch guard: utterance voice (sim=%.3f) does "
                                        "not match %s's voiceprint (line=%.3f) — withholding "
                                        "identity writes this turn.", vsim, resolved_pid, line)
                # Demotion (don't behave as the person) toggles separately from the
                # write-guard (don't store under them, always on).
                demote = voice_contradicts and getattr(
                    self.config.voice, "mismatch_demote_identity", True)

                if resolved_pid and not demote:
                    # Inject the dossier for confident and uncertain matches alike,
                    # so the LLM never starts blank for a known face.
                    interlocutor_brief = self.identity.get(resolved_pid).brief()

                if resolved_confident and not demote:
                    # Sticky-bind from turn one so continuation + write-back work and
                    # the proactive loop won't re-greet. force=True because a
                    # confident match outranks the hysteresis margin (how a voice
                    # switch takes effect).
                    self.session_mgr.set_interlocutor(resolved_pid, max(self._hi, 0.9), force=True)
                    # Bind the camera track only when the id came from the face.
                    if resolved_from_face and speaker_track is not None:
                        self.vision.bind_track(speaker_track, resolved_pid)
                    interlocutor_id = self.session_mgr.get_interlocutor()
                # (Uncertain-but-known matches are handled by the textual
                # recognition hint below — "closest match «name», confirm gently,
                # don't mint new" — so no labeled contact-sheet image is built.)

                recognition_hint = self._recognition_hint(
                    recog, has_face, interlocutor_id,
                    resolved_pid=resolved_pid, resolved_confident=resolved_confident)
                scene_text_full = scene.to_prompt_text()
                if recognition_hint:
                    scene_text_full = f"{scene_text_full}\n{recognition_hint}"
                voice_hint = self._voice_recognition_hint(voice_recog, recog)
                if voice_hint:
                    scene_text_full = f"{scene_text_full}\n{voice_hint}"
                if voice_contradicts:
                    rec_v = self.identity.get(resolved_pid)
                    nm = (rec_v.name if rec_v else "") or "فرد ثبت‌شده"
                    if demote:
                        scene_text_full += (
                            f"\n[هشدار هویت — تشخیص صدا] چهره شبیه «{nm}» است، اما صدای این گفته با "
                            "صدای ثبت‌شده‌ی او هم‌خوانی ندارد؛ پس هویتِ گوینده تأیید نشده است (شاید "
                            "صدای فرد دیگری پخش شده یا شخص دیگری صحبت می‌کند). قواعد این نوبت:\n"
                            "• گوینده را با هیچ نامی خطاب نکن و فرض نکن که او همان فرد ثبت‌شده است؛ "
                            "حتی اگر در تاریخچه‌ی گفتگو نامی آمده، اینجا آن را به‌کار نبر.\n"
                            "• اگر گوینده خودش را با نامی (هر نامی، حتی همان نام پرونده) معرفی کرد، آن "
                            "را قطعی نگیر و پرونده را تغییر نده؛ فقط محترمانه برای تأیید بپرس.\n"
                            "• پاسخ را عمومی و کوتاه نگه دار و در صورت لزوم هویت را محترمانه جویا شو "
                            "(مثلاً «ببخشید، شما؟»). از خطاب‌کردن با نام پرهیز کن.")
                    else:
                        scene_text_full += (
                            f"\n[هشدار هویت — تشخیص صدا] صدای این گفته با صدای ثبت‌شده‌ی «{nm}» "
                            "هم‌خوانی ندارد. اطلاعات این پرونده را تغییر نده و نام تازه‌ای روی آن "
                            "ثبت نکن؛ اگر کسی خود را با نام دیگری معرفی کرد آن را قطعی نگیر و "
                            "محترمانه برای تأیید بپرس.")
                if (not speaker_live
                        and getattr(self.config.identity, "require_lip_liveness_for_writes", True)):
                    scene_text_full += (
                        "\n[هشدار زنده‌بودن گوینده] هیچ‌کس مقابل دوربین در حال صحبت دیده نشد "
                        "(حرکت لب ثبت نشد)؛ ممکن است صدا ضبط‌شده یا از پس‌زمینه باشد. پروفایل "
                        "جدیدی نساز، برای گرفتن نام اصرار نکن، و کوتاه و محتاط پاسخ بده.")
                # Inject the live campaign + expected-target watchlist so the model
                # can pitch the active offering and bind a walk-up VIP; the resolved
                # person lets us skip re-pitching a campaign they already took.
                scene_text_full = self._inject_campaign_context(
                    scene_text_full, person_id=resolved_pid)
                # Coarse appearance the model used to read from the uploaded frame,
                # now derived locally (insightface genderage) and handed over as text.
                scene_text_full += self._demographics_hint(face_attrs)

                # Both backends are now TEXT-ONLY for the utterance: only the text
                # is sent, no audio is uploaded. Offline mode additionally keeps the
                # camera frame (it runs locally); API mode sends scene text only.
                # The transcript was launched (stt_future) before the recognition
                # work above, so by now it has largely or fully overlapped it.
                history = self.session_mgr.get_conversation_history()
                summary = self.session_mgr.get_trimmed_summary()
                # Gemini Live renders the reply audio for us; the text backends
                # leave these None and _speak_and_resume synthesises via AvalAI TTS.
                # (live_speaker is initialised at the top of the turn for cleanup.)
                reply_pcm = reply_sr = None
                live_streamed = False
                if self._live_mode():
                    # ONE Live call does it all: the utterance AUDIO is uploaded, the
                    # model transcribes it natively, reasons over the textual scene/
                    # identity context, SPEAKS the Persian reply, and returns the
                    # structured turn metadata via the report_turn tool — replacing
                    # the local STT + remote LLM + remote TTS with a single session.
                    # The reply audio is STREAMED to the speaker as each chunk lands,
                    # so the visitor hears the first words in ~2-4s instead of waiting
                    # for the whole reply to finish generating.
                    live_speaker = _StreamingSpeaker(self.live_client.OUTPUT_RATE)
                    _first_chunk = {"pending": True}

                    async def _on_live_audio(chunk, _fc=_first_chunk, _sp=live_speaker):
                        if _fc["pending"]:
                            _fc["pending"] = False
                            _sp.start()
                            # First audio → drop the thinking filler and switch the
                            # avatar to its speaking pose.
                            await loop.run_in_executor(None, self.filler_player.stop)
                            await self.avatar_bridge.set_state("speaking", 0.8)
                            await self.avatar_bridge.set_thinking_text("")
                        _sp.feed(chunk)

                    resp, reply_pcm, reply_sr = await self.live_client.run_turn(
                        audio_pcm=utterance.pcm_data,
                        sample_rate=utterance.sample_rate,
                        scene_text=scene_text_full,
                        conversation_history=history, trimmed_summary=summary,
                        interlocutor_brief=interlocutor_brief,
                        candidate_labels=cand_labels,
                        on_audio=_on_live_audio,
                    )
                    live_streamed = not _first_chunk["pending"]   # did any audio arrive?
                    # The native ASR transcript stands in for the local Whisper one.
                    user_text_stt = resp.user_speech_text
                elif self._offline_mode():
                    user_text_stt = await stt_future
                    frame = await loop.run_in_executor(None, self.vision.capture_snapshot_b64)
                    resp: TurnResponse = await loop.run_in_executor(
                        None,
                        lambda: self.local_llm.send_turn(
                            user_text=user_text_stt, frame_b64=frame,
                            scene_text=scene_text_full,
                            conversation_history=history, trimmed_summary=summary,
                            interlocutor_brief=interlocutor_brief,
                        ),
                    )
                else:
                    user_text_stt = await stt_future
                    resp = await loop.run_in_executor(
                        None,
                        lambda: self.llm_client.send_turn(
                            user_text=user_text_stt,
                            scene_text=scene_text_full,
                            conversation_history=history, trimmed_summary=summary,
                            interlocutor_brief=interlocutor_brief,
                            candidate_labels=cand_labels,
                        ),
                    )
                self.session_mgr.set_llm_latency(resp.latency_ms)
                # The model is now blind to the face, so its age/gender guess is
                # unreliable — overwrite with the local vision verdict, and drop
                # the (image-only) mood to a neutral default.
                self._apply_local_profile(resp, face_attrs)

                # Reveal Rasa's reasoning for every turn — including ignored ones,
                # so it's visible why Rasa chose to stay silent. The frontend
                # auto-hides it after a few seconds so it doesn't linger. Skipped
                # once a streamed Live reply is already speaking (the thinking panel
                # was cleared on the first chunk).
                if resp.thinking_text and not live_streamed:
                    await self.avatar_bridge.set_thinking_text(resp.thinking_text)

                # "Is the user addressing the kiosk?" is decided LOCALLY, before the
                # LLM call (the listen gate `_addressed_prior` + the focus gate +
                # the liveness check), using lip motion / frontal gaze / active
                # speaker. The model does NOT get a vote: once local gating let the
                # turn through, we speak the reply. (Garbled JSON in a crowd is still
                # a fail-safe — that's an output-quality guard, not the model judging
                # whether it was addressed.)
                # (Not applied in Live mode: there a parse "failure" only means the
                # report_turn metadata was missing — the SPOKEN reply is genuine
                # audio we heard the model produce, and it has already started
                # streaming, so there is nothing to suppress.)
                if not resp.parse_ok and scene.count >= 2 and not self._live_mode():
                    logger.info("Parse failure with %d people present — staying "
                                "quiet (fail-safe)", scene.count)
                    await self._resume_listening(beep=False)
                    return

                # The local STT transcript is authoritative for what was said; the
                # model no longer echoes it back (smaller reply). Fall back to any
                # echo only if STT came back empty.
                user_text = (user_text_stt or resp.user_speech_text or "").strip()

                # Strip machine-trigger JSON from the reply BEFORE we speak (so TTS
                # never reads it); the side-effects are applied during persistence.
                pending_triggers = self._extract_triggers(resp)

                # LATENCY: start speaking immediately and let all durable
                # persistence below run CONCURRENTLY with the speech. The reply needs
                # none of the DB writes, and the heavy writes are offloaded to a
                # thread so they neither delay the audio nor block the event loop. We
                # await the speech before releasing the turn lock, so the next turn
                # can't race these writes.
                if self._live_mode():
                    # Live reply is already streaming to the speaker; finalize it
                    # (caption + precise avatar state, then drain) concurrently with
                    # the persistence below. If nothing streamed (a failed turn), it
                    # voices the fallback text instead.
                    speak_task = asyncio.create_task(
                        self._finish_live_reply(live_speaker, resp, live_streamed))
                else:
                    speak_task = asyncio.create_task(self._speak_and_resume(
                        resp.response_text, avatar_state=resp.avatar_state,
                        age_group=resp.user_profile.get("estimated_age_group", "unknown"),
                        mood=resp.user_profile.get("detected_mood", "neutral"),
                        avatar_intensity=resp.avatar_intensity,
                        reply_pcm=reply_pcm, reply_sr=reply_sr,
                    ))

                # Deterministic bio verdict first; the LLM only overrides within
                # the tentative band (by confirming a name).
                person_id, conf = self._resolve_identity(
                    resp, recog, voice_recog, cand_labels, interlocutor_id)
                if resp.active_speaker_track is not None:
                    speaker_track = resp.active_speaker_track
                # A confident voiceprint confirms who spoke regardless of the
                # (possibly wrong) framed face.
                voice_confirmed = bool(voice_pid and voice_pid == person_id)

                # Enroll an unknown (saves photo + embedding) and run DB actions,
                # returning the id so this turn's name/memory/photo writes land on a
                # real record. Enrollment is matcher-gated, so a returning face is
                # matched rather than re-minted. Offloaded to a thread: each internal
                # _save() rewrites the gallery to SQLite, which would otherwise block
                # the event loop (and the avatar) mid-turn.
                person_id, just_enrolled = await loop.run_in_executor(
                    None, lambda: self._apply_identity_actions(
                        resp, person_id, conf, speaker_crop, speaker_emb, scene, interlocutor_id,
                        trust_face=trust_face, voice_emb=voice_emb, voice_confirmed=voice_confirmed,
                        voice_contradicts=voice_contradicts, speaker_live=speaker_live))
                # Enrollment may have minted a new id; re-confirm the voice match.
                voice_confirmed = bool(voice_pid and voice_pid == person_id)

                # Voice contradiction: the DB was already protected above; here we
                # also stop the avatar behaving as the face-person by dropping the
                # binding, so this utterance isn't attributed to them.
                if demote:
                    logger.info("Voice contradiction → demoting identity for this turn "
                                "(speaker treated as unverified, not attributed to %s).",
                                person_id)
                    person_id, conf = None, 0.0
                    self.session_mgr.clear_interlocutor()
                    await self._clear_active_speaker()

                # A just-enrolled person is, by construction, the current speaker,
                # so their low recognition confidence must not block the binding
                # (otherwise the next turn re-enrolls them as a duplicate). In an
                # unconfirmed multi-person frame, don't switch to a face-derived new
                # person or bind the guessed track; only continue a standing one.
                effective_conf = max(conf, self._hi) if (just_enrolled or voice_confirmed) else conf
                # A confident voiceprint is sufficient attribution on its own: bind
                # even when the face is unconfirmed in a crowd (trust_face False).
                if (person_id and effective_conf >= self._med
                        and (trust_face or person_id == interlocutor_id or voice_confirmed)):
                    self.session_mgr.set_interlocutor(person_id, effective_conf, force=voice_confirmed)
                    if trust_face and speaker_track is not None:
                        self.vision.bind_track(speaker_track, person_id)
                        self._focus.track_id = speaker_track
                    self._focus.person_id = person_id
                    self._focus.last_active = time.time()
                
                    self.identity.touch_seen(person_id)
                    # Mark attendance (fire-and-forget; a no-op for non-defined tiers).
                    try:
                        self.identity.mark_attendance(person_id, source="avatar")
                    except Exception:
                        pass
                    # Tell the proactive loop we're engaged so it skips a duplicate greeting.
                    self.recognition.note_interaction(person_id)
                    await self._announce_active_speaker(person_id, speaker_track)

                if resp.photo_intent.get("take_photo"):
                    await self._handle_photo(resp, person_id, conf,
                                             speaker_track=speaker_track, trust_face=trust_face)

                # Apply the machine-trigger side-effects parsed above (lead-capture
                # popup / service request / bind a pre-registered target). The JSON
                # was already stripped from response_text before speaking began.
                person_id = await self._apply_triggers(
                    pending_triggers, person_id, speaker_crop, speaker_emb, trust_face=trust_face)

                if self._is_new_conversation(resp, user_text, person_id):
                    self.session_mgr.reset_session()
                    if person_id and effective_conf >= self._med:
                        self.session_mgr.set_interlocutor(person_id, effective_conf)

                if user_text and user_text.strip() != "[inaudible]":
                    self.session_mgr.update_user_profile(resp.user_profile)
                    self.session_mgr.add_user_turn(user_text)
                    self.session_mgr.add_assistant_turn(resp.response_text)
                    # Persist the transcript so the dashboard's Chat Archives serve
                    # real data instead of the localStorage demo seed. Offloaded to a
                    # thread (SQLite write + commit) so it overlaps the speech.
                    rec = self.identity.get(person_id) if person_id else None
                    sid = self.session_mgr.current_session.session_id
                    pname = (rec.name if rec else "")
                    prole = (rec.role if rec else "")

                    def _persist_archive():
                        try:
                            self.archive.record_turn(
                                sid, user_text=user_text,
                                assistant_text=resp.response_text,
                                person_id=person_id or "",
                                person_name=pname, person_role=prole)
                            # Sync identity onto the archive so a person named
                            # mid-conversation stops showing as "Unidentified
                            # visitor" and later name/role corrections propagate.
                            if person_id:
                                self.archive.update_identity(
                                    sid, person_id=person_id,
                                    person_name=pname, person_role=prole)
                        except Exception as e:
                            logger.debug("archive identity sync failed: %s", e)

                    await loop.run_in_executor(None, _persist_archive)

                # Block until the (concurrent) speech finishes before releasing the
                # turn lock, so persistence above has overlapped the TTS time.
                await speak_task
                logger.info("Turn done in %.0fms (LLM %.0fms) | person=%s conf=%.2f",
                            (time.perf_counter() - start) * 1000, resp.latency_ms,
                            person_id, conf)

            except Exception as e:
                logger.error("Pipeline error: %s", e, exc_info=True)
                if live_speaker is not None and live_speaker.active:
                    # A streamed Live reply already played fine — only post-reply
                    # bookkeeping failed. Let it drain; don't talk over it.
                    live_speaker.finish()
                    try:
                        await asyncio.get_event_loop().run_in_executor(None, live_speaker.wait)
                    except Exception:
                        pass
                    await self._resume_listening(beep=False)
                else:
                    # A persistence error must not leave the concurrent reply playing
                    # under an error message — let an in-flight reply finish if it has
                    # already started; otherwise cancel it before speaking the error.
                    if speak_task is not None and not speak_task.done():
                        speak_task.cancel()
                        try:
                            await speak_task
                        except (asyncio.CancelledError, Exception):
                            pass
                    await self.avatar_bridge.set_state("confused", 0.7)
                    try:
                        await self._speak_and_resume("اوه! یه لحظه مدارهام قاطی شد، دوباره بگو.",
                                                     avatar_state="confused")
                    except Exception:
                        await self._resume_listening()
            finally:
                self.filler_player.stop()
                # Backstop: unblock the streaming player's drain thread on every exit
                # path (idempotent — a normal finish already ended it).
                if live_speaker is not None:
                    live_speaker.finish()

    # local demographics (replaces the model's former image-based guess)
    _AGE_FA = {"child": "کودک", "teen": "نوجوان", "young_adult": "جوان",
               "adult": "بزرگسال", "senior": "مسن"}
    _GENDER_FA = {"male": "مرد", "female": "زن"}

    def _demographics_hint(self, face_attrs: Optional[dict]) -> str:
        """A short Persian appearance note from the local engine, so the model
        keeps the demographic context it used to infer from the uploaded frame.
        Empty when no face attributes were resolved (e.g. audio-only walk-up or a
        backend without a genderage head)."""
        if not face_attrs:
            return ""
        bits = []
        age = face_attrs.get("estimated_age_group")
        if age:
            bits.append(f"گروه سنی تقریبی: {self._AGE_FA.get(age, age)}")
        gender = face_attrs.get("estimated_gender")
        if gender:
            bits.append(f"جنسیت: {self._GENDER_FA.get(gender, gender)}")
        if not bits:
            return ""
        return ("\n[ویژگی‌های ظاهری گوینده — برآورد محلی] " + "، ".join(bits)
                + ". (تخمینی است؛ در گفتگو به آن اشاره‌ی مستقیم نکن.)")

    @staticmethod
    def _apply_local_profile(resp, face_attrs: Optional[dict]) -> None:
        """Overwrite the response's age/gender with the local vision verdict (the
        model can no longer see the face) and force mood to neutral (it was an
        image-only signal we no longer collect)."""
        prof = resp.user_profile if isinstance(resp.user_profile, dict) else {}
        if face_attrs:
            if face_attrs.get("estimated_age_group"):
                prof["estimated_age_group"] = face_attrs["estimated_age_group"]
            if face_attrs.get("estimated_gender"):
                prof["estimated_gender"] = face_attrs["estimated_gender"]
        prof["detected_mood"] = "neutral"
        resp.user_profile = prof

    # identity helpers
    def _recognition_hint(self, recog, has_face: bool, interlocutor_id,
                          resolved_pid=None, resolved_confident: bool = False) -> str:
        """Persian note for the scene text telling the LLM which identity was
        resolved this turn. The model arbitrates only when we mark it tentative."""
        if not has_face:
            return ("[سامانه‌ی تشخیص چهره] هیچ چهره‌ای برای تطبیق ثبت نشد "
                    "(گوینده در دوربین نیست). هویت را بر اساس صدا/مکالمه تعیین نکن مگر آنکه خودش بگوید.")

        # Confident → authoritative (biometric match or a re-bound speaker).
        confident_pid = recog.person_id if (recog.confident and recog.person_id) else (
            resolved_pid if resolved_confident else None)
        if confident_pid and self.identity.get(confident_pid):
            rec = self.identity.get(confident_pid)
            name = (rec.name if rec and rec.name else "").strip()
            who = f"«{name}»" if name else "یک فرد ثبت‌شده"
            return (f"[سامانه‌ی تشخیص چهره] این چهره با اطمینان متعلق به {who} است "
                    f"(شناسه‌ی داخلی={confident_pid}). این تشخیص معتبر است؛ همین فرد را مخاطب بگیر و "
                    "از همان ابتدا با نام خطابش کن. نیازی به enroll_provisional نیست.")

        # Uncertain but a candidate is on file → give the name, confirm gently,
        # don't mint a new person.
        cand_pid = recog.person_id or resolved_pid
        if cand_pid and self.identity.get(cand_pid):
            rec = self.identity.get(cand_pid)
            name = (rec.name if rec and rec.name else "").strip()
            hint = f" (نزدیک‌ترین تطبیق: «{name}»)" if name else ""
            return ("[سامانه‌ی تشخیص چهره] یک تطبیق محتمل ولی نامطمئن پیدا شد"
                    f"{hint}. این فرد احتمالاً قبلاً ثبت شده؛ یک فرد جدید نساز. "
                    "اگر مطمئن شدی با برچسب نامزد تأیید کن، وگرنه محترمانه نامش را تأیید کن.")

        return ("[سامانه‌ی تشخیص چهره] این چهره با هیچ فرد ثبت‌شده‌ای تطبیق نداشت "
                "(فرد جدید). اگر گفتگوی واقعی شکل گرفت، سامانه به‌صورت خودکار او را ثبت می‌کند؛ "
                "تو enroll_provisional نفرست.")

    def _voice_recognition_hint(self, voice, recog=None) -> str:
        """Persian note telling the LLM what the voice matcher concluded. Voice is
        camera-independent, so a confident match wins on who is talking even when it
        disagrees with the face."""
        if voice is None:
            return ""
        if voice.confident and voice.person_id:
            rec = self.identity.get(voice.person_id)
            if not rec:
                return ""
            name = (rec.name or "").strip()
            who = f"«{name}»" if name else "یک فرد ثبت‌شده"
            base = (f"[سامانه‌ی تشخیص صدا] صدای این گفته با اطمینان متعلق به {who} است "
                    f"(شناسه‌ی داخلی={voice.person_id}). صدا مستقل از دوربین است؛ همین فرد را "
                    "گوینده بگیر و اطلاعاتش را به او نسبت بده.")
            if (recog is not None and recog.confident and recog.person_id
                    and recog.person_id != voice.person_id):
                base += (" توجه: چهره‌ی قفل‌شده‌ی دوربین فرد دیگری را نشان می‌دهد؛ "
                         "به تشخیص صدا اعتماد کن، نه به چهره.")
            return base
        if voice.tentative and voice.person_id and self.identity.get(voice.person_id):
            rec = self.identity.get(voice.person_id)
            name = (rec.name or "").strip()
            hint = f" (نزدیک‌ترین تطبیق صدا: «{name}»)" if name else ""
            return ("[سامانه‌ی تشخیص صدا] صدا احتمالاً متعلق به یک فرد ثبت‌شده است ولی نامطمئن"
                    f"{hint}. اگر با چهره یا گفته‌اش هم‌خوان بود تأیید کن.")
        return ""

    @staticmethod
    def _harvest_dossier(resp) -> dict:
        """Gather newly-learned dossier fields from the LLM response and map them
        onto the store's whitelisted field names. Aliases (title→role,
        interests→topics_of_interest, …) are normalised; topics are coerced to a
        list. Empty values are dropped. First non-empty source wins; an explicit
        update_dossier action in resp.db_actions still overrides afterwards."""
        ALLOWED = {"name", "role", "department", "pronouns", "language_pref",
                   "relationship", "greeting", "dos_donts", "topics_of_interest"}
        ALIASES = {
            "title": "role", "job": "role", "job_title": "role", "position": "role",
            "team": "department", "dept": "department",
            "interests": "topics_of_interest", "topics": "topics_of_interest",
            "language": "language_pref", "lang": "language_pref",
            "full_name": "name", "display_name": "name",
        }
        out: dict = {}
        for attr in ("dossier_update", "identity", "user_profile"):
            src = getattr(resp, attr, None)
            if not isinstance(src, dict):
                continue
            for raw_k, v in src.items():
                key = ALIASES.get(raw_k, raw_k)
                if key not in ALLOWED or v in (None, "", [], {}):
                    continue
                if key == "topics_of_interest" and not isinstance(v, list):
                    if isinstance(v, str):
                        parts = [p.strip() for p in re.split(r"[,،;]", v) if p.strip()]
                        if not parts:
                            continue
                        v = parts
                    else:
                        continue
                out.setdefault(key, v)
        return out

    def _past_memory_recap(self, person_id: str, max_msgs: int = 16,
                           max_chars: int = 1500) -> str:
        """Compact Persian recap of this person's earlier sessions from the
        archive, for the brief. Returns '' when there's nothing prior."""
        try:
            cv = self.archive.get_conversation(person_id)
        except Exception:
            cv = None
        if not cv or not cv.get("messages"):
            return ""
        cutoff = self.session_mgr.current_session.created_at
        past = [m for m in cv["messages"] if m.get("ts", 0) < cutoff]
        if not past:
            return ""
        lines = []
        for m in past[-max_msgs:]:
            who = "بازدیدکننده" if m.get("role") == "user" else "رسا"
            txt = (m.get("text") or "").strip().replace("\n", " ")
            if not txt:
                continue
            if len(txt) > 120:
                txt = txt[:117] + "..."
            lines.append(f"- {who}: {txt}")
        if not lines:
            return ""
        body = "\n".join(lines)
        if len(body) > max_chars:
            body = body[-max_chars:]
        return ("[حافظه‌ی بلندمدت — خلاصه‌ی گفتگوهای پیشین با همین فرد؛ "
                "از آن برای تداوم استفاده کن ولی همه را بازگو نکن]\n" + body)

    def _resolve_identity(self, resp, recog, voice, cand_labels, interlocutor_id):
        """Bind an identity to this turn. Order of authority:
          0. Confident voice match wins outright (the voiceprint is the real
             speaker, and overrides a conflicting face match).
          1. Confident face match.
          2. Tentative face match, optionally confirmed by the LLM naming a
             gallery candidate; otherwise a soft bind to the best face.
          3. No biometric signal: the LLM's SELF/known claim, then sticky
             continuation (audio-only walk-ups).
        """
        ident = resp.identity or {}

        decision = ident.get("decision", "unsure")
        label = (ident.get("candidate_label") or "").upper()
        llm_conf = float(ident.get("confidence", 0.0))

        # 0) Confident voice match.
        if (voice is not None and voice.confident and voice.person_id
                and self.identity.get(voice.person_id)
                and getattr(self.config.voice, "voice_overrides_face", True)):
            if recog.confident and recog.person_id and recog.person_id != voice.person_id:
                logger.info("Resolve: face=%s vs voice=%s conflict — voice wins.",
                            recog.person_id, voice.person_id)
            return voice.person_id, max(self._hi, 0.9)

        # 1) Confident face match.
        if recog.confident and recog.person_id and self.identity.get(recog.person_id):
            return recog.person_id, max(self._hi, 0.9)

        # 2) Tentative face match — let the LLM confirm by name if it can.
        if recog.tentative and recog.person_id:
            if decision == "known" and label in cand_labels:
                return cand_labels[label], max(self._med, llm_conf)
            # Soft-bind: enough to accrue memory next turn, not enough to write
            # durable history this turn.
            return recog.person_id, max(self._med, min(llm_conf, self._hi - 0.01))

        # 3) No biometric signal → honor the LLM, then sticky continuation.
        if decision == "known":
            if label == "SELF" and interlocutor_id:
                return interlocutor_id, max(llm_conf, self._med)
            if label in cand_labels:
                return cand_labels[label], llm_conf
        # Hold the standing interlocutor unless the model makes an explicit,
        # high-confidence claim that this is a new person.
        if (interlocutor_id and self.identity.get(interlocutor_id)
                and not (ident.get("is_new_person") and llm_conf >= self._hi)):
            return interlocutor_id, max(llm_conf, self._med)
        # 4) Last resort: a tentative voiceprint match.
        if voice is not None and voice.tentative and voice.person_id and self.identity.get(voice.person_id):
            return voice.person_id, max(self._med, min(llm_conf, self._hi - 0.01))
        return None, llm_conf

    def _trust_speaker_face(self, visible_speaker: bool, scene, ranked=None) -> bool:
        """Whether the speaker crop/embedding can be trusted to belong to whoever
        actually spoke — the precondition for any face-derived write.

        With 0–1 people in frame there's no one to confuse. In a multi-person
        frame we require visual confirmation (a frontally lip-active speaker); a
        confident biometric match alone isn't enough, since it tells us whose face
        the crop is, not that they spoke.

        When lip sensing is unavailable, fall back to trusting the crop only if one
        eligible (near + centered) candidate clearly dominates the frame. When lip
        sensing is available but produced nothing, stay strict. Disable via
        identity.strict_multispeaker_attribution = False."""
        if not getattr(self.config.identity, "strict_multispeaker_attribution", True):
            return True
        if scene.count <= 1 or bool(visible_speaker):
            return True
        if getattr(self.vision, "lip_sensing_available", False):
            return False                      # lips could have confirmed → stay strict
        # Geometry-only mode: dominance check over eligible faces.
        elig = sorted((r for r in (ranked or []) if r.get("eligible")),
                      key=lambda r: (r.get("size_norm") or 0.0), reverse=True)
        if not elig:
            return False
        if len(elig) == 1:
            return True
        ratio = float(getattr(self.config.vision, "speaker_dominance_ratio", 1.6))
        return (elig[0].get("size_norm") or 0.0) >= ratio * (elig[1].get("size_norm") or 0.0)

    def _apply_identity_actions(self, resp, person_id, conf, crop_b64, embedding,
                                scene, interlocutor_id=None, trust_face=True,
                                voice_emb=None, voice_confirmed=False,
                                voice_contradicts=False, speaker_live=True):
        ident = resp.identity or {}
        has_face = bool(crop_b64) or scene.count > 0
        logger.info("DOSSIER turn: dossier_update=%s db_actions=%s bound_person=%s conf=%.2f "
                    "trust_face=%s voice_confirmed=%s voice_contradicts=%s speaker_live=%s",
                    getattr(resp, "dossier_update", {}), getattr(resp, "db_actions", []),
                    person_id, conf, trust_face, voice_confirmed, voice_contradicts, speaker_live)

        # Liveness gate: if lip sensing is up but no one in frame was lip-active
        # during the utterance, the audio isn't confirmed to come from the person
        # on camera, so write nothing durable. A played clip can't fabricate or
        # mutate a profile while the on-camera person stays silent.
        if (not speaker_live
                and getattr(self.config.identity, "require_lip_liveness_for_writes", True)):
            logger.info("Liveness gate: no lip-active speaker during the utterance — "
                        "withholding all identity writes.")
            return person_id, False

        # Voice contradicts this person's voiceprint → we can't trust they're
        # speaking. Make the turn write-neutral: no name/dossier overwrite, no
        # durable memory, no voiceprint pollution with the other voice.
        if voice_contradicts and person_id:
            logger.info("Voice-mismatch guard: withholding all identity writes to %s "
                        "(spoken voice ≠ stored voiceprint).", person_id)
            return person_id, False

        # In an unconfirmed multi-person frame the crop may be a bystander, so
        # withhold face-derived material from the write paths below. Audio-side
        # dossier text still applies.
        face_crop = crop_b64 if trust_face else None
        face_emb = embedding if trust_face else None

        # Enrollment, gated by the matcher. Mint a new provisional only when we
        # couldn't resolve this turn to an existing person, we have a face
        # embedding, the matcher finds no plausible match, and the face is trusted.
        # The gate is what prevents duplicate-on-restart and duplicate-per-turn.
        just_enrolled = False
        if person_id is None and face_emb and has_face:
            should_enroll, gres = self.identity.gate_enrollment(face_emb)
            if should_enroll:
                new_id = self.identity.enroll_provisional(
                    crop_b64=face_crop,
                    signature=resp.appearance_signature,
                    attributes=resp.user_profile,
                    embedding=face_emb,
                    voice_embedding=voice_emb,
                )
                if new_id:
                    person_id, just_enrolled = new_id, True
            elif gres.person_id:
                # Matcher found someone after all — bind to them instead of
                # creating a duplicate.
                person_id = gres.person_id
        elif person_id is None and embedding and has_face and not trust_face:
            logger.info("Attribution guard: withholding enrollment of an "
                        "unconfirmed speaker among %d people.", scene.count)

        # For a confidently-recognised person, attach the fresh vector so the
        # gallery improves across lighting/pose, and refresh their stored photo if
        # it's stale. Both require a confident match and a trusted crop, so a photo
        # can never be pinned to the wrong person.
        if (not just_enrolled and person_id and face_emb
                and conf >= self._hi
                and getattr(self.config.identity, "enrich_on_confident_match", True)):
            refresh_h = float(getattr(self.config.identity, "auto_photo_refresh_hours", 24.0))
            age = self.identity.newest_image_age(person_id) if refresh_h > 0 else 0.0
            photo_due = (refresh_h > 0 and face_crop is not None
                         and (age is None or age >= refresh_h * 3600.0))
            if photo_due:
                # Quality below an explicit user update (0.97) or curated headshot
                # (0.9), so it freshens camera photos without clobbering set ones.
                self.identity.add_embedding(person_id, face_emb, crop_b64=face_crop, quality=0.7)
                logger.info("Auto-refreshed photo for %s (prev age=%s)",
                            person_id, "none" if age is None else f"{age/3600:.1f}h")
            else:
                self.identity.add_embedding(person_id, face_emb, crop_b64=None, quality=0.55)

        # Grow a person's voice gallery only when we're sure the voice is theirs:
        # either it confidently matched this turn, or they have no voiceprint yet
        # and the face trustedly identifies them. Once a person has a voiceprint we
        # never enrich on face confidence alone, which would let a soundalike
        # pollute their gallery.
        rec_for_voice = self.identity.get(person_id) if person_id else None
        has_voiceprint = bool(rec_for_voice and rec_for_voice.has_voice())
        if (not just_enrolled and person_id and voice_emb
                and getattr(self.config.voice, "enrich_on_confident", True)
                and (voice_confirmed
                     or (not has_voiceprint and conf >= self._hi
                         and (trust_face or person_id == interlocutor_id)))):
            try:
                self.identity.add_voice_embedding(person_id, voice_emb, quality=0.6)
                logger.info("Enriched voiceprint for %s (voice_confirmed=%s bootstrap=%s)",
                            person_id, voice_confirmed, not has_voiceprint)
            except Exception as e:
                logger.debug("voice enrichment failed: %s", e)

        # Whitelisted actions (enroll handled above).
        actions = [a for a in (resp.db_actions or [])
                   if isinstance(a, dict) and a.get("action") != "enroll_provisional"]

        # Fold every dossier field the model surfaced into one update_dossier
        # action. Harvest from three channels (dossier_update, identity,
        # user_profile) since the model is inconsistent about where it puts a new
        # detail; the store whitelists keys and drops blanks, so over-harvesting is
        # safe. Dossier writes aren't gated on recognition confidence — a name a
        # walk-up just gave must not be dropped because the face was unsure.
        dossier = self._harvest_dossier(resp)
        if dossier:
            existing = next((a for a in actions
                             if a.get("action") == "update_dossier"), None)
            if existing:
                merged = dict(dossier)
                merged.update(existing.get("fields") or {})   # explicit action wins
                existing["fields"] = merged
            else:
                actions.append({"action": "update_dossier", "fields": dossier})

        # Durable writes (append_memory) are safe only for a person we're sure of:
        # just-enrolled, the standing interlocutor, or a confident match.
        # update_dossier applies at any confidence; persist_conf only governs
        # memory/attach inside execute_actions.
        confirmed = (just_enrolled
                     or bool(person_id and person_id == interlocutor_id)
                     or conf >= self._hi)
        persist_conf = self._hi if confirmed else conf

        if actions and person_id:
            context = {
                "person_id": person_id, "crop_b64": face_crop,
                "embedding": face_emb,
                "confidence": persist_conf,
                "signature": resp.appearance_signature,
                "memory_note": resp.memory_note,
                "attributes": resp.user_profile,
            }
            self.identity.execute_actions(actions, context)
        elif actions and not person_id:
            # Audio-only stranger: can't attach these writes to a record yet. Log
            # rather than drop; they apply once a face is recognised.
            verbs = [a.get("action") for a in actions]
            logger.info("Deferred %s — no bound person (audio-only this turn).", verbs)
        return person_id, just_enrolled

    # live campaign + target watchlist injection
    def _inject_campaign_context(self, scene_text: str,
                                 person_id: Optional[str] = None) -> str:
        """Append the active campaign and expected-target watchlist to the scene
        text. Both are read fresh each turn so dashboard changes take effect on the
        next utterance. When person_id already registered for the active campaign,
        tell the avatar to stop pitching it."""
        extra = []
        if not person_id:
            person_id = self.session_mgr.get_interlocutor()

        # Expected VIP targets pre-registered without a face embedding yet.
        try:
            targets = self.identity.target_visitors()
        except Exception:
            targets = []
        if targets:
            lines = ["[EXPECTED TARGET CLIENTS ON SITE TODAY]",
                     "The following VIP clients are registered but lack biometric signatures:"]
            for t in targets[:12]:
                role = (t.get("role") or t.get("relationship") or "").strip()
                lines.append(f'- Name: "{t.get("name","")}", ID: "{t.get("person_id")}", Role: "{role}"')
            lines.append(
                'If a new visitor walks up and introduces themselves with a name matching any of '
                'these targets, you MUST confirm their name immediately in Persian, and append this '
                'action to your db_actions list: {"action":"bind_face_to_profile","person_id":"<their ID>"}')
            extra.append("\n".join(lines))

        # The single active product campaign, if any.
        try:
            active_product = self.identity.get_active_product()
        except Exception:
            active_product = None
        if active_product:
            already_registered = False
            try:
                already_registered = self.identity.person_has_lead(
                    person_id, active_product.get("id"))
            except Exception:
                already_registered = False
            if already_registered:
                # They already filled this campaign's form.
                extra.append(
                    "[CAMPAIGN ALREADY REGISTERED]\n"
                    f"This visitor has ALREADY registered for \"{active_product.get('name','')}\". "
                    "Do NOT pitch this campaign again and do NOT trigger its registration form. "
                    "If it comes up, warmly acknowledge they are already signed up and pivot to "
                    "other Rasaboom services or continue the conversation naturally."
                )
            else:
                extra.append(
                    "[ACTIVE CAMPAIGN INSTRUCTION]\n"
                    f"Introduce our offering: \"{active_product.get('name','')}\".\n"
                    f"Constraints: {active_product.get('pitch_constraints','')}.\n"
                    "If the user shows interest, append this exact JSON block to the END of your "
                    "response_text to trigger a registration form: "
                    f"{{\"trigger_popup\": true, \"product_id\": \"{active_product.get('id')}\"}}"
                )

        # Token-gated service requests, if a code is active. Read fresh each turn.
        # The flow is voice-only: the guest speaks a code, the avatar verifies it
        # (verify_access_code), then registers the request and notifies supervisors
        # by SMS (submit_service_request). No on-screen form.
        try:
            service_codes = self.identity.public_active_codes()
        except Exception:
            service_codes = []
        if service_codes:
            lines = ["[SERVICE REQUEST CAPABILITY]",
                     "This venue offers token-gated, VOICE-ONLY service requests: a guest who "
                     "SPEAKS a valid access code can have their request registered and a "
                     "notification SMS sent to the supervisors. There is no form — you handle "
                     "it entirely through conversation. This is SEPARATE from campaigns and "
                     "product registration: NEVER ask for or mention an access code on your own, "
                     "and NEVER request a code for campaign interest or sign-ups (those use the "
                     "popup). Engage this ONLY when the guest initiates a service request or "
                     "speaks a code unprompted. Currently active offerings:"]
            for c in service_codes:
                title = c.get("title") or "خدمات"
                details = c.get("details") or ""
                lines.append(f'- "{title}"' + (f' — {details}' if details else ""))
            lines.append(
                "PROCEDURE: (1) When the guest speaks an access code, emit "
                '{"action":"verify_access_code","code":"<the digits you heard, ASCII>"} and say '
                "you are checking it — do NOT yet claim it is valid. (2) Once a "
                "[SERVICE REQUEST STATUS] confirms the code is verified, ask what they need; "
                "when they state it, emit "
                '{"action":"submit_service_request","message":"<their request in Persian>"}. '
                "If the guest says the code AND the request in one breath, emit "
                '{"action":"service_request","code":"<digits>","message":"<request>"}. '
                "Never claim a request is registered until a [SERVICE REQUEST STATUS] says so.")
            extra.append("\n".join(lines))

        # One-shot outcome of the guest's last service-request action, surfaced so
        # the avatar can respond truthfully THIS turn (then it is cleared).
        status_block = self._service_status_block()
        if status_block:
            extra.append(status_block)

        if extra:
            return scene_text + "\n" + "\n".join(extra)
        return scene_text

    # voice-driven service request (token-gated)
    def _service_status_block(self) -> str:
        """Translate the one-shot outcome of the guest's last service-request
        action into a ``[SERVICE REQUEST STATUS]`` instruction for the avatar.
        Read-and-clear, so it is surfaced exactly once."""
        try:
            status = self.session_mgr.take_service_status()
        except Exception:
            status = None
        if not status:
            return ""
        head = "[SERVICE REQUEST STATUS]\n"
        if status == "invalid_code":
            return head + ("The access code the guest just spoke is NOT valid or not active. "
                           "Apologize warmly in Persian and ask them to repeat it slowly, digit by digit.")
        if status == "need_code":
            return head + ("The guest described a request but no valid access code is on record yet. "
                           "Politely ask them, in Persian, to speak their access code first.")
        if status == "locked":
            return head + ("Too many incorrect access codes were attempted in this conversation. "
                           "Politely tell the guest, in Persian, that you cannot accept further code "
                           "attempts right now and ask them to check with reception.")
        if status.startswith("verified:"):
            title = status.split(":", 1)[1].strip()
            offer = f' for "{title}"' if title else ""
            return head + (f"The access code is VERIFIED{offer}. Confirm warmly in Persian and ask the "
                           "guest what service they need; when they say it, emit submit_service_request.")
        if status == "submitted_sent":
            return head + ("The request was registered AND the supervisors were notified by SMS. "
                           "Warmly confirm to the guest, in Persian, that it is done and will be handled shortly.")
        if status == "submitted_failed":
            return head + ("The request WAS registered, but the SMS notification could not be sent. "
                           "Reassure the guest in Persian that it is logged and the staff will follow up.")
        return ""

    async def _handle_service_request(self, code_spoken, message):
        """Validate a spoken access code and, once a request is stated, register it
        and notify supervisors. The outcome is stored on the session for next-turn
        feedback (see _service_status_block)."""
        sess = self.session_mgr.current_session
        # Cap spoken-code guessing per conversation (resets svc_fail_count).
        MAX_CODE_ATTEMPTS = 5
        if code_spoken and sess and sess.svc_fail_count >= MAX_CODE_ATTEMPTS:
            self.session_mgr.set_service_status("locked")
            return

        # Resolve / refresh the verified code held for this conversation.
        if code_spoken:
            code = self.identity._resolve_code(code_spoken)   # active full record or None
            if not code:
                if sess:
                    sess.svc_fail_count += 1
                self.session_mgr.set_service_verified_code(None)
                self.session_mgr.set_service_status("invalid_code")
                return
            if sess:
                sess.svc_fail_count = 0          # a good code clears the counter
            self.session_mgr.set_service_verified_code(code)
        else:
            code = self.session_mgr.get_service_verified_code()

        if not message:
            # Code verified but no request yet — acknowledge and wait for it.
            self.session_mgr.set_service_status(
                "verified:" + (code.get("title") or "") if code else "need_code")
            return

        if not code:
            # A request with no verified code on record — ask for the code first.
            self.session_mgr.set_service_status("need_code")
            return

        await self._submit_service_request(code, message)

    async def _submit_service_request(self, code, message):
        """Register the request and fire the supervisor SMS; mirrors the web submit
        path in dashboard_api._request_submit. The verified code is consumed once
        the request is logged."""
        token = code.get("token", "")
        title = code.get("title") or token
        message = (message or "").strip()[:400]
        default_notify = getattr(self.config.sms, "default_notify_number", "") or ""
        dest = (code.get("notify_number") or "").strip() or default_notify
        text = f"درخواست جدید | {title}: {message}"

        if dest:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(
                None, lambda: self.sms_client.send_sms([dest], text))
        else:
            result = {"ok": False, "message_ids": [], "error": "no_destination"}

        status = "sent" if result.get("ok") else "failed"
        try:
            self.identity.record_sms_request(
                token=token, code_id=code.get("code_id", ""), message=message,
                guest_mobile="", status=status, provider_result=result)
        except Exception as e:
            logger.warning("record_sms_request failed: %s", e)
        self.session_mgr.set_service_verified_code(None)
        self.session_mgr.set_service_status(
            "submitted_sent" if result.get("ok") else "submitted_failed")
        logger.info("Voice service request registered (code=%s, sms=%s)",
                    code.get("code_id"), status)

    def _extract_triggers(self, resp) -> dict:
        """Parse the machine-trigger blocks the LLM may emit and STRIP their JSON
        from response_text so TTS never reads it. Cheap + synchronous, so it runs
        BEFORE we start speaking. The side-effects are applied later, concurrently
        with the speech, by ``_apply_triggers``.

        Returns a dict: ``product_id`` (trigger_popup), ``svc_code`` / ``svc_message``
        (voice service request), and ``bind_pid`` (bind_face_to_profile).
        """
        text = resp.response_text or ""

        # trigger_popup. Legacy (text/offline) paths embed it as JSON in the reply;
        # Live mode can't (the reply is spoken), so there it arrives as a db_action
        # {"action":"trigger_popup","product_id":"…"}. Honour both.
        product_id = None
        for a in (resp.db_actions or []):
            if isinstance(a, dict) and a.get("action") == "trigger_popup" and a.get("product_id"):
                product_id = a.get("product_id")
                break
        for m in re.finditer(r'\{[^{}]*"trigger_popup"[^{}]*\}', text):
            try:
                obj = json.loads(m.group(0))
            except Exception:
                continue
            if obj.get("trigger_popup"):
                product_id = obj.get("product_id") or product_id
        if product_id is not None:
            text = re.sub(r'\s*\{[^{}]*"trigger_popup"[^{}]*\}\s*', " ", text).strip()

        # Voice-driven service request (validated + dispatched later).
        svc_code = svc_message = None
        for a in (resp.db_actions or []):
            if not isinstance(a, dict):
                continue
            act = a.get("action")
            if act in ("verify_access_code", "service_request") and a.get("code"):
                svc_code = str(a.get("code"))
            if act in ("submit_service_request", "service_request") and a.get("message"):
                svc_message = str(a.get("message"))

        # bind_face_to_profile (db_actions and/or embedded JSON)
        bind_pid = None
        for a in (resp.db_actions or []):
            if isinstance(a, dict) and a.get("action") == "bind_face_to_profile" and a.get("person_id"):
                bind_pid = a.get("person_id")
                break
        if bind_pid is None:
            for m in re.finditer(r'\{[^{}]*"bind_face_to_profile"[^{}]*\}', text):
                try:
                    obj = json.loads(m.group(0))
                except Exception:
                    continue
                if obj.get("person_id"):
                    bind_pid = obj["person_id"]
                    break
        if bind_pid:
            text = re.sub(r'\s*\{[^{}]*"bind_face_to_profile"[^{}]*\}\s*', " ", text).strip()

        resp.response_text = text
        return {"product_id": product_id, "svc_code": svc_code,
                "svc_message": svc_message, "bind_pid": bind_pid}

    async def _apply_triggers(self, pending, person_id, speaker_crop, speaker_emb,
                              trust_face=True):
        """Apply the machine-trigger side-effects parsed by ``_extract_triggers``:
        the voice service request, bind_face_to_profile, and the lead-capture
        popup. Runs concurrently with the speech. Returns the (possibly updated)
        person_id."""
        svc_code = pending.get("svc_code")
        svc_message = pending.get("svc_message")
        if svc_code or svc_message:
            try:
                await self._handle_service_request(svc_code, svc_message)
            except Exception as e:
                logger.warning("service-request handling failed: %s", e)

        bind_pid = pending.get("bind_pid")
        if bind_pid:
            # Binding a face to a VIP profile is a durable write, so never do it
            # with an unconfirmed crop in a multi-person frame. The name can still
            # be confirmed verbally; the face binds next turn.
            if speaker_crop and speaker_emb and trust_face:
                try:
                    if self.identity.bind_face_to_existing_profile(bind_pid, speaker_crop, speaker_emb):
                        person_id = bind_pid
                        self.session_mgr.set_interlocutor(bind_pid, self._hi)
                        self.identity.touch_seen(bind_pid)
                        self.recognition.note_interaction(bind_pid)
                        logger.info("Bound walk-up face to pre-registered target %s", bind_pid)
                except Exception as e:
                    logger.warning("bind_face_to_profile failed: %s", e)
            elif not trust_face:
                logger.info("bind_face_to_profile for %s deferred — speaker unconfirmed "
                            "among multiple people (no misattribution).", bind_pid)
            else:
                logger.info("bind_face_to_profile requested for %s but no face embedding "
                            "this turn — deferred.", bind_pid)

        # Dispatch the popup. Only open a form for the currently active campaign —
        # the model sometimes emits a stale or hallucinated product_id, which must
        # never pop a form.
        product_id = pending.get("product_id")
        if product_id is not None:
            try:
                active = self.identity.get_active_product()
            except Exception:
                active = None
            active_id = (active or {}).get("id")
            if not active_id or str(product_id) != str(active_id):
                logger.info("Suppressed popup for product %s — not the active campaign "
                            "(active=%s)", product_id, active_id)
                product_id = None
        # Safety net #2: never re-open the registration form for someone who already
        # registered for this campaign, even if the model emitted the trigger.
        if product_id is not None and person_id:
            try:
                if self.identity.person_has_lead(person_id, product_id):
                    logger.info("Suppressed popup for product %s — person %s already registered",
                                product_id, person_id)
                    product_id = None
            except Exception:
                pass
        if product_id is not None:
            try:
                await self.avatar_bridge.broadcast({
                    "type": "trigger_lead_pitch_popup",
                    "product_id": product_id,
                    "person_id": person_id or "",
                })
                logger.info("Dispatched lead-pitch popup for product %s (person=%s)",
                            product_id, person_id)
            except Exception as e:
                logger.warning("popup broadcast failed: %s", e)

        return person_id

    # proactive recognition → greeting
    def _on_known_appeared(self, person_id: str, track_id: int):
        """Called from the recognition thread when a known face first appears. Hops
        onto the asyncio loop to greet (TTS/avatar are async)."""
        # Log attendance before any greeting gating that may return early; it's a
        # no-op for non-defined tiers.
        try:
            self.identity.mark_attendance(person_id, source="camera")
        except Exception:
            pass
        if not getattr(self.config.identity, "proactive_greeting_enabled", False):
            return
        loop = self._main_loop
        if loop is None or not loop.is_running():
            return
        try:
            asyncio.run_coroutine_threadsafe(
                self._proactive_greet(person_id, track_id), loop)
        except Exception as e:
            logger.debug("Could not schedule proactive greet: %s", e)

    async def _proactive_greet(self, person_id: str, track_id: int):
        """Greet a recognised, named person without waiting for them to speak.
        Skips silently if we're mid-turn, mid-roast, or the person is unnamed."""
        if self._lock.locked() or self._roast_active or self._translator_mode():
            return
        rec = self.identity.get(person_id)
        if not rec or not rec.name:
            return
        async with self._lock:
            # Re-check under the lock: a turn may have started while we waited.
            if self._roast_active:
                return
            try:
                self.audio_capture.mute()
                self.recognition.note_interaction(person_id)
                self.session_mgr.set_interlocutor(person_id, self._hi)
                if track_id is not None:
                    self.vision.bind_track(track_id, person_id)
                self.identity.touch_seen(person_id)
                focus = getattr(self, "_focus", None)
                if focus is not None:
                    focus.track_id = track_id if track_id is not None else focus.track_id
                    focus.person_id = person_id
                    focus.last_active = time.time()
                await self._announce_active_speaker(person_id, track_id)

                greeting = (rec.greeting or "").strip() or (
                    f"سلام {rec.name} عزیز، خوش آمدید! چطور می‌تونم کمکتون کنم؟")
                self.session_mgr.reset_session()
                self.session_mgr.set_interlocutor(person_id, self._hi)
                self.session_mgr.add_assistant_turn(greeting)
                try:
                    self.archive.record_turn(
                        self.session_mgr.current_session.session_id,
                        user_text="", assistant_text=greeting,
                        person_id=person_id or "",
                        person_name=(rec.name if rec else ""),
                        person_role=(rec.role if rec else ""),
                    )
                except Exception:
                    pass

                await self._speak_and_resume(
                    greeting, avatar_state="happy", avatar_intensity=0.85)
                logger.info("Proactive greeting → %s (%s)", rec.name, person_id)
            except Exception as e:
                logger.error("Proactive greet failed: %s", e, exc_info=True)
                await self._resume_listening()

    # proactive presence → welcome a walk-up before they speak
    # Warm, low-pressure openers for an unknown visitor who steps up. A small set
    # so the host doesn't sound scripted; one is picked at random per welcome.
    _WELCOME_LINES = [
        "سلام! خوش اومدید. من رابو هستم، میزبان رَسابوم. اگه سؤالی داشتید یا کنجکاو بودید، همین‌جام در خدمتتون.",
        "به‌به، خوش اومدید! من رابوام، میزبان هوشمند رَسابوم. دوست دارید یه گپی بزنیم؟",
        "سلام و درود! من رابو هستم. اگه دوست داشتید درباره‌ی رَسابوم بیشتر بدونید، در خدمتم.",
        "سلام! بفرمایید، خوش اومدید. هر سؤالی درباره‌ی رَسابوم داشتید، من اینجام.",
        "خوش اومدید! من رابوام؛ اگه کمکی از دستم برمیاد، فقط کافیه بگید.",
    ]

    def _pick_welcome_line(self) -> str:
        """A warm opener for an unknown walk-up, avoiding an immediate repeat of
        the previous one so it doesn't sound like a recording."""
        import random
        choices = [ln for ln in self._WELCOME_LINES if ln != self._last_welcome_line] \
            or list(self._WELCOME_LINES)
        line = random.choice(choices)
        self._last_welcome_line = line
        return line

    def _select_welcome_track(self, scene, now: float):
        """Pure decision: which track (if any) to proactively welcome this tick.

        Returns ``(track_id, welcome_key)`` or ``None``. ``welcome_key`` is the
        person_id when known, else ``"track:<id>"``, and is what the caller records
        in ``_welcomed`` to avoid re-greeting. Mutates ``_welcome_seen`` to track
        per-track dwell, mirroring how ``_focus_gate`` maintains its lock state.

        A track qualifies when it has approached (near + roughly centred), lingered
        for ``dwell_seconds``, is not a known *named* person (those are greeted by
        name by the recognition path), and is off its revisit cooldown — and only
        when the host is otherwise free and a global ``min_interval_s`` has passed.
        """
        pc = getattr(self.config, "proactive", None)
        if pc is None or not getattr(pc, "enabled", True):
            return None
        # Only welcome when no one is engaged; otherwise the turn/focus logic owns
        # the floor. Reset dwell so a fresh approach is timed from scratch after.
        if self.session_mgr.get_interlocutor():
            self._welcome_seen.clear()
            return None

        size_min = float(getattr(pc, "approach_size_min", 0.14))
        center_max = float(getattr(pc, "approach_center_max", 0.40))
        dwell = float(getattr(pc, "dwell_seconds", 1.2))
        revisit = float(getattr(pc, "revisit_cooldown_s", 90.0))
        min_interval = float(getattr(pc, "min_interval_s", 6.0))

        present: set[int] = set()
        best = None                       # (track_id, size_norm, welcome_key)
        for p in scene.people:
            if p.size_norm < size_min or p.center_offset > center_max:
                continue                  # not stepped up to the kiosk
            present.add(p.track_id)
            first_seen = self._welcome_seen.setdefault(p.track_id, now)

            pid = p.bound_person_id or self.vision.track_person(p.track_id)
            if pid:
                rec = self.identity.get(pid)
                if rec and rec.name:
                    continue              # named → the on-sight greeting path owns it
                key = pid
            else:
                key = f"track:{p.track_id}"

            if (now - self._welcomed.get(key, 0.0)) < revisit:
                continue                  # already welcomed recently
            if (now - first_seen) < dwell:
                continue                  # hasn't lingered long enough yet
            if best is None or p.size_norm > best[1]:
                best = (p.track_id, p.size_norm, key)   # prefer the nearest

        # Forget tracks that left the engageable zone so a returning visitor must
        # dwell again rather than being greeted the instant they reappear.
        for tid in [t for t in self._welcome_seen if t not in present]:
            self._welcome_seen.pop(tid, None)

        if best is None or (now - self._last_welcome_ts) < min_interval:
            return None
        return best[0], best[2]

    async def _proactive_welcome(self, track_id: int, welcome_key: str):
        """Warmly greet an unknown walk-up without waiting for them to speak.
        Skips silently if we're mid-turn, mid-roast, already engaged, or the track
        turned out to be a known named person (handled by the greeting path)."""
        if self._lock.locked() or self._roast_active or self._translator_mode():
            return
        pid = self.vision.track_person(track_id)
        rec = self.identity.get(pid) if pid else None
        if rec and rec.name:
            return                        # named visitor → on-sight greeting path
        async with self._lock:
            # Re-check under the lock: a turn or greet may have started since the
            # selection tick decided to welcome.
            if self._roast_active or self.session_mgr.get_interlocutor():
                return
            now = time.time()
            self._welcomed[welcome_key] = now
            self._last_welcome_ts = now
            try:
                self.audio_capture.mute()
                # No gaze lock here: there's no conversation to hold, and the gaze
                # rig already tracks the nearest face — which is this approacher.
                greeting = self._pick_welcome_line()
                # Seed the session so a reply continues the conversation rather than
                # making the LLM greet again from scratch.
                self.session_mgr.reset_session()
                self.session_mgr.add_assistant_turn(greeting)
                await self._speak_and_resume(
                    greeting, avatar_state="happy", avatar_intensity=0.85)
                logger.info("Proactive welcome → unknown walk-up (track=%s)", track_id)
            except Exception as e:
                logger.error("Proactive welcome failed: %s", e, exc_info=True)
                await self._resume_listening(beep=False)

    def _is_new_conversation(self, resp, user_text, person_id) -> bool:
        if resp.is_new_conversation:
            return True
        if _is_greeting(user_text):
            return True
        prev = self.session_mgr.get_interlocutor()
        # A confidently different known person => fresh conversation.
        return bool(person_id and prev and person_id != prev
                    and resp.identity.get("confidence", 0) >= self._hi)

    async def _handle_photo(self, resp, person_id, conf, speaker_track=None, trust_face=True):
        loop = asyncio.get_event_loop()
        # Crop the still to the speaker's track (who asked for the photo), not the
        # largest face in frame, so we don't save a bystander in a group.
        still = await loop.run_in_executor(
            None, lambda: self.vision.capture_best_still_b64(True, track_id=speaker_track))
        if not still:
            return
        await self.avatar_bridge.start_camera_pip(still)
        save_to = resp.photo_intent.get("save_to", "ephemeral")
        # Save to the interlocutor's record only when the crop is confirmed to be
        # the speaker; in an unconfirmed multi-person frame the shot is shown but
        # not saved to anyone.
        if save_to == "person" and person_id and trust_face:
            # The visitor asked to update their photo, so make this the primary
            # reference (high quality wins in image_path) rather than one more
            # thumbnail an older photo outranks.
            self.identity.execute_actions(
                [{"action": "attach_reference_image"}],
                {"person_id": person_id, "crop_b64": still, "confidence": self._hi,
                 "ref_quality": 0.97})
            logger.info("Saved updated profile photo for %s (user-requested)", person_id)
        elif save_to == "person" and person_id and not trust_face:
            logger.info("Photo shown but not saved to %s — speaker unconfirmed.", person_id)
        await asyncio.sleep(3.0)
        await self.avatar_bridge.stop_camera_pip()

    # speech / state
    def _offline_mode(self) -> bool:
        """True when running on the local/offline backend: replies are shown
        on-screen as text and TTS is skipped."""
        return str(getattr(self.config.llm, "backend", "api")).lower() == "local"

    def _live_mode(self) -> bool:
        """True when the Gemini Live (audio-to-audio) backend owns the turn: the
        captured utterance is streamed to the Live model, which transcribes it,
        replies in speech, and returns the structured metadata in one call —
        replacing the local STT + remote LLM + remote TTS. Requires use_live, a
        non-offline backend, and a Live client that built successfully."""
        return (self.live_client is not None
                and bool(getattr(self.config.llm, "use_live", False))
                and not self._offline_mode())

    def _translator_mode(self) -> bool:
        """True when the smart-translator is active: the host stops conversing and
        instead translates each utterance via the live-translate model. Toggled
        live from the avatar page; needs the Gemini Live client (a Google key)."""
        return (self.live_client is not None
                and bool(getattr(getattr(self.config, "translator", None), "enabled", False)))

    @staticmethod
    def _read_duration_s(text: str) -> float:
        """How long to hold the speaking pose + caption with no audio to pace it.
        ~12 chars/sec, clamped."""
        n = len((text or "").strip())
        return max(2.5, min(9.0, n / 12.0)) if n else 2.5

    # continuous translator (real-time: constantly listen + translate + play)
    async def _translator_supervisor_loop(self):
        """Start/stop (and restart) the continuous translator as the on-stage toggle
        and language pickers change (they arrive as live config_updates). A running
        session captures its target language at connect time, so a target change
        must reconnect — otherwise it keeps translating into the old language (or,
        if target == the spoken language, just echoes the speaker back)."""
        async def _stop(task):
            if self._translator_stop is not None:
                self._translator_stop.set()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

        while self._running:
            await asyncio.sleep(0.4)
            try:
                want = self._translator_mode()
                target = self.config.translator.target_language if want else None
                task = self._translator_task
                running = task is not None and not task.done()
                target_changed = running and (self._translator_target != target)
                if (want and not running) or target_changed:
                    if running:                       # reconnect with the new target
                        await _stop(task)
                    self._translator_stop = asyncio.Event()
                    self._translator_target = target
                    self._translator_task = asyncio.create_task(self._run_continuous_translator())
                elif not want and running:
                    await _stop(task)
                    self._translator_task = None
                    self._translator_target = None
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Translator supervisor error: %s", e)

    async def _run_continuous_translator(self):
        """Hold a persistent live-translate session for as long as translator mode is
        on: tap the raw mic, stream it to the translate model, and play the translated
        audio as it arrives — constantly, a couple of seconds behind, never waiting
        for the speaker to finish. Suspends the conversational pipeline (utterances
        are ignored while active) and cleans up on stop."""
        import queue as _queue
        loop = asyncio.get_event_loop()
        tcfg = self.config.translator
        target = tcfg.target_language
        # ~16s of 32ms frames; drop oldest on overrun so the mic thread never blocks.
        frame_q = _queue.Queue(maxsize=500)
        speaker = _StreamingSpeaker(self.live_client.OUTPUT_RATE)
        speaker.start()
        self.audio_capture.mute()                 # silence the conversational VAD path
        self.audio_capture.set_raw_sink(frame_q)  # …but keep tapping raw frames
        await self.avatar_bridge.set_state("listening", 0.6)
        await self.avatar_bridge.set_thinking_text("")
        self.session_mgr.set_rasa_state("listening")
        logger.info("Translator ON — continuous %s → %s", tcfg.source_language, target)

        # Speaking/listening + anti-feedback gate. When translated audio is flowing we
        # show the speaking state AND pause the mic tap (so the avatar never hears —
        # and re-translates — its own output, which otherwise loops the last
        # sentence forever). When it goes quiet we listen again.
        st = {"speaking": False, "last_audio": 0.0}

        def on_audio(chunk):
            # Runs on the event loop (called from translate_stream's receiver).
            speaker.feed(chunk)                  # play everything (silence is harmless)
            # The model streams SILENCE non-stop between translations; only genuine
            # speech counts as "speaking", otherwise the mic gate never reopens and
            # only the first phrase ever gets translated.
            if int(np.abs(chunk.astype(np.int32)).max()) <= _TRANSLATOR_SPEECH_LEVEL:
                return
            st["last_audio"] = loop.time()
            if not st["speaking"]:
                st["speaking"] = True
                self.audio_capture.pause_raw_sink()
                loop.create_task(self.avatar_bridge.set_state("speaking", 0.85))

        async def _monitor():
            while not self._translator_stop.is_set():
                await asyncio.sleep(0.2)
                if st["speaking"] and (loop.time() - st["last_audio"]) > 1.0:
                    st["speaking"] = False
                    # Drop any mic audio captured at the gate edges, then listen.
                    self.audio_capture.resume_raw_sink()
                    try:
                        while True:
                            frame_q.get_nowait()
                    except Exception:
                        pass
                    await self.avatar_bridge.set_state("listening", 0.6)

        mon = asyncio.create_task(_monitor())
        # Hold the session here, reconnecting with exponential backoff on a dropped
        # or refused connection (transient network/DNS) instead of letting the
        # supervisor hammer it. translate_stream only returns when stop is requested.
        backoff = 1.0
        try:
            while not self._translator_stop.is_set():
                t_start = loop.time()
                try:
                    await self.live_client.translate_stream(
                        frame_queue=frame_q, on_audio=on_audio,
                        target_language=target, stop_event=self._translator_stop)
                    break  # returned cleanly (stop requested)
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    # A session that ran a while was healthy → reset; else back off.
                    backoff = 1.0 if (loop.time() - t_start) > 30 else min(backoff * 2, 15.0)
                    logger.warning("Continuous translator session error (%s) — "
                                   "reconnecting in %.0fs", e, backoff)
                    st["speaking"] = False
                    self.audio_capture.resume_raw_sink()
                    try:
                        await self.avatar_bridge.set_state("listening", 0.6)
                    except Exception:
                        pass
                    try:  # honour a stop request during the wait
                        await asyncio.wait_for(self._translator_stop.wait(), timeout=backoff)
                        break
                    except asyncio.TimeoutError:
                        pass
        finally:
            mon.cancel()
            try:
                await mon
            except (asyncio.CancelledError, Exception):
                pass
            self.audio_capture.clear_raw_sink()
            speaker.finish()
            try:
                await loop.run_in_executor(None, speaker.wait)
            except Exception:
                pass
            self.audio_capture.unmute()
            await self.avatar_bridge.set_idle()
            logger.info("Translator OFF — continuous session ended")

    async def _translate_utterance(self, utterance):
        """SUPERSEDED by the continuous translator (_run_continuous_translator); kept
        for reference. Translator mode: translate one captured utterance with the live-translate
        model and speak the result, streaming the translated audio as it arrives.
        No identity, persona, gating or persistence — a pure speech-to-speech
        translator. Always resumes listening."""
        loop = asyncio.get_event_loop()
        tcfg = self.config.translator
        speaker = None
        try:
            self.audio_capture.mute()
            await self.avatar_bridge.set_state("thinking", 0.7)
            self.session_mgr.set_rasa_state("thinking")

            speaker = _StreamingSpeaker(self.live_client.OUTPUT_RATE)
            first = {"pending": True}

            async def _on_audio(chunk, _f=first, _s=speaker):
                if _f["pending"]:
                    _f["pending"] = False
                    _s.start()
                    await self.avatar_bridge.set_state("speaking", 0.85)
                    await self.avatar_bridge.set_thinking_text("")
                _s.feed(chunk)

            heard, translated, n = await self.live_client.translate_turn(
                audio_pcm=utterance.pcm_data, sample_rate=utterance.sample_rate,
                target_language=tcfg.target_language,
                source_language=tcfg.source_language, on_audio=_on_audio)

            if not first["pending"]:
                # Caption the translation, then wait for playback to drain.
                await self.avatar_bridge.set_speaking(translated or "")
                speaker.finish()
                await loop.run_in_executor(None, speaker.wait)
            else:
                await self.avatar_bridge.set_thinking_text("")
                logger.info("Translate: no audio returned (heard=%r)",
                            (heard or "")[:60])
        except Exception as e:
            logger.error("Translate turn failed: %s", e, exc_info=True)
        finally:
            if speaker is not None:
                speaker.finish()
            await self._resume_listening(beep=False)

    async def _finish_live_reply(self, speaker, resp, streamed: bool):
        """Finalize a STREAMED Gemini Live reply, then resume listening.

        The reply audio has already been streaming to ``speaker`` since its first
        chunk. Here we set the caption + the precise avatar state (now that the
        metadata is in) and block until playback drains — overlapping the turn's
        persistence. If nothing streamed (a failed turn), fall back to voicing the
        (fallback) text via the normal speak path, which resumes on its own."""
        if not streamed:
            await self._speak_and_resume(
                resp.response_text, avatar_state=resp.avatar_state,
                avatar_intensity=resp.avatar_intensity)
            return
        loop = asyncio.get_event_loop()
        try:
            await self.avatar_bridge.set_state(resp.avatar_state or "speaking",
                                               resp.avatar_intensity)
            await self.avatar_bridge.set_thinking_text("")
            await self.avatar_bridge.set_speaking(resp.response_text)
            speaker.finish()
            await loop.run_in_executor(None, speaker.wait)
        except Exception as e:
            logger.error("Live reply finalize failed: %s", e)
        finally:
            await self._resume_listening()

    async def _speak_and_resume(self, text, avatar_state="speaking",
                                age_group="unknown", mood="neutral", avatar_intensity=0.8,
                                reply_pcm=None, reply_sr=None):
        """Speak ``text`` then resume listening.

        ``reply_pcm``/``reply_sr`` carry audio that was ALREADY rendered this turn
        — the Gemini Live conversational reply — so it plays without any extra
        synthesis call. With no pre-rendered audio (proactive greetings/welcomes,
        error prompts) the line is voiced on demand: by Gemini in Live mode, or by
        the AvalAI TTS client otherwise."""
        loop = asyncio.get_event_loop()
        # Offline mode: no TTS. Show the reply as text, hold the pose for a
        # read-time interval, then resume listening.
        if self._offline_mode():
            try:
                await loop.run_in_executor(None, self.filler_player.stop)
                await self.avatar_bridge.set_state(avatar_state, avatar_intensity)
                await self.avatar_bridge.set_thinking_text("")
                await self.avatar_bridge.set_speaking(text)
                await asyncio.sleep(self._read_duration_s(text))
            except Exception as e:
                logger.error("Offline text display failed: %s", e)
                await self.avatar_bridge.set_thinking_text("")
            finally:
                await self._resume_listening()
            return
        # Nothing to say and nothing pre-rendered → just go back to listening.
        have_audio = reply_pcm is not None and len(reply_pcm) > 0
        if not (text or "").strip() and not have_audio:
            await self._resume_listening()
            return
        # One continuous buffer, played gaplessly. In Live mode the reply audio is
        # the model's own speech (already in reply_pcm); app-authored lines are
        # voiced by the same Gemini voice on demand. In legacy mode the AvalAI TTS
        # client synthesises the whole reply in ONE call (sentence-chunking
        # underruns the output stream and sounds choppy at boundaries).
        try:
            if self._live_mode():
                if not have_audio:
                    reply_pcm, reply_sr = await self.live_client.synthesize(
                        text, avatar_state=avatar_state, age_group=age_group, mood=mood)
                await loop.run_in_executor(None, self.filler_player.stop)
                await self.avatar_bridge.set_state(avatar_state, avatar_intensity)
                await self.avatar_bridge.set_thinking_text("")
                await self.avatar_bridge.set_speaking(text)
                await loop.run_in_executor(None, lambda: _play_pcm(reply_pcm, reply_sr))
            else:
                speech = await loop.run_in_executor(
                    None, lambda: self.tts_client.synthesize(
                        text=text, voice=self.config.llm.tts_voice,
                        avatar_state=avatar_state, age_group=age_group, mood=mood))
                await loop.run_in_executor(None, self.filler_player.stop)
                await self.avatar_bridge.set_state(avatar_state, avatar_intensity)
                await self.avatar_bridge.set_thinking_text("")
                await self.avatar_bridge.set_speaking(text)
                await loop.run_in_executor(
                    None, lambda: self.tts_client.play_audio(speech.pcm_data, speech.sample_rate))
        except Exception as e:
            logger.error("TTS/playback failed: %s", e)
            await self.avatar_bridge.set_thinking_text("")
        finally:
            await self._resume_listening()

    async def _resume_listening(self, beep: bool = True):
        """Return to the listening state. ``beep`` plays the 'now listening'
        earcon — suppressed on the stay-quiet/ignore paths so the kiosk doesn't
        chirp every time it disregards background chatter it wasn't addressed by."""
        self.filler_player.stop()
        self.audio_capture.unmute()
        self._last_utterance_time = time.time()
        if beep:
            asyncio.get_event_loop().run_in_executor(None, _play_beep)
        await self.avatar_bridge.set_listening()
        self.session_mgr.set_rasa_state("listening")

    # background loops
    async def _vision_loop(self):
        try:
            await self.vision.start(on_faces=self.avatar_bridge.broadcast)
        except asyncio.CancelledError:
            self.vision.stop()
        except Exception as e:
            logger.error("Vision loop error: %s", e, exc_info=True)

    async def _idle_roast_loop(self):
        cfg = self.config.idle_roast
        while self._running:
            await asyncio.sleep(2)
            try:
                if self._lock.locked() or self._roast_active or self._translator_mode():
                    continue
                now = time.time()
                if (now - self._last_utterance_time < cfg.silence_trigger_s
                        or now - self._last_roast_time < cfg.cooldown_s
                        or self.vision.face_count == 0):
                    continue
                await self._execute_idle_roast()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Idle roast loop error: %s", e)

    async def _execute_idle_roast(self):
        cfg = self.config.idle_roast
        # The idle-engagement remark is generated by the AvalAI text client; if it
        # wasn't built (Live/Google-only setup, no AvalAI key) just skip it.
        if self.llm_client is None:
            return
        self._roast_active = True
        self._last_roast_time = time.time()
        loop = asyncio.get_event_loop()
        try:
            snap = await loop.run_in_executor(None, self.vision.capture_snapshot_b64)
            if not snap:
                self._roast_active = False
                return
            # The snapshot drives the LOCAL camera picture-in-picture only; it is
            # not uploaded. The remark is generated from the name hint + scene text.
            await self.avatar_bridge.start_camera_pip(snap)
            name_hint = ""
            pid = self.session_mgr.get_interlocutor()
            if pid and self.identity.get(pid):
                name_hint = self.identity.get(pid).name
            scene_text = self.vision.get_scene_state().to_prompt_text()
            roast = await loop.run_in_executor(
                None, lambda: self.llm_client.send_idle_roast(name_hint, scene_text))
            await self.avatar_bridge.set_state(roast.avatar_state, roast.avatar_intensity)
            await self.avatar_bridge.show_idle_roast(roast.roast_text, roast.thinking_text)
            await asyncio.sleep(cfg.pip_duration_s)
        except Exception as e:
            logger.error("Idle roast error: %s", e)
        finally:
            await self.avatar_bridge.stop_camera_pip()
            await self.avatar_bridge.clear_overlay_text()
            await self.avatar_bridge.set_listening()
            self._roast_active = False
            self._last_utterance_time = time.time()

    async def _proactive_presence_loop(self):
        """Watch for a visitor who steps up to the kiosk and greet them before
        they speak. Complements the on-sight greeting of *known* faces (recognition
        thread) and the 30s idle welcome — this is the fast path for an UNKNOWN
        walk-up, the common exhibition case, so the host engages within a second or
        two instead of staring silently."""
        pc = getattr(self.config, "proactive", None)
        period = float(getattr(pc, "poll_interval_s", 0.6)) if pc else 0.6
        while self._running:
            await asyncio.sleep(period)
            try:
                if not getattr(getattr(self.config, "proactive", None), "enabled", True):
                    continue
                if self._lock.locked() or self._roast_active or self._translator_mode():
                    continue
                scene = self.vision.get_scene_state()
                if scene.count == 0:
                    self._welcome_seen.clear()
                    continue
                sel = self._select_welcome_track(scene, time.time())
                if sel is not None:
                    await self._proactive_welcome(sel[0], sel[1])
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Proactive presence loop error: %s", e)

    async def _idle_timeout_loop(self):
        while self._running:
            await asyncio.sleep(10)
            if self.session_mgr.check_idle_timeout():
                self.session_mgr.clear_interlocutor()
                focus = getattr(self, "_focus", None)
                if focus is not None:
                    focus.track_id = None; focus.person_id = None
                await self._clear_active_speaker()
                await self.avatar_bridge.set_idle()
            # AvalAI key-pool stats for the dashboard; empty when those clients
            # weren't built (Live/Google-only setup).
            stats = []
            if self.llm_client is not None:
                stats += self.llm_client.pool.get_stats()
            if self.tts_client is not None:
                stats += self.tts_client.pool.get_stats()
            self.session_mgr.set_key_pool_stats(stats)
            self.session_mgr.set_identity_snapshot(self.identity.snapshot())


    def _addressed_prior(self, visible_speaker, ranked, scene, focus) -> bool:
        """Pre-LLM gate for 'are they talking to me?'. With a single mic, per-track
        lip motion + frontal gaze is the only cue, used to skip side conversations
        (2+ people) and a lone visitor addressing someone off-camera before paying
        for an LLM call.

        Returns True to proceed, False to stay listening. Suppresses only when all
        of these hold, so the kiosk never goes deaf: a person is in frame; for a
        lone person the gate is enabled; the lip signal is producing samples; and
        no one is frontally lip-active. Even then it yields to an ongoing
        conversation whose interlocutor is still present and not idle."""
        if scene.count == 0:
            return True                       # no face to read → answer (no local veto)
        # Lone visitor: apply the off-camera gate only when it's enabled.
        if scene.count == 1 and not getattr(self.config.session,
                                            "lone_addressing_gate", True):
            return True
        if visible_speaker:
            return True                       # frontally lip-active → addressing us
        # A lone visitor facing the kiosk (eligible = near + centered + frontal) is
        # itself a strong "addressing me" signal, so engage even if FaceMesh
        # under-registered lip motion. A genuine off-camera case shows up as not
        # eligible. (Multi-person still needs lip motion to pick who.)
        if scene.count == 1 and any(r.get("eligible") for r in (ranked or [])):
            return True
        # No lip signal at all → we can't tell locally, so answer rather than risk
        # ignoring a real question (the model no longer arbitrates this).
        lip_sensing = any((r.get("lip_energy") or 0) > 0 for r in (ranked or []))
        if not lip_sensing:
            return True
        # Lip signal works and nobody faces us. Keep answering only if mid
        # conversation with a present, non-idle interlocutor. A lone person uses a
        # short continuity window so a sustained off-camera talk that leaked one
        # turn is re-suppressed within seconds.
        now = time.time()
        if scene.count == 1:
            window = float(getattr(self.config.session, "lone_continuity_s", 6.0))
        else:
            window = float(getattr(self.config.session, "focus_release_s", 30.0))
        present = {p.track_id for p in scene.people}
        if focus.track_id in present and (now - focus.last_active) <= window:
            return True
        return False

    def _focus_gate(self, focus, active_tid, scene) -> bool:
        """True → answer; False → ignore as a bystander interruption. The lock is
        held by track, with person-id continuity across track churn, an occlusion
        grace bridging a momentary track loss, and release on leave/idle."""
        now = time.time()
        release_s = float(getattr(self.config.session, "focus_release_s", 30.0))
        present = {p.track_id for p in scene.people}

        # 0 or 1 person in frame → no competition; always answer.
        if scene.count <= 1:
            focus.track_id = active_tid if active_tid is not None else next(iter(present), None)
            focus.person_id = self.vision.track_person(focus.track_id) if focus.track_id else None
            focus.last_active = now
            self._focus_event = "single"
            return True

        had_lock = focus.track_id is not None
        gone = focus.track_id is None or focus.track_id not in present
        idled = (now - focus.last_active) > release_s

        # Occlusion bridge: the focused person's track briefly vanished but they
        # haven't idled out. Hold the floor for a short grace so a passer-by can't
        # steal the conversation; the same person under a fresh track is re-adopted.
        if had_lock and gone and not idled:
            grace = float(getattr(self.config.session, "focus_occlusion_grace_s", 2.5))
            if (now - focus.last_active) <= grace:
                if active_tid is not None:
                    spk_pid = self.vision.track_person(active_tid)
                    if spk_pid and spk_pid == focus.person_id:
                        focus.track_id, focus.last_active = active_tid, now
                        self._focus_event = "reengage"   # our person came back
                        return True
                    self._focus_event = "interrupt"      # someone else mid-occlusion
                    return False
                self._focus_event = "hold"               # nobody clearly addressing
                return False

        # (Re)acquire focus if we have none, the locked track left past grace, or
        # it idled. Counts as a re-engagement only when the same bound person
        # reappears after leaving frame, so the "you're back!" cue never greets the
        # wrong person.
        if focus.track_id is None or gone or idled:
            old_pid = focus.person_id
            new_pid = self.vision.track_person(active_tid) if active_tid else None
            reengaged = (had_lock and gone and not idled
                         and old_pid is not None and new_pid == old_pid)
            focus.track_id = active_tid
            focus.person_id = new_pid
            focus.last_active = now
            self._focus_event = "reengage" if reengaged else "acquire"
            return True

        # Locked, multi-person:
        if active_tid is None or active_tid == focus.track_id:
            focus.last_active = now          # our speaker (or they glanced away)
            self._focus_event = "continue"
            return True
        # A different track is speaking. Same known person (track churn)? adopt it.
        spk_pid = self.vision.track_person(active_tid)
        if spk_pid and spk_pid == focus.person_id:
            focus.track_id, focus.last_active = active_tid, now
            self._focus_event = "adopt"
            return True
        self._focus_event = "interrupt"       # genuine interruption → ignore
        return False

    # complex-scenario spoken cues
    def _select_scene_cue(self, gate, event, visible_speaker, ranked, scene):
        """Pick a pre-baked cue category for this turn, or None to handle it
        normally. Pure decision logic (no I/O) so it's unit-testable. A returned
        category replaces the LLM turn with a short spoken prompt:
          - interruption ignored + a real interrupter → finishing_up
          - the lost interlocutor reappeared → reengage
          - 2+ people addressing us at once → one_at_a_time
          - a lone visitor speaking but not engageable → come_closer
        """
        sc = getattr(self.config, "scene_cues", None)
        if sc is None or not getattr(sc, "enabled", True):
            return None

        if not gate:
            if event == "interrupt" and getattr(sc, "finishing_up", False):
                return "finishing_up"
            return None

        if event == "reengage" and getattr(sc, "reengage", True):
            return "reengage"

        lip_min = float(getattr(self.config.vision, "speaker_lip_min", 0.0006))
        rows = ranked or []
        qualifying = [r for r in rows
                      if r.get("eligible") and (r.get("lip_energy") or 0) >= lip_min]
        if (event in ("acquire", "single") and len(qualifying) >= 2
                and getattr(sc, "one_at_a_time", True)):
            return "one_at_a_time"

        lip_active = any((r.get("lip_energy") or 0) >= lip_min for r in rows)
        if (not visible_speaker and scene.count <= 1 and lip_active
                and getattr(sc, "come_closer", True)):
            return "come_closer"
        return None

    async def _try_scene_cue(self, category: str) -> bool:
        """Play a scene cue if it's off cooldown and a clip exists. Stops the
        latency filler first (same output device). Returns True if a clip played;
        cooldown is recorded only on a real play."""
        sc = getattr(self.config, "scene_cues", None)
        if sc is None or not self.scene_cues.available(category):
            return False
        # await_invite speaks into a private conversation, so it gets a much longer
        # cooldown; other categories share the default.
        cd = float(getattr(sc, "await_invite_cooldown_s", 120.0)
                   if category == "await_invite"
                   else getattr(sc, "cooldown_s", 8.0))
        now = time.time()
        if now - self._cue_cooldowns.get(category, 0.0) < cd:
            return False
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.filler_player.stop)
        await self.avatar_bridge.set_state("speaking", 0.8)
        await self.avatar_bridge.set_thinking_text("")
        played = await loop.run_in_executor(None, lambda: self.scene_cues.play(category))
        if played:
            self._cue_cooldowns[category] = now
        return played

    async def _announce_active_speaker(self, person_id, track_id):
        self.vision.set_gaze_focus(track_id)          # steer gaze at the speaker
        key = person_id or (f"track:{track_id}" if track_id is not None else None)
        if key == getattr(self, "_active_key", None):
            return
        self._active_key = key
        name = role = ""
        if person_id:
            rec = self.identity.get(person_id)
            if rec:
                name, role = rec.name or "", rec.role or ""
        await self.avatar_bridge.send_active_speaker(
            person_id, name=name, role=role, track_id=track_id, active=True)

    async def _clear_active_speaker(self):
        self.vision.set_gaze_focus(None)              # back to nearest-face attention
        if getattr(self, "_active_key", None) is None:
            return
        self._active_key = None
        await self.avatar_bridge.send_active_speaker(None, active=False)