"""
Text-to-speech client with key pool rotation.
"""

import logging
import time
from dataclasses import dataclass

import numpy as np
import soundfile as sf
import io

from .key_pool import APIKeyPool
from ..prompts import TTS_TONE_INSTRUCTION

logger = logging.getLogger("rasa.tts")

GEMINI_TTS_SAMPLE_RATE = 24_000

_TRANSIENT_KEYWORDS = (
    "timeout", "timed out", "connection", "reset",
    "500", "502", "503", "504",
)


import subprocess
import imageio_ffmpeg

_FFMPEG_EXE: str | None = None


def _get_ffmpeg_exe() -> str:
    """Resolve and cache the ffmpeg executable path (avoids per-call lookup)."""
    global _FFMPEG_EXE
    if _FFMPEG_EXE is None:
        _FFMPEG_EXE = imageio_ffmpeg.get_ffmpeg_exe()
    return _FFMPEG_EXE


def _ffmpeg_decode(data: bytes, sample_rate: int = 24_000) -> tuple[np.ndarray, int]:
    """Decode any ffmpeg-readable container to PCM int16 mono at sample_rate.

    The input container (Ogg/Opus, WAV, MP3, FLAC, ...) is auto-detected by
    ffmpeg, and any input sample rate is resampled to sample_rate on output.
    Pipes via stdin/stdout — no temp files on the playback hot path.
    """
    ffmpeg = _get_ffmpeg_exe()
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error",
         "-i", "pipe:0",                       # auto-detect input format
         "-f", "s16le", "-acodec", "pcm_s16le",
         "-ac", "1", "-ar", str(sample_rate), "pipe:1"],
        input=data,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg decode failed (rc={proc.returncode}): "
                           f"{proc.stderr.decode(errors='replace').strip()}")
    return np.frombuffer(proc.stdout, dtype=np.int16), sample_rate


def _time_stretch(pcm: np.ndarray, sample_rate: int, speed: float) -> np.ndarray:
    """Speed speech up/down WITHOUT changing pitch, via ffmpeg's ``atempo`` filter.

    ``speed`` > 1 shortens the audio (faster delivery, fewer samples); 1.0 is a
    no-op. gpt-4o-mini-tts ignores the API ``speed`` param and prompt cues, so we
    do it here on the decoded PCM — works for any TTS model/proxy. A single
    ``atempo`` stage covers 0.5–2.0; we clamp to that range.
    """
    if speed is None or abs(float(speed) - 1.0) < 1e-3 or pcm.size == 0:
        return pcm
    speed = max(0.5, min(2.0, float(speed)))
    ffmpeg = _get_ffmpeg_exe()
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error",
         "-f", "s16le", "-ac", "1", "-ar", str(sample_rate), "-i", "pipe:0",
         "-filter:a", f"atempo={speed:.3f}",
         "-f", "s16le", "-ac", "1", "-ar", str(sample_rate), "pipe:1"],
        input=np.ascontiguousarray(pcm, dtype="<i2").tobytes(),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        logger.warning("atempo speed-up failed (rc=%s); using original tempo: %s",
                       proc.returncode, proc.stderr.decode(errors="replace").strip())
        return pcm
    return np.frombuffer(proc.stdout, dtype=np.int16)


# Container magic numbers we may receive from an OpenAI-compatible TTS endpoint.
# All are 3-4 bytes, so the chance of a raw-PCM stream coincidentally starting
# with one is negligible (~1 in 16M+). The bare MP3 frame-sync (0xFF 0xEx) is
# deliberately NOT used for sniffing: it's only 2 bytes and collides with raw
# PCM too easily. We request WAV (self-describing), so MP3 is not expected.
_CONTAINER_MAGICS = (b"OggS", b"RIFF", b"fLaC", b"ID3")


def _decode_tts_audio(audio_bytes: bytes, sample_rate: int = 24_000) -> tuple[np.ndarray, int]:
    """Decode TTS response bytes to PCM int16, sniffing the actual format.

    OpenAI-compatible proxies frequently ignore response_format, so the body may
    arrive as Ogg/Opus, WAV, MP3, FLAC, or raw headerless PCM regardless of what
    was requested (e.g. gapgpt returns raw PCM, avalai returns Ogg/Opus). If a
    known container magic appears near the start it is decoded with ffmpeg
    (handling any leading whitespace/junk some proxies prepend). Otherwise the
    payload is treated as raw signed 16-bit little-endian mono PCM at
    sample_rate — what response_format="pcm" yields for gpt-4o-mini-tts, which
    outputs 24kHz.
    """
    if not audio_bytes:
        raise RuntimeError("empty TTS response")

    head = audio_bytes[:4096]
    for magic in _CONTAINER_MAGICS:
        idx = head.find(magic)
        if idx >= 0:
            return _ffmpeg_decode(audio_bytes[idx:], sample_rate)

    # No recognizable container → raw PCM. Drop a trailing half-sample if any.
    n = len(audio_bytes)
    if n % 2:
        audio_bytes = audio_bytes[: n - 1]
    pcm = np.frombuffer(audio_bytes, dtype="<i2").astype(np.int16, copy=False)
    logger.debug(
        f"TTS response had no container header ({n} bytes); "
        f"decoded as raw PCM → {len(pcm)} samples @ {sample_rate}Hz "
        f"(~{len(pcm) / sample_rate:.1f}s)"
    )
    return pcm, sample_rate
def _is_transient_error(exc: Exception) -> bool:
    err_str = str(exc).lower()
    type_name = type(exc).__name__.lower()
    if any(kw in err_str for kw in _TRANSIENT_KEYWORDS):
        return True
    if any(kw in type_name for kw in ("timeout", "connection")):
        return True
    return False


@dataclass
class SpeechOutput:
    """Generated speech audio."""
    audio_bytes: bytes
    pcm_data: np.ndarray
    sample_rate: int
    duration_seconds: float
    latency_ms: float


class RasaTTSClient:
    """
    Synthesises speech with style adaptation.

    Args:
        config: Application config.
        pool:   Scoped key pool. If omitted, a standalone pool is created.
    """

    VOICE_STYLE_MAP = {
        "amused":           "cheerful and warm, with a light laugh",
        "surprised":        "genuinely surprised and delighted",
        "curious_head_tilt":"inquisitive and thoughtful",
        "empathetic":       "gentle, caring, and understanding",
        "excited":          "enthusiastic and energetic",
        "confused":         "slightly puzzled but friendly",
        "waving":           "bright and welcoming",
        "farewell":         "warm and affectionate",
        "happy":            "joyful and beaming with positivity",
        "sad":              "soft, gentle, compassionate",
        "sleepy":           "slow, drowsy, cozy",
        "love":             "warm, affectionate, adoring",
        "angry":            "firm but controlled, slightly intense",
    }

    AGE_ADAPTATION = {
        "child":    "Speak Persian in a warm, playful, slightly higher energy tone "
                    "with simple words, like a friendly cartoon character.",
        "teenager": "Speak Persian in a relaxed, cool tone. Not condescending.",
        "adult":    "Speak Persian naturally, articulately, with warmth.",
        "elderly":  "Speak Persian clearly, at a measured pace, with warmth and respect.",
    }

    def __init__(self, config, pool: APIKeyPool | None = None):
        self.cfg = config.llm
        # Live reference to the prompt config so voice-tone edits made from the
        # Control Center apply on the next utterance with no restart.
        self.prompts = getattr(config, "prompts", None)

        if pool is not None:
            self.pool = pool
        else:
            from .key_pool import KeyRegistry
            registry = KeyRegistry(config.llm)
            self.pool = registry.create_pool(scope="tts", max_retries=0)

        logger.info(
            f"TTS client initialized: model={self.cfg.tts_model}, "
            f"keys={self.pool.key_count}, scope={self.pool.scope}"
        )

    def _tts_tone(self) -> str:
        """The configured base voice-tone / delivery instruction, falling back
        to the default if the field is missing or cleared to whitespace."""
        text = getattr(self.prompts, "tts_tone", "") if self.prompts else ""
        return text.strip() if isinstance(text, str) and text.strip() else TTS_TONE_INSTRUCTION

    def _build_style_prompt(
        self,
        avatar_state: str,
        age_group: str = "unknown",
        mood: str = "neutral",
        style_instructions: str | None = None,
    ) -> str:
        # The base persona / language / register instruction is editable live
        # from the Control Center → Prompts page (config.prompts.tts_tone).
        parts = [self._tts_tone()]

        # A caller-supplied delivery instruction (e.g. the filler generator)
        # takes precedence over the canned avatar_state tone, so the caller has
        # full control of the emotional register while keeping the persona,
        # language, and age lines intact.
        if style_instructions:
            parts.append(style_instructions.strip())
        else:
            style_hint = self.VOICE_STYLE_MAP.get(avatar_state)
            if style_hint:
                parts.append(f"Current emotional tone: {style_hint}.")

        age_hint = self.AGE_ADAPTATION.get(age_group)
        if age_hint:
            parts.append(age_hint)

        return " ".join(parts)

    def synthesize(
        self,
        text: str,
        voice: str = "coral",
        avatar_state: str = "speaking",
        age_group: str = "unknown",
        mood: str = "neutral",
        style_instructions: str | None = None,
    ) -> SpeechOutput:
        """Convert text to speech with style cues.

        If `style_instructions` is given, it overrides the avatar_state-derived
        emotional tone (the persona, Persian-only, and age-adaptation lines are
        still applied). Used by the filler generator to bake clips in رَسا's
        normal warm register rather than any single strong emotion.
        """
        t0 = time.perf_counter()

        style_prompt = self._build_style_prompt(
            avatar_state, age_group, mood, style_instructions
        )
        max_retries = self.pool.retry_budget
        last_exception: Exception | None = None

        for attempt in range(max_retries):
            client, key_state = self.pool.get_client()

            try:
                model = self.cfg.tts_model
                speed = float(getattr(self.cfg, "tts_speed", 1.0) or 1.0)
                # Classic tts-1 / tts-1-hd honour the server-side `speed` param
                # (pitch-preserving → shorter, smaller audio) but REJECT
                # `instructions`. gpt-4o-mini-tts and the gemini TTS models are the
                # opposite: they take `instructions` for tone steering but ignore
                # `speed`, so those get sped up locally after decode.
                classic = str(model).startswith("tts-1")
                # response_format opus: the decoder sniffs the actual bytes anyway,
                # so this is robust even if a proxy returns WAV/PCM instead.
                params = dict(model=model, voice=voice, input=text,
                              response_format="opus")
                if classic:
                    if abs(speed - 1.0) > 1e-3:
                        params["speed"] = max(0.25, min(4.0, speed))
                else:
                    params["instructions"] = style_prompt
                response = client.audio.speech.create(**params)

                audio_bytes = response.content
                latency_ms = (time.perf_counter() - t0) * 1000
                self.pool.report_success(key_state)

                # Proxies vary: Ogg/Opus, WAV, or raw headerless PCM. Sniff it.
                pcm_data, sample_rate = _decode_tts_audio(
                    audio_bytes, GEMINI_TTS_SAMPLE_RATE
                )
                # Speed up locally ONLY when the server didn't already (non-classic
                # models ignore `speed`) — avoids double-speeding tts-1.
                if not classic:
                    pcm_data = _time_stretch(pcm_data, sample_rate, speed)
                duration = len(pcm_data) / sample_rate

                logger.info(
                    f"TTS generated (key#{key_state.index}): {duration:.1f}s audio, "
                    f"latency={latency_ms:.0f}ms, state={avatar_state}"
                )

                return SpeechOutput(
                    audio_bytes=audio_bytes,
                    pcm_data=pcm_data,
                    sample_rate=sample_rate,
                    duration_seconds=round(duration, 2),
                    latency_ms=latency_ms,
                )

            except Exception as e:
                last_exception = e
                err_str = str(e).lower()

                if "429" in err_str or "rate" in err_str or "quota" in err_str:
                    self.pool.report_rate_limit(key_state, exception=e)
                    logger.warning(
                        f"TTS key #{key_state.index} rate-limited [tts], "
                        f"retrying (attempt {attempt+1}/{max_retries})"
                    )
                    continue

                if _is_transient_error(e):
                    self.pool.report_error(key_state)
                    logger.warning(
                        f"TTS key #{key_state.index} transient error "
                        f"({type(e).__name__}), retrying "
                        f"(attempt {attempt+1}/{max_retries}): {e}"
                    )
                    continue

                self.pool.report_error(key_state)
                latency_ms = (time.perf_counter() - t0) * 1000
                logger.error(
                    f"TTS failed permanently "
                    f"(key#{key_state.index}, {latency_ms:.0f}ms): {e}"
                )
                raise

        raise RuntimeError(
            f"TTS failed: all {max_retries} keys exhausted [tts] "
            f"(last: {last_exception})"
        )

    @staticmethod
    def play_audio(pcm_data: np.ndarray, sample_rate: int):
        # One continuous buffer → inherently gapless. (Per-chunk streaming was
        # removed: it underran/choppy whenever a chunk's synth outlasted the prior
        # chunk's playback.)
        import sounddevice as sd
        sd.play(pcm_data, samplerate=sample_rate)
        sd.wait()
