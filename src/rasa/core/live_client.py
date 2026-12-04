"""
Gemini Live API client (Google AI Studio) — ``gemini-3.1-flash-live-preview``.

Replaces the per-turn STT + LLM + TTS triad (faster-whisper / gpt-4o-mini /
gpt-4o-mini-tts, routed through the AvalAI proxy) with a SINGLE bidirectional
audio-to-audio Live session. The captured utterance PCM is streamed to the
model, which natively transcribes it, reasons over the injected scene/identity
context, *speaks* the Persian reply, and returns the structured turn metadata
(identity decision, dossier_update, db_actions, photo_intent, avatar_state) via a
``report_turn`` tool call. One low-latency round-trip instead of three.

  Audio in : 16 kHz mono 16-bit PCM little-endian — exactly what AudioCapture
             produces, so no re-encoding on the hot path.
  Audio out: 24 kHz mono 16-bit PCM — the Live API's native output rate.

The structured side-channel is parsed with the SAME ``parse_turn_response`` the
remote/offline text paths use, so everything downstream of the orchestrator (the
identity/dossier/lead machinery) is byte-for-byte identical to before.

PRIVACY NOTE: unlike the legacy ("api") and offline ("local") paths — which
transcribe on-device and upload only text — the Live backend uploads the raw
utterance audio to Google. That is the deliberate trade-off for the lowest-latency
native-audio turn; it is gated behind ``llm.use_live`` and a Google AI Studio key.
"""

import asyncio
import json
import logging
import time
from typing import Dict, List, Optional, Tuple

import numpy as np

from .llm_client import TurnResponse, parse_turn_response, _FALLBACK_TEXT
from ..prompts import (
    UNIFIED_TURN_SYSTEM_PROMPT,
    LIVE_TURN_SYSTEM_ADDENDUM,
    LIVE_TTS_SYSTEM_PROMPT,
)

logger = logging.getLogger("rasa.live")

# Live API fixed sample rates (see module docstring).
LIVE_INPUT_RATE = 16_000
LIVE_OUTPUT_RATE = 24_000

# Turn-completion grace. When the model issues the report_turn tool call it
# reliably streams its audio + transcript + the call, but then does NOT emit
# turn_complete — so once content has started we also treat a silent gap as
# end-of-turn. Replies stream continuously (~100ms between chunks), so a multi-
# second gap unambiguously means the turn is over. We wait LONGER while we still
# lack the report_turn metadata (so a model that speaks first, then reports, isn't
# cut off mid-structured-output) and only a short flush once we have it — which,
# with the "call report_turn first" instruction, is the common, low-latency case.
# (turn_complete, when the API does send it, still ends the turn instantly.)
_IDLE_GRACE_S = 1.2
_IDLE_GRACE_NO_META_S = 3.5

# The live-translate model is CONTINUOUS — after translating a bounded utterance it
# keeps streaming silence rather than ending the turn, runs a few seconds behind the
# speaker, and pauses mid-sentence (sometimes for >3s) to gather context. So we keep
# collecting until it has had the input's duration PLUS a lead window to work, then
# stop once the translated transcript has been quiet for the tail — all bounded by a
# hard cap so a stuck session can't run on. (Tunable; values are seconds.)
_TRANSLATE_TAIL_S = 2.0        # quiet gap (after the lead window) that ends a turn
_TRANSLATE_MIN_LEAD_S = 2.5    # min extra time beyond input length before we may stop
_TRANSLATE_MAX_LEAD_S = 9.0    # max extra time beyond input length (hard cap)
_TRANSLATE_FEED_CHUNK_S = 0.2  # paced input chunk size (real-time feed to the model)

_ERROR_TEXT = "اوه! یه لحظه مدارهام قاطی شد، دوباره بگو."

# Transient/quota/auth signatures worth rotating the key for (vs. a hard bug).
_ROTATE_KEYWORDS = ("429", "rate", "quota", "resource_exhausted", "exhausted",
                    "401", "403", "permission", "unauthenticated", "api key",
                    "api_key", "invalid key", "timeout", "timed out", "unavailable",
                    "503", "500", "deadline")

# The model's structured side-channel: one tool, called once per turn, carrying
# the exact JSON the text paths already emit. Declared with a single string field
# so we can reuse parse_turn_response (with its salvage path) verbatim.
_REPORT_TURN_DECL = {
    "name": "report_turn",
    "description": (
        "Report the structured metadata for THIS turn. You MUST call this exactly "
        "once every turn, IN ADDITION to speaking your reply aloud. The spoken "
        "audio is your reply to the visitor; this function carries the machine-only "
        "bookkeeping. Never read this JSON, the field names, or any db_action aloud."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "metadata": {
                "type": "string",
                "description": (
                    "A single-line, minified JSON object (no markdown fences) with "
                    "these fields: user_speech_text (what the visitor just said, "
                    "transcribed in PERSIAN), avatar_state (one of the allowed "
                    "states), avatar_intensity (0..1), active_speaker_track (int), "
                    "is_new_conversation (bool), identity {decision, candidate_label, "
                    "confidence, is_new_person}, dossier_update {} (Persian values), "
                    "memory_note (Persian), db_actions [] (machine actions), and "
                    "photo_intent {take_photo, save_to}. Do NOT put your spoken reply "
                    "text in here — that is delivered as audio."
                ),
            },
        },
        "required": ["metadata"],
    },
}


class RasaLiveClient:
    """Audio-to-audio turn + text-to-speech over the Gemini Live API.

    Two entry points, both ``async`` (call them directly from the orchestrator's
    event loop — they are network I/O, not CPU work, so no executor is needed):

      * ``run_turn(...)``   — the full conversational turn: utterance audio in →
        ``(TurnResponse, reply_pcm, sample_rate)``. Replaces RemoteSTT + the LLM +
        TTS for the main loop.
      * ``synthesize(text)`` — text in → ``(reply_pcm, sample_rate)``. Replaces
        the TTS client for app-authored lines (proactive greetings/welcomes,
        error prompts), so every spoken word uses the one Gemini voice.
    """

    # The Live API's fixed reply sample rate — exposed so callers can size a
    # streaming player before the first chunk (and thus before run_turn returns).
    OUTPUT_RATE = LIVE_OUTPUT_RATE

    def __init__(self, config):
        self.config = config
        self.cfg = config.llm
        self.prompts = getattr(config, "prompts", None)
        self.model = getattr(self.cfg, "live_model", "gemini-3.1-flash-live-preview")
        self.voice = getattr(self.cfg, "live_voice", "Charon") or "Charon"
        self.language = getattr(self.cfg, "live_language", "fa-IR") or "fa-IR"

        self._keys: List[str] = list(getattr(self.cfg, "google_api_keys", []) or [])
        if not self._keys:
            raise ValueError(
                "No Google AI Studio API key configured. Set GOOGLE_API_KEY "
                "(or GOOGLE_API_KEY_1, GOOGLE_API_KEY_2, …) to use the Gemini "
                "Live backend. The legacy AvalAI keys do NOT work with the Live API."
            )

        self._timeout_s = float(getattr(self.cfg, "live_timeout_s", 30.0) or 30.0)
        self._genai = None
        self._types = None
        self._clients: Dict[int, object] = {}
        self._key_idx = 0
        self._ensure_sdk()
        logger.info("Live client ready: model=%s voice=%s google_keys=%d",
                    self.model, self.voice, len(self._keys))

    # SDK / client plumbing
    def _ensure_sdk(self):
        """Import google-genai lazily so the dependency is only required when the
        Live backend is actually selected, with a clear install hint if missing."""
        if self._genai is not None:
            return
        try:
            from google import genai
            from google.genai import types
        except ImportError as e:  # pragma: no cover - environment-dependent
            raise ImportError(
                "google-genai is not installed — the Gemini Live backend is "
                "unavailable. Install it with: pip install google-genai"
            ) from e
        self._genai = genai
        self._types = types

    def _get_client(self) -> Tuple[object, int]:
        """The current key's cached genai.Client (drain-first; one client per key)."""
        idx = self._key_idx % len(self._keys)
        if idx not in self._clients:
            self._clients[idx] = self._genai.Client(api_key=self._keys[idx])
        return self._clients[idx], idx

    def _rotate_after_failure(self, idx: int):
        """Advance to the next key so the retry uses a different credential."""
        self._key_idx = (idx + 1) % len(self._keys)

    @property
    def _retry_budget(self) -> int:
        return max(1, len(self._keys))

    @staticmethod
    def _should_rotate(exc: Exception) -> bool:
        s = f"{type(exc).__name__} {exc}".lower()
        return any(k in s for k in _ROTATE_KEYWORDS)

    def _prompt(self, attr: str, default: str) -> str:
        """Live persona text, honouring a Control-Center edit to the base prompt."""
        text = getattr(self.prompts, attr, "") if self.prompts else ""
        return text.strip() if isinstance(text, str) and text.strip() else default

    # config builders
    def _turn_config(self) -> dict:
        """LiveConnectConfig for a conversational turn: audio out, both
        transcriptions on, the chosen voice, and the report_turn tool."""
        base = self._prompt("system_prompt", UNIFIED_TURN_SYSTEM_PROMPT)
        sys_text = f"{base}\n\n{LIVE_TURN_SYSTEM_ADDENDUM}"
        return {
            "response_modalities": ["AUDIO"],
            "system_instruction": sys_text,
            # A moderate temperature keeps replies focused; high values make the
            # audio model ramble and sometimes repeat its whole greeting (a doubled
            # reply). Honours the configured llm.temperature, capped for the kiosk.
            "temperature": min(0.7, float(getattr(self.cfg, "temperature", 0.7) or 0.7)),
            "speech_config": {
                "language_code": self.language,
                "voice_config": {"prebuilt_voice_config": {"voice_name": self.voice}},
            },
            # Empty dict = enable; gives us the native ASR transcript (input) and a
            # transcript of the spoken reply (output) for captions + the archive.
            # NOTE: the input transcript is a fallback only — it mis-detects the
            # language, so the authoritative "what the visitor said" comes from the
            # model via report_turn.user_speech_text (see _build_response).
            "input_audio_transcription": {},
            "output_audio_transcription": {},
            # Disable the model's own VAD: the app already segmented the utterance,
            # so we frame it explicitly with activity_start/activity_end. (With
            # automatic VAD on, a clean pre-recorded clip can fail to trip the
            # end-of-speech detector, so the turn never completes and the receive
            # loop hangs — exactly what manual framing avoids.)
            "realtime_input_config": {
                "automatic_activity_detection": {"disabled": True}
            },
            "tools": [{"function_declarations": [_REPORT_TURN_DECL]}],
        }

    def _tts_config(self) -> dict:
        """LiveConnectConfig for plain text-to-speech (app-authored lines)."""
        return {
            "response_modalities": ["AUDIO"],
            "system_instruction": LIVE_TTS_SYSTEM_PROMPT,
            "speech_config": {
                "language_code": self.language,
                "voice_config": {"prebuilt_voice_config": {"voice_name": self.voice}},
            },
        }

    def _translate_config(self, target_language: str) -> dict:
        """LiveConnectConfig for the live-translate model: no persona, no tools, the
        source auto-detected and speech translated into ``target_language``
        (preserving the speaker's intonation natively).

        Unlike the conversational turn this RELIES ON the model's own automatic VAD:
        manual activity framing leaves short clips untranslated (verified — short
        utterances come back empty), whereas automatic VAD detects the speech in the
        streamed audio. echo_target_language is always on, so speech already in the
        target language is passed straight through rather than dropped."""
        return {
            "response_modalities": ["AUDIO"],
            "input_audio_transcription": {},
            "output_audio_transcription": {},
            "translation_config": {
                "target_language_code": target_language,
                "echo_target_language": True,
            },
        }

    # public: full conversational turn
    async def run_turn(
        self,
        audio_pcm: np.ndarray,
        sample_rate: int,
        scene_text: str,
        conversation_history: List[dict],
        trimmed_summary: str = "",
        interlocutor_brief: str = "",
        candidate_labels: Optional[Dict[str, str]] = None,
        on_audio=None,
    ) -> Tuple[TurnResponse, np.ndarray, int]:
        """One identity-aware turn over the Live API.

        The utterance AUDIO is uploaded (the model transcribes natively); the
        locally-resolved scene/identity context is injected as text before it.

        ``on_audio``: if given, it is awaited with each int16 PCM chunk of the
        spoken reply AS IT ARRIVES (streaming playback) and the returned reply PCM
        is empty. Streaming is the fast path — the visitor hears the first words in
        ~2-4s instead of waiting for the whole reply to generate. If ``on_audio``
        is None the full reply is collected and returned instead.

        Returns ``(TurnResponse, reply_pcm_int16, output_sample_rate)``; on failure
        the reply is empty and the orchestrator speaks the fallback text itself.
        """
        types = self._types
        t0 = time.perf_counter()

        pcm = np.asarray(audio_pcm, dtype=np.int16)
        if sample_rate and sample_rate != LIVE_INPUT_RATE:
            pcm = self._resample_int16(pcm, sample_rate, LIVE_INPUT_RATE)
        audio_bytes = pcm.tobytes()

        # Everything textual (recent history + the volatile scene/identity context)
        # rides in as ONE realtime-text block alongside the audio. We deliberately
        # do NOT use send_client_content: mixing it with realtime activity input is
        # rejected by the Live API (1007 invalid argument).
        context_text = self._build_context(
            conversation_history, scene_text, trimmed_summary,
            interlocutor_brief, candidate_labels)

        last_exc: Optional[Exception] = None
        for _attempt in range(self._retry_budget):
            client, idx = self._get_client()
            try:
                in_text, out_text, meta_json, pcm_out, n_samples = await asyncio.wait_for(
                    self._run_turn_session(client, context_text, audio_bytes, on_audio),
                    timeout=self._timeout_s)
                latency = (time.perf_counter() - t0) * 1000.0
                resp = self._build_response(meta_json, in_text, out_text, latency)
                reply = (np.frombuffer(pcm_out, dtype=np.int16).copy()
                         if pcm_out else np.zeros(0, dtype=np.int16))
                logger.info("Live turn ok (key#%d, %.0fms): heard=%r said=%r audio=%.1fs%s",
                            idx, latency, (in_text or "")[:80], (out_text or "")[:80],
                            n_samples / LIVE_OUTPUT_RATE if n_samples else 0.0,
                            " streamed" if on_audio is not None else "")
                return resp, reply, LIVE_OUTPUT_RATE
            except asyncio.TimeoutError:
                last_exc = TimeoutError(f"Live turn exceeded {self._timeout_s:.0f}s")
                logger.error("Live run_turn timed out after %.0fs (key#%d).",
                             self._timeout_s, idx)
                break
            except Exception as e:
                last_exc = e
                if self._should_rotate(e) and len(self._keys) > 1:
                    logger.warning("Live turn key#%d failed (%s) — rotating key.", idx, e)
                    self._rotate_after_failure(idx)
                    continue
                logger.error("Live run_turn failed (key#%d): %s", idx, e, exc_info=True)
                break

        logger.error("Live run_turn gave up: %s", last_exc)
        resp = TurnResponse(response_text=_ERROR_TEXT, avatar_state="confused",
                            avatar_intensity=0.7, parse_ok=False, addressed=True,
                            latency_ms=(time.perf_counter() - t0) * 1000.0)
        return resp, np.zeros(0, dtype=np.int16), LIVE_OUTPUT_RATE

    async def _run_turn_session(self, client, context_text, audio_bytes, on_audio=None):
        """One Live connection for a conversational turn. The whole user turn — the
        textual context then the pre-segmented utterance audio — is sent as realtime
        input framed by explicit activity_start/activity_end (the model's own VAD is
        off), which deterministically completes the turn. Returns
        ``(heard_text, said_text, metadata_json, reply_audio_bytes, n_samples)``."""
        types = self._types
        async with client.aio.live.connect(
            model=self.model, config=self._turn_config()
        ) as session:
            await session.send_realtime_input(activity_start=types.ActivityStart())
            if context_text:
                await session.send_realtime_input(text=context_text)
            await session.send_realtime_input(
                audio=types.Blob(data=audio_bytes,
                                 mime_type=f"audio/pcm;rate={LIVE_INPUT_RATE}"))
            await session.send_realtime_input(activity_end=types.ActivityEnd())
            return await self._collect_turn(session, on_audio)

    # public: text-to-speech only
    async def synthesize(self, text: str, **_ignored) -> Tuple[np.ndarray, int]:
        """Speak ``text`` with the Live voice. Returns ``(pcm_int16, sample_rate)``;
        an empty array on failure (the caller degrades to silent/listening).

        ``**_ignored`` absorbs the avatar_state/age_group/mood kwargs the TTS client
        accepted, so call sites need no special-casing."""
        if not (text or "").strip():
            return np.zeros(0, dtype=np.int16), LIVE_OUTPUT_RATE
        t0 = time.perf_counter()
        turns = [{"role": "user", "parts": [{"text": text}]}]

        last_exc: Optional[Exception] = None
        for _attempt in range(self._retry_budget):
            client, idx = self._get_client()
            try:
                audio = await asyncio.wait_for(
                    self._run_tts_session(client, turns), timeout=self._timeout_s)
                pcm = (np.frombuffer(bytes(audio), dtype=np.int16).copy()
                       if audio else np.zeros(0, dtype=np.int16))
                logger.info("Live TTS ok (key#%d, %.0fms): %.1fs audio for %r",
                            idx, (time.perf_counter() - t0) * 1000.0,
                            len(pcm) / LIVE_OUTPUT_RATE if len(pcm) else 0.0, text[:60])
                return pcm, LIVE_OUTPUT_RATE
            except asyncio.TimeoutError:
                last_exc = TimeoutError(f"Live TTS exceeded {self._timeout_s:.0f}s")
                logger.error("Live synthesize timed out after %.0fs (key#%d).",
                             self._timeout_s, idx)
                break
            except Exception as e:
                last_exc = e
                if self._should_rotate(e) and len(self._keys) > 1:
                    self._rotate_after_failure(idx)
                    continue
                logger.error("Live synthesize failed (key#%d): %s", idx, e)
                break
        logger.error("Live synthesize gave up: %s", last_exc)
        return np.zeros(0, dtype=np.int16), LIVE_OUTPUT_RATE

    async def _run_tts_session(self, client, turns) -> bytearray:
        """One Live connection for text-to-speech: send the text as a complete
        client turn and drain the spoken audio until turn_complete."""
        async with client.aio.live.connect(
            model=self.model, config=self._tts_config()
        ) as session:
            await session.send_client_content(turns=turns, turn_complete=True)
            audio = bytearray()
            async for response in session.receive():
                sc = getattr(response, "server_content", None)
                if not sc:
                    continue
                audio.extend(self._audio_bytes(sc))
                if getattr(sc, "turn_complete", False):
                    break
            return audio

    # public: live speech translation
    async def translate_turn(
        self,
        audio_pcm: np.ndarray,
        sample_rate: int,
        target_language: str,
        source_language: str = "auto",
        on_audio=None,
    ) -> Tuple[str, str, int]:
        """Translate ONE spoken utterance with gemini-3.5-live-translate-preview.

        Audio in (source language auto-detected) → translated audio out, in
        ``target_language``. Streams the translated audio to ``on_audio`` as it
        arrives, exactly like run_turn. ``source_language`` is informational only
        (the model detects it). Returns ``(heard_text, translated_text, n_samples)``
        — empty/0 on failure.
        """
        types = self._types
        t0 = time.perf_counter()
        pcm = np.asarray(audio_pcm, dtype=np.int16)
        if sample_rate and sample_rate != LIVE_INPUT_RATE:
            pcm = self._resample_int16(pcm, sample_rate, LIVE_INPUT_RATE)
        audio_bytes = pcm.tobytes()
        input_dur = len(pcm) / float(LIVE_INPUT_RATE)
        model = getattr(self.config.translator, "model",
                        "gemini-3.5-live-translate-preview")
        config = self._translate_config(target_language)
        # The model runs behind the speaker, so allow the whole input + lead window.
        budget = max(self._timeout_s, input_dur + _TRANSLATE_MAX_LEAD_S + 3.0)

        last_exc: Optional[Exception] = None
        for _attempt in range(self._retry_budget):
            client, idx = self._get_client()
            try:
                heard, translated, n = await asyncio.wait_for(
                    self._run_translate_session(client, model, config, audio_bytes,
                                                input_dur, on_audio),
                    timeout=budget)
                logger.info("Live translate ok (key#%d, %.0fms): heard=%r → [%s] %r (%.1fs)",
                            idx, (time.perf_counter() - t0) * 1000.0, (heard or "")[:60],
                            target_language, (translated or "")[:60],
                            n / LIVE_OUTPUT_RATE if n else 0.0)
                return heard, translated, n
            except asyncio.TimeoutError:
                last_exc = TimeoutError(f"Live translate exceeded {self._timeout_s:.0f}s")
                logger.error("Live translate timed out after %.0fs (key#%d).",
                             self._timeout_s, idx)
                break
            except Exception as e:
                last_exc = e
                if self._should_rotate(e) and len(self._keys) > 1:
                    self._rotate_after_failure(idx)
                    continue
                logger.error("Live translate failed (key#%d): %s", idx, e, exc_info=True)
                break
        logger.error("Live translate gave up: %s", last_exc)
        return "", "", 0

    async def _run_translate_session(self, client, model, config, audio_bytes,
                                     input_duration, on_audio):
        """One Live connection for a translation turn.

        The utterance is fed at REAL-TIME pace (not as one blob): this model is a
        continuous interpreter and only translates cleanly when it "hears" the audio
        like live speech — dumped all at once it flushes a fragment and stalls. We
        rely on the model's OWN automatic VAD to detect the speech (manual activity
        framing leaves short clips untranslated), and close the input with
        audio_stream_end. The feeder runs CONCURRENTLY with the collector, so the
        translation streams back (a couple of seconds behind) while we are still
        sending."""
        types = self._types
        pcm = np.frombuffer(audio_bytes, dtype=np.int16)
        step = max(1, int(LIVE_INPUT_RATE * _TRANSLATE_FEED_CHUNK_S))

        async with client.aio.live.connect(model=model, config=config) as session:

            async def _feed():
                for i in range(0, len(pcm), step):
                    await session.send_realtime_input(audio=types.Blob(
                        data=pcm[i:i + step].tobytes(),
                        mime_type=f"audio/pcm;rate={LIVE_INPUT_RATE}"))
                    await asyncio.sleep(_TRANSLATE_FEED_CHUNK_S)
                await session.send_realtime_input(audio_stream_end=True)

            feeder = asyncio.create_task(_feed())
            try:
                return await self._collect_translate(session, input_duration, on_audio)
            finally:
                feeder.cancel()
                try:
                    await feeder
                except (asyncio.CancelledError, Exception):
                    pass

    async def _collect_translate(self, session, input_duration: float,
                                 on_audio=None) -> Tuple[str, str, int]:
        """Collect ONE translation from the continuous live-translate model: stream
        the translated audio and gather the source (input) + translated (output)
        transcripts. Returns ``(heard_text, translated_text, n_samples)``.

        The model never sends turn_complete, keeps streaming silence afterwards, and
        deliberately runs a few seconds behind — pausing mid-sentence for context.
        So a plain quiet-tail cuts it off. We instead keep collecting until the model
        has had at least ``input_duration + _TRANSLATE_MIN_LEAD_S`` to work (covering
        its early pauses), THEN stop once the translated transcript has been quiet for
        ``_TRANSLATE_TAIL_S`` — bounded by ``input_duration + _TRANSLATE_MAX_LEAD_S``
        so a stuck session can't run on."""
        in_parts: List[str] = []
        out_parts: List[str] = []
        n_samples = 0
        last_text: Optional[float] = None
        start_t = time.monotonic()
        min_active = input_duration + _TRANSLATE_MIN_LEAD_S
        max_active = input_duration + _TRANSLATE_MAX_LEAD_S

        while True:
            now = time.monotonic()
            elapsed = now - start_t
            if elapsed > max_active:
                break  # hard cap on how far behind the speaker we'll wait
            # Stop once the translation has settled — but only after giving the model
            # its full lead time, so a long mid-sentence pause isn't mistaken for the
            # end.
            if (last_text is not None and elapsed > min_active
                    and (now - last_text) > _TRANSLATE_TAIL_S):
                break
            try:
                response = await asyncio.wait_for(
                    session.receive().__anext__(), timeout=max(3.0, _TRANSLATE_TAIL_S + 1.0))
            except (asyncio.TimeoutError, StopAsyncIteration):
                if elapsed > min_active:
                    break  # genuinely quiet after the lead window → done
                continue

            sc = getattr(response, "server_content", None)
            if not sc:
                continue
            it = getattr(sc, "input_transcription", None)
            if it and getattr(it, "text", None):
                in_parts.append(it.text)
            ot = getattr(sc, "output_transcription", None)
            if ot and getattr(ot, "text", None):
                out_parts.append(ot.text); last_text = time.monotonic()
            chunk = self._audio_bytes(sc)
            if chunk:
                n_samples += len(chunk) // 2
                if on_audio is not None:
                    try:
                        await on_audio(np.frombuffer(chunk, dtype=np.int16).copy())
                    except Exception as e:
                        logger.warning("on_audio sink failed (non-fatal): %s", e)
            if getattr(sc, "turn_complete", False):
                break

        return "".join(in_parts).strip(), "".join(out_parts).strip(), n_samples

    # public: CONTINUOUS live translation (constantly listen + translate + play)
    async def translate_stream(self, frame_queue, on_audio, target_language,
                               stop_event, on_caption=None):
        """Persistent live-translate session: stream the raw mic continuously to the
        model and play the translated audio AS IT ARRIVES, until ``stop_event`` is
        set. The model listens non-stop and translates a couple of seconds behind —
        no turn segmentation, no waiting for the speaker to finish.

          frame_queue : a queue.Queue of int16 mic frames (16 kHz mono), filled by
                        AudioCapture's raw sink.
          on_audio    : sync callback(np.int16 chunk) — plays the translated audio.
          stop_event  : asyncio.Event; set it to end the session.
          on_caption  : optional sync callback(text) — the running translation text.
        """
        types = self._types
        model = getattr(self.config.translator, "model",
                        "gemini-3.5-live-translate-preview")
        config = self._translate_config(target_language)
        client, idx = self._get_client()
        loop = asyncio.get_event_loop()
        logger.info("Continuous translate session open (key#%d → [%s])", idx, target_language)

        async with client.aio.live.connect(model=model, config=config) as session:
            async def _send():
                # Drain whatever mic audio has accumulated and forward it (the mic is
                # already real-time, so no artificial pacing). Tiny sleep when idle.
                sent = 0
                t_log = loop.time()
                while not stop_event.is_set():
                    # Direct (non-blocking) drain — queue.Queue is thread-safe and
                    # get_nowait never blocks, so no executor is needed (and the
                    # executor is busy with vision/recognition, which would starve it).
                    frames = self._drain_frames(frame_queue)
                    if frames:
                        arr = np.concatenate(frames).astype(np.int16)
                        sent += len(arr)
                        await session.send_realtime_input(audio=types.Blob(
                            data=arr.tobytes(), mime_type=f"audio/pcm;rate={LIVE_INPUT_RATE}"))
                    else:
                        await asyncio.sleep(0.04)
                    if loop.time() - t_log > 3.0:
                        logger.info("translate: mic→model %.1fs sent so far", sent / LIVE_INPUT_RATE)
                        t_log = loop.time()

            async def _recv():
                got = 0
                while not stop_event.is_set():
                    try:
                        response = await asyncio.wait_for(
                            session.receive().__anext__(), timeout=1.0)
                    except (asyncio.TimeoutError, StopAsyncIteration):
                        continue
                    sc = getattr(response, "server_content", None)
                    if not sc:
                        continue
                    chunk = self._audio_bytes(sc)
                    if chunk:
                        got += len(chunk) // 2
                        if on_audio is not None:
                            try:
                                on_audio(np.frombuffer(chunk, dtype=np.int16).copy())
                            except Exception as e:
                                logger.warning("translate on_audio failed: %s", e)
                    it = getattr(sc, "input_transcription", None)
                    if it and getattr(it, "text", None):
                        logger.info("translate: heard %r", it.text)
                    ot = getattr(sc, "output_transcription", None)
                    if ot and getattr(ot, "text", None):
                        logger.info("translate → %r (played %.1fs)", ot.text, got / LIVE_OUTPUT_RATE)
                        if on_caption is not None:
                            try:
                                on_caption(ot.text)
                            except Exception:
                                pass

            sender = asyncio.create_task(_send())
            receiver = asyncio.create_task(_recv())
            try:
                await stop_event.wait()
            finally:
                for t in (sender, receiver):
                    t.cancel()
                    try:
                        await t
                    except (asyncio.CancelledError, Exception):
                        pass
                try:
                    await session.send_realtime_input(audio_stream_end=True)
                except Exception:
                    pass
        logger.info("Continuous translate session closed (key#%d)", idx)

    @staticmethod
    def _drain_frames(q):
        """Pop all currently-queued mic frames (non-blocking)."""
        frames = []
        try:
            while True:
                frames.append(q.get_nowait())
        except Exception:
            pass
        return frames

    # receive-loop helpers
    async def _collect_turn(self, session, on_audio=None) -> Tuple[str, str, Optional[str], bytes, int]:
        """Consume one model turn: the input/output transcripts, the spoken audio,
        and the report_turn metadata. Returns
        ``(heard_text, said_text, metadata_json, reply_audio_bytes, n_samples)``.

        If ``on_audio`` is given, each PCM chunk is awaited out to it AS IT ARRIVES
        (streaming) and ``reply_audio_bytes`` stays empty; otherwise the reply is
        accumulated and returned. ``n_samples`` (int16 count) is tracked either way.

        Read message-by-message so termination survives the Live API's tool-call
        quirk (a turn that calls report_turn streams its audio + the call but never
        emits turn_complete). We stop on EITHER an explicit turn_complete OR a short
        idle gap once content has started, and allow a long first-message wait while
        the model thinks before it speaks."""
        types = self._types
        in_parts: List[str] = []
        out_parts: List[str] = []
        meta_json: Optional[str] = None
        audio = bytearray()
        n_samples = 0
        started = False
        # Give the first token most of the budget; once streaming, a silent gap
        # ends the turn — longer while metadata is still outstanding. All stay under
        # the caller's overall wait_for cap.
        first_timeout = max(8.0, self._timeout_s - _IDLE_GRACE_NO_META_S - 1.0)

        while True:
            if not started:
                wait = first_timeout
            elif meta_json is None:
                wait = _IDLE_GRACE_NO_META_S   # still owe a report_turn → wait for it
            else:
                wait = _IDLE_GRACE_S           # have it → just flush trailing audio
            try:
                # A fresh receive() generator each call drains the SAME underlying
                # message queue, so a per-message timeout can't strand a half-read
                # async generator (the throwaway one is cancelled cleanly).
                response = await asyncio.wait_for(
                    session.receive().__anext__(), timeout=wait)
            except (asyncio.TimeoutError, StopAsyncIteration):
                break  # idle gap after content (or stream end) → turn is over

            # Structured side-channel (the report_turn tool call).
            tool_call = getattr(response, "tool_call", None)
            if tool_call and getattr(tool_call, "function_calls", None):
                started = True
                responses = []
                for fc in tool_call.function_calls:
                    if getattr(fc, "name", "") == "report_turn":
                        parsed = self._extract_meta(getattr(fc, "args", None))
                        if parsed:
                            meta_json = parsed
                    responses.append(types.FunctionResponse(
                        id=getattr(fc, "id", None), name=getattr(fc, "name", ""),
                        response={"result": "ok"}))
                try:
                    await session.send_tool_response(function_responses=responses)
                except Exception as e:
                    logger.debug("send_tool_response failed (non-fatal): %s", e)

            sc = getattr(response, "server_content", None)
            if not sc:
                continue
            it = getattr(sc, "input_transcription", None)
            if it and getattr(it, "text", None):
                in_parts.append(it.text); started = True
            ot = getattr(sc, "output_transcription", None)
            if ot and getattr(ot, "text", None):
                out_parts.append(ot.text); started = True
            chunk = self._audio_bytes(sc)
            if chunk:
                started = True
                n_samples += len(chunk) // 2
                if on_audio is not None:
                    # Stream straight to playback; never buffer the whole reply.
                    try:
                        await on_audio(np.frombuffer(chunk, dtype=np.int16).copy())
                    except Exception as e:
                        logger.warning("on_audio sink failed (non-fatal): %s", e)
                else:
                    audio.extend(chunk)
            if getattr(sc, "turn_complete", False):
                break

        return ("".join(in_parts).strip(), "".join(out_parts).strip(),
                meta_json, bytes(audio), n_samples)

    @staticmethod
    def _audio_bytes(server_content) -> bytes:
        """All inline PCM in this server_content's model_turn, concatenated."""
        model_turn = getattr(server_content, "model_turn", None)
        if not model_turn or not getattr(model_turn, "parts", None):
            return b""
        out = bytearray()
        for part in model_turn.parts:
            inline = getattr(part, "inline_data", None)
            if inline is not None and getattr(inline, "data", None):
                out.extend(inline.data)
        return bytes(out)

    # response assembly
    def _build_response(self, meta_json: Optional[str], heard: str, said: str,
                        latency_ms: float) -> TurnResponse:
        """Fold the tool metadata + transcripts into a TurnResponse identical in
        shape to the text paths. The spoken transcript is authoritative for what
        was said/heard; the tool JSON supplies everything else."""
        if meta_json:
            resp = parse_turn_response(meta_json, latency_ms)
        else:
            # The model spoke but skipped report_turn: degrade gracefully — the
            # reply still plays, just with no identity/dossier writes this turn.
            logger.warning("Live turn: no report_turn metadata — using defaults.")
            resp = TurnResponse(response_text="", avatar_state="speaking",
                                latency_ms=latency_ms, parse_ok=bool(said),
                                addressed=True)
        # What the visitor said: trust the model's own Persian transcript
        # (report_turn.user_speech_text) over the raw input transcription, which
        # auto-detects the language and mislabels Persian as French/Korean/etc. The
        # raw transcript is only a fallback when the model didn't report one.
        if not (resp.user_speech_text or "").strip() and heard:
            resp.user_speech_text = heard
        # The spoken reply transcript is the truth for what رابو said (the model
        # generated it, so its language is correct) — caption + archive.
        resp.response_text = said or resp.response_text or _FALLBACK_TEXT
        return resp

    @staticmethod
    def _extract_meta(args) -> Optional[str]:
        """Normalise the report_turn args into a JSON string for
        ``parse_turn_response``. Accepts a ``{"metadata": "<json>"}`` wrapper, a
        bare JSON string, or the structured fields passed directly as the dict."""
        if args is None:
            return None
        if isinstance(args, str):
            return args.strip() or None
        if isinstance(args, dict):
            inner = args.get("metadata")
            if isinstance(inner, str) and inner.strip():
                return inner
            if isinstance(inner, dict):
                try:
                    return json.dumps(inner, ensure_ascii=False)
                except (TypeError, ValueError):
                    return None
            # The model populated the fields directly instead of nesting them.
            try:
                return json.dumps(args, ensure_ascii=False)
            except (TypeError, ValueError):
                return None
        return None

    # context assembly (mirrors RasaLLMClient.send_turn's text framing)
    @staticmethod
    def _format_history(history: List[dict]) -> str:
        """Render the recent ``{role, content}`` turns as a compact Persian
        transcript. Live mode carries history as realtime TEXT rather than native
        turns, because mixing send_client_content with realtime activity input is
        rejected by the API (1007 invalid argument)."""
        lines: List[str] = []
        for m in history or []:
            if not isinstance(m, dict):
                continue
            who = "رابو" if m.get("role") == "assistant" else "کاربر"
            content = m.get("content")
            if isinstance(content, str):
                text = content
            elif isinstance(content, list):
                # Defensive: flatten any multimodal text parts (offline path shape).
                text = " ".join(p.get("text", "") for p in content
                                if isinstance(p, dict) and p.get("text"))
            else:
                text = str(content or "")
            text = text.strip()
            if text:
                lines.append(f"{who}: {text}")
        return "\n".join(lines)

    def _build_context(self, conversation_history: List[dict], scene_text: str,
                       trimmed_summary: str, interlocutor_brief: str,
                       candidate_labels: Optional[Dict[str, str]]) -> str:
        """The per-turn text block sent (as realtime text) just before the audio:
        long-term memory, recent conversation, the local scene/identity state, and
        the candidate roster — the same material RasaLLMClient.send_turn frames,
        minus the STT transcript (the model hears the audio directly)."""
        parts: List[str] = []
        if trimmed_summary:
            parts.append(f"[حافظه — نوبت‌های قدیمی]\n{trimmed_summary}")
        history_text = self._format_history(conversation_history)
        if history_text:
            parts.append(f"[تاریخچه‌ی گفتگوی اخیر]\n{history_text}")
        parts.append(scene_text)
        if interlocutor_brief:
            parts.append(
                f"مخاطب قبلی این گفتگو: {interlocutor_brief} "
                f"(اگر همین فرد است، identity.candidate_label را \"SELF\" بگذارید).")
        if candidate_labels:
            names = "، ".join(f"{lbl}={pid}" for lbl, pid in candidate_labels.items())
            parts.append(
                f"نامزدهای احتمالی برای تطبیق هویت: {names}. اگر از روی گفتگو مطمئن شدی "
                f"گوینده یکی از آن‌هاست، حرف خانه را در candidate_label بگذار، وگرنه ناشناس در نظر بگیر.")
        else:
            parts.append("نامزدی برای تطبیق داده نشده؛ اگر مخاطب قبلی نیست، ناشناس در نظر بگیر.")
        parts.append(
            "اکنون به پیام صوتی کاربر گوش بده و فقط یک پاسخ کوتاه با صدای گرم فارسی بده "
            "(سلام و معرفی را تکرار نکن و پاسخ را دوبار نگو)، و در همین نوبت تابع "
            "report_turn را یک‌بار با اطلاعات ساختاری فراخوانی کن.")
        return "\n".join(parts)

    @staticmethod
    def _resample_int16(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
        """Cheap linear resample to the Live input rate (utterances are short, so
        linear quality is ample). AudioCapture already runs at 16 kHz, so this is
        a safety net for a reconfigured mic rather than a hot path."""
        if src_sr == dst_sr or audio.size == 0:
            return audio
        n_dst = int(round(len(audio) * dst_sr / float(src_sr)))
        if n_dst <= 0:
            return audio
        x_old = np.linspace(0.0, 1.0, num=len(audio), endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=n_dst, endpoint=False)
        out = np.interp(x_new, x_old, audio.astype(np.float32))
        return out.astype(np.int16)
