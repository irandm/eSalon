"""Central configuration."""

import os
from pathlib import Path
from dataclasses import dataclass, field

from rasa.prompts import (
    UNIFIED_TURN_SYSTEM_PROMPT,
    ENROLLMENT_SIGNATURE_PROMPT,
    IDLE_ROAST_SYSTEM_PROMPT,
    VISUAL_RESPONSE_SYSTEM_PROMPT,
    TTS_TONE_INSTRUCTION,
)

# Model weights and persistent data live outside the package (Docker sets the env
# vars to /app/models, /app/data, /app/web).
_ROOT = Path(__file__).resolve().parents[2]          # src/rasa/config.py → repo root


def _resolve_dir(env_var: str, default: Path) -> str:
    return os.environ.get(env_var) or str(default)


MODELS_DIR = _resolve_dir("RASA_MODELS_DIR", _ROOT / "models")
DATA_DIR = _resolve_dir("RASA_DATA_DIR", _ROOT / "data")
WEB_DIR = _resolve_dir("RASA_WEB_DIR", _ROOT / "web")


@dataclass
class AudioConfig:
    sample_rate: int = 16_000
    channels: int = 1
    dtype: str = "int16"
    chunk_duration_ms: int = 32
    max_recording_seconds: float = 30.0
    silence_threshold_ms: int = 800
    noise_reduce_stationary: bool = True
    # Silero speech probability needed to count a frame as speech. Higher rejects
    # more non-speech noise. 0.6 is stricter than the 0.5 default.
    vad_threshold: float = 0.6
    energy_floor: float = 200.0
    post_unmute_cooldown_ms: int = 500
    # Whole-segment RMS gate: utterances quieter than this are discarded before any
    # processing. Real speech sits ~400–800 here; raising the floor to 300 rejects
    # whispers / distant chatter the VAD still flags as speech. Tune to your mic +
    # room: raise it if whispers still get through, lower it if soft speech is cut.
    min_utterance_rms: float = 300.0


@dataclass
class LLMConfig:
    base_url: str = "https://api.avalai.ir/v1"
    api_keys: list = field(default_factory=lambda: _load_api_keys())
    model: str = "gpt-4o-mini"
    tts_model: str = "gpt-4o-mini-tts"
    # tts-1 supports ONLY the original voices: alloy, echo, fable, onyx, nova,
    # shimmer. (ballad/ash/coral/sage/verse are gpt-4o-mini-tts-only and tts-1
    # rejects them.) tts-1 also ignores `instructions`, so the avatar_state/age/
    # mood tone-steering does not apply on this model — the voice is flat-but-fast.
    tts_voice: str = "fable"
    # Speech-rate multiplier. For tts-1/tts-1-hd this is sent as the server-side
    # `speed` param (pitch-preserving) so the API returns shorter, smaller audio.
    # For models that ignore `speed` (gpt-4o-mini-tts, gemini TTS) it is applied
    # locally via ffmpeg atempo instead. >1.0 = faster; 1.0 disables; range 0.5–2.0
    # locally, 0.25–4.0 server-side.
    tts_speed: float = 1.2
    # Caps the JSON reply only. The turn output is small (a short Persian reply +
    # a few structured fields), so a tight cap keeps latency down and avoids
    # runaway generations; raise it only if replies start getting truncated.
    max_tokens: int = 1024
    temperature: float = 0.8
    timeout_seconds: float = 0
    # Gemini thinking/reasoning level for the main turn. "low" minimizes the
    # internal thinking budget (faster, cheaper); "medium"/"high" think more.
    # Gemini 3 Pro keeps a small thinking floor and cannot be fully disabled, so
    # "low" is the practical minimum. Set to "" to omit the param entirely (use
    # the model/endpoint default). Sent as the OpenAI-compatible reasoning_effort.
    reasoning_effort: str = "minimal"

    # "api" → remote endpoint for the reply + TTS. Audio is transcribed LOCALLY
    # (faster-whisper) and only the text is sent — no audio or image is uploaded.
    # "local" → offline: local Whisper transcribes, local Gemma (Ollama) answers
    # from text+frame, reply shown on-screen. Toggled live from the avatar page.
    backend: str = "api"

    # Gemini Live (Google AI Studio) — the real-time, audio-to-audio backend.
    # When use_live is True AND backend != "local", each captured utterance is
    # streamed to the Live model (live_model), which natively transcribes it,
    # reasons over the injected scene/identity context, SPEAKS the Persian reply,
    # and returns the structured turn metadata via a tool call — collapsing the
    # separate STT (gpt-4o-mini-transcribe), LLM (gpt-4o-mini) and TTS
    # (gpt-4o-mini-tts) calls into ONE low-latency streaming session for better
    # speed and native-audio accuracy. PRIVACY: unlike the "api"/"local" paths,
    # this UPLOADS the raw utterance audio to Google (the deliberate trade-off).
    # Requires a Google AI Studio key (GOOGLE_API_KEY); the AvalAI keys do NOT
    # work with the Live API. Set False to fall back to the legacy AvalAI triad.
    use_live: bool = True
    live_model: str = "gemini-3.1-flash-live-preview"
    # Prebuilt Live voice. The native-audio model is multilingual and follows the
    # Persian system prompt; swap for any prebuilt voice (Charon, Kore, Puck,
    # Aoede, Fenrir, …). Tunable live from the Control Center.
    live_voice: str = "Charon"
    # BCP-47 language for the Live session. Anchors both the spoken output and the
    # input transcription to Persian — without it the raw input transcription
    # auto-detects and frequently mis-labels Persian speech as French/Korean/etc.
    live_language: str = "fa-IR"
    # Hard ceiling (seconds) on a single Live turn/synthesis round-trip, so a
    # stalled session can never freeze the avatar — it falls back to a short spoken
    # error and resumes listening. Bounds the receive loop, not the audio length.
    live_timeout_s: float = 30.0
    # Google AI Studio keys for the Live backend, read from GOOGLE_API_KEY
    # (comma-separated) or GOOGLE_API_KEY_1..20. Separate from api_keys (AvalAI).
    google_api_keys: list = field(default_factory=lambda: _load_google_api_keys())
    # Ollama's OpenAI-compatible endpoint. Run `ollama serve` and
    # `ollama pull gemma3:4b` first; gemma3:4b is multimodal (text+image).
    local_base_url: str = "http://localhost:11434/v1"
    local_model: str = "gemma3:4b"
    # Ollama ignores the key, but the OpenAI SDK requires a non-empty string.
    local_api_key: str = "ollama"


def _load_api_keys() -> list:
    """Load AvalAI (legacy api/tts/stt) keys from the environment."""
    keys = []
    main_key = os.environ.get("GEMINI_API_KEY", "")
    if main_key:
        keys.extend([k.strip() for k in main_key.split(",") if k.strip()])
    for i in range(1, 21):
        k = os.environ.get(f"GEMINI_API_KEY_{i}", "")
        if k and k not in keys:
            keys.append(k)
    return keys


def _load_google_api_keys() -> list:
    """Load Google AI Studio keys (Gemini Live backend) from the environment:
    GOOGLE_API_KEY (comma-separated) and/or GOOGLE_API_KEY_1..20."""
    keys = []
    main_key = os.environ.get("GOOGLE_API_KEY", "")
    if main_key:
        keys.extend([k.strip() for k in main_key.split(",") if k.strip()])
    for i in range(1, 21):
        k = os.environ.get(f"GOOGLE_API_KEY_{i}", "")
        if k and k not in keys:
            keys.append(k)
    return keys


@dataclass
class STTConfig:
    """Speech-to-text config.

    backend:
      - "api"   → remote transcription model (api_model, e.g. gpt-4o-mini-transcribe).
                  NOTE: the utterance AUDIO is uploaded to the endpoint each turn
                  (it does NOT stay on-device) — chosen for accuracy over privacy.
      - "local" → faster-whisper on-device (model_size); audio never leaves the box.
    For a fully air-gapped/offline setup set BOTH llm.backend and stt.backend to
    "local"."""

    backend: str = "api"
    # Remote transcription model used when backend == "api".
    api_model: str = "gpt-4o-mini-transcribe"

    engine: str = "faster-whisper"
    # Local faster-whisper model used when backend == "local" (offline STT). A path
    # relative to the models dir so the project is portable across machines; ships
    # in models/whisper-med-fa-ct2 (a Persian-tuned CT2 model). May also be a bare
    # size name ("tiny"/"base"/"medium") which faster-whisper auto-downloads — a
    # weaker but zero-setup fallback. Unused in the default Gemini Live backend,
    # which transcribes natively.
    model_size: str = os.path.join(MODELS_DIR, "whisper-med-fa-ct2")

    device: str = "auto"            # "auto" → CUDA if available else CPU
    compute_type: str = "auto"      # "auto" → float16 on GPU, int8 on CPU
    language: str = "fa"            # spoken-language hint (ISO code)
    beam_size: int = 1              # 1 = greedy (fastest)


@dataclass
class PromptConfig:
    """Editable prompt text driving the assistant's persona and voice."""

    system_prompt: str = UNIFIED_TURN_SYSTEM_PROMPT          # unified turn prompt
    idle_engagement_prompt: str = IDLE_ROAST_SYSTEM_PROMPT
    visual_response_prompt: str = VISUAL_RESPONSE_SYSTEM_PROMPT  # legacy camera-only fallback
    tts_tone: str = TTS_TONE_INSTRUCTION


@dataclass
class AvatarConfig:
    websocket_host: str = "localhost"
    websocket_port: int = 8765
    default_state: str = "idle"
    heartbeat_interval_s: float = 2.0


@dataclass
class SessionConfig:
    # Trailing turns sent to the LLM each call. Older context is preserved in the
    # trimmed summary, so this stays small to keep the input (and latency) down.
    max_history_turns: int = 10
    idle_timeout_s: float = 180.0
    archive_sessions: bool = True

    # Hold the engaged speaker's track this long (s) across pauses before another
    # person may take over. Releases immediately when they leave the frame.
    focus_release_s: float = 30.0

    # Hold the floor this long when the focused track briefly vanishes (occlusion,
    # detector miss) so a passer-by can't hijack the conversation.
    focus_occlusion_grace_s: float = 2.5

    # With a single person in frame, engage only if they're visually addressing the
    # kiosk (frontally lip-active), so a lone visitor on a phone doesn't trigger a
    # reply. Without lip sensing a lone, camera-facing speaker is still engaged.
    # Set False to always engage a lone speaker. (The "are they addressing me?"
    # decision is fully local now — the LLM no longer arbitrates it.)
    lone_addressing_gate: bool = True

    # Continuity window (s) for a lone engaged speaker who briefly looks away.
    # Short on purpose, so a sustained off-camera talk is re-gated quickly.
    lone_continuity_s: float = 6.0


@dataclass
class FaceDetectorConfig:
    yolo_face_model_path: str = os.path.join(MODELS_DIR, "yolov12nface.pt")
    yolo_person_model_path: str = ""
    face_confidence: float = 0.40
    person_confidence: float = 0.45
    iou_threshold: float = 0.45
    smooth_alpha: float = 0.35


@dataclass
class VisionConfig:
    """Perception layer: camera, detection, tracking, frame buffer, montage."""

    gaze_camera_index: int = 0
    frame_width: int = 640
    frame_height: int = 480
    detect_fps: float = 15.0

    # Rolling buffer used to pick the best frame(s) at utterance time.
    buffer_seconds: float = 3.0
    buffer_sample_fps: float = 6.0

    # Active-speaker montage: number of tiles spanning the utterance window.
    montage_tiles: int = 3
    montage_tile_px: int = 160

    # Centroid tracker association distance (fraction of frame width).
    track_match_dist: float = 0.18
    # How long a track survives without a detection. A touch above a brief
    # occlusion so the interlocutor's track isn't dropped when someone walks past.
    track_forget_seconds: float = 2.0

    lip_motion_enabled: bool = True
    # Max faces FaceMesh tracks for lip-motion; beyond this, geometry-only scoring.
    max_faces: int = 6

    # Active-speaker selection (multi-person disambiguation).
    # Proximity: face_width / frame_width must be ≥ this. Lower for wide lenses.
    speaker_near_min: float = 0.16
    # Centering: |cx - 0.5| must be ≤ this.
    speaker_center_max: float = 0.34
    # Frontal-ness (nose symmetry, 0..1) must be ≥ this when FaceMesh provides it;
    # 0.0 disables.
    speaker_frontal_min: float = 0.55
    # In-window mouth-openness variance must exceed this to count as the active
    # speaker. Low enough that soft speakers register, well above the jitter floor.
    speaker_lip_min: float = 0.00025

    # Liveness floor, much lower than speaker_lip_min: separates no lip movement (a
    # recording) from some movement (a real, even soft, speaker). Used only by the
    # write-liveness gate. Don't push below ~0.00003 or still faces read as live.
    lip_liveness_min: float = 0.00005
    # Peak-to-peak openness swing to call a tracked face "live". Scales linearly
    # with mouth opening, so it's the primary liveness signal; the variance floor
    # is a secondary OR-condition. Calibrated against real (even soft/eating)
    # speech measuring ~0.011 peak-to-peak; 0.012 was rejecting genuine speakers
    # as "not live", so keep this comfortably below that with margin.
    lip_liveness_range_min: float = 0.008
    # Trust a "still face → not live" verdict only with at least this many lip
    # samples; with fewer, fail open (blocking a real speaker is worse).
    lip_liveness_min_samples: int = 3
    # Geometry fallback when lip sensing is unavailable: trust the speaker's face
    # only if one eligible candidate is this many times wider than the next.
    speaker_dominance_ratio: float = 1.6

    # JPEG quality for frames/crops sent to the model. 60 is ample for the
    # coarse facial/scene features the LLM reads, and roughly a third smaller
    # on the wire than 80 — cuts upload time on slow networks.
    jpeg_quality: int = 60

    # Full-frame snapshots sent to the LLM are downscaled to fit within this
    # bound (preserving aspect ratio) before JPEG encoding. The model does not
    # need full capture resolution to read scene/expression, and 320px wide is
    # ~4x fewer pixels than the 640x480 capture. Face crops are NOT downscaled
    # here — they stay at capture quality for recognition reasoning.
    snapshot_max_width: int = 320
    snapshot_max_height: int = 240


@dataclass
class IdentityConfig:
    """Identity/memory store and recognition policy."""

    # Storage root, created on first use (persistent volume, outside the package).
    store_dir: str = field(
        default_factory=lambda: os.path.join(DATA_DIR, "identity_store")
    )

    # Recognition confidence zones (see prompts + orchestrator).
    high_confidence: float = 0.80
    medium_confidence: float = 0.80

    # Voice matcher: separate from the face one (own dim/metric/threshold). These
    # defaults suit resemblyzer; the recognition service overwrites them at startup
    # from whichever voice engine loads.
    voice_metric: str = "cosine"
    voice_recognition_threshold: float = 0.75
    voice_recognition_margin: float = 0.06
    # Voiceprints retained per person (weakest/oldest rotated out).
    max_voice_embeddings: int = 12

    # Perform face-derived writes (enroll, attach photo, bind track) only when the
    # crop is confirmed to be the speaker — ≤1 person in frame, or a visually
    # confirmed active speaker. In an unconfirmed multi-person frame those writes
    # are deferred. Set False for the old eager behaviour.
    strict_multispeaker_attribution: bool = True

    # When lip sensing is available, write durable identity (new person, voiceprint,
    # dossier) only if someone in frame was visibly lip-active during the utterance;
    # otherwise the audio is treated as a recording and nothing durable is written.
    # Responses still happen. Set False to enroll regardless of lip motion.
    require_lip_liveness_for_writes: bool = True

    # Greet a recognised, named face the moment it appears, before they speak —
    # so a returning visitor is welcomed by name on sight instead of waiting to be
    # spoken to. On by default (an exhibition host should feel alive). After the
    # greeting the session is seeded with it, so when the visitor replies the LLM
    # continues the conversation rather than re-greeting. Set False to let the LLM
    # own all greetings (greet only once the visitor actually speaks).
    proactive_greeting_enabled: bool = True

    # Identity hysteresis: smoothing + margin to switch the bound interlocutor.
    confidence_smooth_alpha: float = 0.5
    switch_margin: float = 0.15

    # Shortlist: how many gallery candidates to verify against per turn.
    shortlist_size: int = 5
    reference_montage_tile_px: int = 220

    # Reference images per person (oldest/lowest-quality rotated out).
    max_reference_images: int = 6

    # On a confident, trusted match, auto-capture a fresh photo if the newest one
    # is older than this many hours. Auto-refreshed photos grade below a
    # user-requested update or a curated headshot. 0 disables.
    auto_photo_refresh_hours: float = 24.0

    # Provisional (unknown) record retention before auto-expiry, in hours.
    provisional_retention_hours: float = 72.0

    # If False, unknown strangers are not persisted to disk (privacy-first).
    persist_unknowns: bool = True

    # Require an explicit promote/consent before a provisional becomes durable.
    require_consent_to_promote: bool = True


@dataclass
class VoiceConfig:
    """Voice-to-profile association: an audio-side identity signal independent of
    vision. A voiceprint of each utterance is matched against per-person
    voiceprints, so attribution follows whoever produced the audio rather than the
    framed face. Degrades gracefully: falls back to an MFCC encoder if no backend
    is installed, and relies on the face/geometry path when a person has no
    voiceprints yet."""

    # Disabled: the enrolled voiceprints don't match live speakers (similarity
    # ~0.3–0.4 vs the 0.65 line), so every utterance was being demoted to
    # "unverified" — sabotaging identity AND adding a ~1–2s/turn embedding cost on
    # CPU. With this False the service loads no engine and identify_utterance is a
    # no-op, so identity rests on face recognition. Re-enable after re-enrolling
    # clean voiceprints.
    enabled: bool = False
    # "auto" picks resemblyzer → speechbrain → mfcc; or force one of those.
    backend: str = "auto"

    # Minimum captured speech (s) before embedding an utterance; short words make
    # unreliable voiceprints. Below this, skip voice matching for the turn.
    min_utterance_seconds: float = 1.0

    # When we're sure who spoke, attach this utterance's voiceprint to their record
    # so voice matching improves across sessions.
    enrich_on_confident: bool = True

    # When True, a confident voice match may override a conflicting confident face
    # match. When False, voice is consulted only where the face signal is unsure.
    voice_overrides_face: bool = True

    # A confident voiceprint matching a different enrolled person than the standing
    # interlocutor triggers a switch. Set False for vision-only floor control.
    allow_voice_switch: bool = True

    # Mismatch guard: if the face identifies a person who has a voiceprint but the
    # spoken voice doesn't match it, make the turn write-neutral (no name/dossier
    # overwrite, no voiceprint pollution). Set False to disable.
    mismatch_guard: bool = True
    # How far below the accept line the similarity must fall to count as a
    # contradiction; the margin avoids flagging a genuine but weak match.
    mismatch_margin: float = 0.10
    # On a contradiction, also drop the binding so the avatar doesn't address the
    # speaker by the on-file name. Set False to keep responding under the
    # recognized name while still protecting the stored profile.
    mismatch_demote_identity: bool = True


@dataclass
class SceneCueConfig:
    """Pre-baked spoken cues for multi-speaker moments. Short clips generated by
    core.generate_scene_cues and played by SceneCuePlayer at the gating decision
    points; a cue replaces an LLM turn, then resumes listening. Conservative by
    design (per-category cooldown + on/off flags); finishing_up defaults off."""

    enabled: bool = True
    # Override the clip directory; empty → package assets/scene_cues.
    directory: str = ""
    # Minimum gap (s) between two plays of the same category.
    cooldown_s: float = 8.0

    one_at_a_time: bool = True      # 2+ people address the kiosk at once
    come_closer: bool = True        # a lone speaker too far / turned away to engage
    reengage: bool = True           # the interlocutor was lost then reappeared
    finishing_up: bool = False      # politely defer a bystander interruption (opt-in)
    await_invite: bool = False      # note availability when a side conversation lingers
    # await_invite speaks into a private conversation, so it gets a much longer
    # cooldown.
    await_invite_cooldown_s: float = 120.0


@dataclass
class IdleRoastConfig:
    silence_trigger_s: float = 30.0
    cooldown_s: float = 60.0
    pip_duration_s: float = 13.0
    snapshot_width: int = 320
    snapshot_height: int = 240


@dataclass
class ProactiveConfig:
    """Make the host feel alive: proactively welcome a visitor who steps up to the
    kiosk, before they say anything, so the avatar never just stares silently
    waiting to be spoken to.

    Known, named visitors are greeted by name by the recognition path
    (identity.proactive_greeting_enabled). This layer covers the common exhibition
    case — an UNKNOWN walk-up — with a warm, instant greeting. Conservative by
    design: proximity + centering + a short dwell + cooldowns, so it welcomes
    someone who actually approached the screen, not a passer-by."""

    enabled: bool = True
    # How often the presence loop samples the scene (s).
    poll_interval_s: float = 0.6
    # A visitor's face must be at least this wide (fraction of frame width) to
    # count as "stepped up to the kiosk" rather than a distant passer-by.
    approach_size_min: float = 0.14
    # ...and roughly in front of the screen: |cx - 0.5| ≤ this.
    approach_center_max: float = 0.40
    # Must linger this long (s) before being welcomed, so people merely walking
    # past the frame aren't hailed.
    dwell_seconds: float = 1.2
    # Don't re-welcome the same visitor (track or resolved person) within this
    # window (s).
    revisit_cooldown_s: float = 90.0
    # Minimum gap (s) between any two proactive welcomes, so a small crowd isn't
    # greeted one-by-one in a rush.
    min_interval_s: float = 6.0


@dataclass
class DashboardConfig:
    streamlit_port: int = 8000
    refresh_interval_s: float = 1.0


@dataclass
class AnalyticsConfig:
    """Tuning for core.analytics.AnalyticsEngine (the dashboard Analytics page).
    Every field is optional; the engine falls back to built-in defaults."""

    # Report cache (a one-row SQLite key-value table). A legacy .json path is
    # accepted and mapped to the sibling .db.
    cache_path: str = field(
        default_factory=lambda: os.path.join(DATA_DIR, "identity_store", "analytics_cache.db")
    )

    # Rebuild the cache at startup so the first dashboard load is warm.
    refresh_on_start: bool = True

    # Lead phone-number regex. Empty → the engine's built-in Iranian-mobile pattern.
    lead_phone_regex: str = ""

    # Characters of surrounding message text stored as each lead's excerpt.
    excerpt_chars: int = 160

    # Dotted attribute paths searched (in order) for a person's mood.
    mood_attribute_paths: list = field(
        default_factory=lambda: ["user_profile.detected_mood", "detected_mood", "mood"]
    )

    # Topic taxonomy: label -> keywords. Empty → the engine's built-in taxonomy.
    topic_keywords: dict = field(default_factory=dict)


@dataclass
class SMSConfig:
    """Outbound SMS (service-request notifications) via the sms.ir gateway.
    Secrets come from the environment. When disabled or unconfigured, the client
    logs and returns a failure result rather than raising, so the request is still
    registered."""

    enabled: bool = True
    provider: str = "sms.ir"
    api_url: str = "https://api.sms.ir/v1/send/likeToLike"
    api_key: str = field(default_factory=lambda: os.environ.get("SMSIR_API_KEY", ""))
    line_number: str = field(
        default_factory=lambda: os.environ.get("SMSIR_LINE_NUMBER", "30002108020070"))
    default_notify_number: str = field(
        default_factory=lambda: os.environ.get("SMS_NOTIFY_NUMBER", ""))
    # Confirmation SMS to a campaign registrant when the campaign has no custom
    # template. Supports {name} / {campaign} placeholders (dropped when empty).
    lead_applicant_template: str = (
        "ثبت‌نام شما با موفقیت ثبت شد. به‌زودی همکاران ما با شما تماس می‌گیرند.")
    timeout_s: float = 10.0
    # Cap the body to keep cost predictable.
    max_text_chars: int = 480


@dataclass
class TranslatorConfig:
    """Smart-translator mode. When ``enabled`` (toggled live from the avatar page),
    the host stops being رابو and becomes a real-time speech translator: each
    captured utterance is sent to Google's ``gemini-3.5-live-translate-preview``
    (audio-to-audio) and the translation is spoken back. Identity, persona,
    dossier, campaigns and proactive greetings are all suspended while active.

    The model AUTO-DETECTS the spoken (source) language, so ``source_language`` is
    only a UI hint; ``target_language`` (BCP-47, e.g. "en", "fa", "ar") drives the
    translation. Requires the Gemini Live backend (a Google AI Studio key)."""

    enabled: bool = False
    # UI hint only — the model detects the source language itself. "auto" = let it.
    source_language: str = "auto"
    # BCP-47 target the speech is translated INTO.
    target_language: str = "en"
    model: str = "gemini-3.5-live-translate-preview"
    # echo_target_language is always ON (speech already in the target language is
    # passed straight through) — hardcoded in the Live client, not configurable.


@dataclass
class RasaConfig:
    audio: AudioConfig = field(default_factory=AudioConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    stt: STTConfig = field(default_factory=STTConfig)
    prompts: PromptConfig = field(default_factory=PromptConfig)
    avatar: AvatarConfig = field(default_factory=AvatarConfig)
    session: SessionConfig = field(default_factory=SessionConfig)
    face_detector: FaceDetectorConfig = field(default_factory=FaceDetectorConfig)
    vision: VisionConfig = field(default_factory=VisionConfig)
    identity: IdentityConfig = field(default_factory=IdentityConfig)
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    idle_roast: IdleRoastConfig = field(default_factory=IdleRoastConfig)
    scene_cues: SceneCueConfig = field(default_factory=SceneCueConfig)
    proactive: ProactiveConfig = field(default_factory=ProactiveConfig)
    dashboard: DashboardConfig = field(default_factory=DashboardConfig)
    analytics: AnalyticsConfig = field(default_factory=AnalyticsConfig)
    sms: SMSConfig = field(default_factory=SMSConfig)
    translator: TranslatorConfig = field(default_factory=TranslatorConfig)


CONFIG = RasaConfig()
