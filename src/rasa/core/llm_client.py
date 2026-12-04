"""
Multimodal LLM client with structured output parsing.

Adds the unified, identity-aware turn:

  ``send_turn(audio, frame, montage, scene_text, interlocutor_brief,
              candidate_montage, candidate_labels, history, summary)``

which carries audio + a live frame (or utterance montage) + scene state + the
recognition material in ONE call and returns a ``TurnResponse`` covering the
transcript, identity decision, new-conversation judgment, reply, profile/dossier
updates, whitelisted db_actions, and photo intent.

The legacy ``send`` / ``send_visual`` / ``send_idle_roast`` are retained so the
previous code paths and the dashboard keep importing cleanly.
"""

import json
import re
import logging
import time
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any

from .key_pool import APIKeyPool
from ..prompts import (
    UNIFIED_TURN_SYSTEM_PROMPT,
    RASA_SYSTEM_PROMPT,
    IDLE_ROAST_SYSTEM_PROMPT,
)

logger = logging.getLogger("rasa.llm")

_FALLBACK_TEXT = "ببخشید، یه لحظه صبر کنید تا افکارم رو جمع کنم!"

_TRANSIENT_KEYWORDS = ("timeout", "timed out", "connection", "reset",
                       "500", "502", "503", "504")


def _is_transient_error(exc: Exception) -> bool:
    s = str(exc).lower()
    t = type(exc).__name__.lower()
    return (any(k in s for k in _TRANSIENT_KEYWORDS)
            or any(k in t for k in ("timeout", "connection")))


def _as_int(v: Any) -> Optional[int]:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def strip_to_json(raw_text: str) -> str:
    """Peel markdown fences / surrounding prose so a model that ignores the
    'no code fences' instruction still parses as JSON instead of falling into
    the lossy salvage path (which drops dossier_update / db_actions)."""
    if not raw_text:
        return raw_text
    s = raw_text.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s).strip()
    if not s.startswith("{"):
        i, j = s.find("{"), s.rfind("}")
        if i != -1 and j > i:
            s = s[i:j + 1]
    return s


def salvage_turn(raw_text: str) -> Optional[dict]:
    """Best-effort field extraction from a non-JSON / truncated model reply."""
    out: dict = {}
    for key in ("user_speech_text", "response_text", "thinking_text",
                "memory_note", "appearance_signature"):
        m = re.search(rf'"{key}"\s*:\s*"((?:[^"\\]|\\.)*)"', raw_text)
        if m:
            out[key] = m.group(1)
    m = re.search(r'"avatar_state"\s*:\s*"(\w+)"', raw_text)
    if m:
        out["avatar_state"] = m.group(1)
    m = re.search(r'"addressed"\s*:\s*(true|false)', raw_text, re.I)
    if m:
        out["addressed"] = m.group(1).lower() == "true"
    m = re.search(r'"is_new_conversation"\s*:\s*(true|false)', raw_text, re.I)
    if m:
        out["is_new_conversation"] = m.group(1).lower() == "true"
    ident = {}
    m = re.search(r'"decision"\s*:\s*"(\w+)"', raw_text)
    if m:
        ident["decision"] = m.group(1)
    m = re.search(r'"candidate_label"\s*:\s*"(\w+)"', raw_text)
    if m:
        ident["candidate_label"] = m.group(1)
    m = re.search(r'"confidence"\s*:\s*([\d.]+)', raw_text)
    if m:
        ident["confidence"] = float(m.group(1))
    if ident:
        out["identity"] = ident
    return out or None


def parse_turn_response(raw_text: str, latency_ms: float) -> "TurnResponse":
    """Parse a unified-turn model reply (JSON, fenced JSON, or salvageable prose)
    into a ``TurnResponse``. Shared by the remote API client and the local
    (Ollama) client so both honour the exact same reply contract."""
    data = None
    try:
        data = json.loads(strip_to_json(raw_text))
        if isinstance(data, list):
            data = next((d for d in data if isinstance(d, dict)), {})
    except (json.JSONDecodeError, TypeError):
        data = salvage_turn(raw_text)

    if not data:
        return TurnResponse(response_text=_FALLBACK_TEXT, avatar_state="thinking",
                            latency_ms=latency_ms, parse_ok=False, addressed=True)

    profile = data.get("profile_update", data.get("user_profile", {})) or {}
    identity = data.get("identity", {}) or {}
    photo = data.get("photo_intent", {}) or {}
    return TurnResponse(
        response_text=data.get("response_text", _FALLBACK_TEXT),
        user_speech_text=data.get("user_speech_text", ""),
        thinking_text=data.get("thinking_text", ""),
        avatar_state=data.get("avatar_state", "speaking"),
        avatar_intensity=float(data.get("avatar_intensity", 0.7) or 0.7),
        user_profile={
            "estimated_age_group": profile.get("estimated_age_group", "unknown"),
            "estimated_gender": profile.get("estimated_gender", "unknown"),
            "detected_mood": profile.get("detected_mood", "neutral"),
            "confidence": float(profile.get("confidence", 0.0) or 0.0),
        },
        addressed=bool(data.get("addressed", True)),
        active_speaker_track=_as_int(data.get("active_speaker_track")),
        is_new_conversation=bool(data.get("is_new_conversation", False)),
        identity={
            "decision": identity.get("decision", "unsure"),
            "candidate_label": identity.get("candidate_label", ""),
            "person_ref": identity.get("person_ref", ""),
            "confidence": float(identity.get("confidence", 0.0) or 0.0),
            "is_new_person": bool(identity.get("is_new_person", False)),
            "reason": identity.get("reason", ""),
        },
        dossier_update=data.get("dossier_update", {}) or {},
        memory_note=data.get("memory_note", "") or "",
        appearance_signature=data.get("appearance_signature", "") or "",
        db_actions=data.get("db_actions", []) or [],
        photo_intent={"take_photo": bool(photo.get("take_photo", False)),
                      "save_to": photo.get("save_to", "ephemeral")},
        raw_json=data, latency_ms=latency_ms, parse_ok=True,
        visual_intent=bool(photo.get("take_photo", False)),
    )


@dataclass
class LLMResponse:
    response_text: str
    user_speech_text: str = ""
    thinking_text: str = ""
    avatar_state: str = "idle"
    avatar_intensity: float = 0.5
    user_profile: dict = field(default_factory=dict)
    raw_json: dict = field(default_factory=dict)
    latency_ms: float = 0.0
    parse_ok: bool = True
    salvaged: bool = False
    visual_intent: bool = False


@dataclass
class TurnResponse(LLMResponse):
    """Unified identity-aware turn result (extends LLMResponse)."""
    addressed: bool = True
    active_speaker_track: Optional[int] = None
    is_new_conversation: bool = False
    identity: dict = field(default_factory=dict)        # decision/candidate/confidence/...
    dossier_update: dict = field(default_factory=dict)
    memory_note: str = ""
    appearance_signature: str = ""
    db_actions: list = field(default_factory=list)
    photo_intent: dict = field(default_factory=dict)


@dataclass
class IdleRoastResponse:
    roast_text: str
    thinking_text: str = ""
    avatar_state: str = "amused"
    avatar_intensity: float = 0.8
    latency_ms: float = 0.0
    parse_ok: bool = True


class RasaLLMClient:
    def __init__(self, config, pool: APIKeyPool | None = None):
        self.cfg = config.llm
        self.prompts = getattr(config, "prompts", None)
        if pool is not None:
            self.pool = pool
        else:
            from .key_pool import KeyRegistry
            self.pool = KeyRegistry(config.llm).create_pool(scope="llm", max_retries=2)
        logger.info("LLM client ready: model=%s keys=%d", self.cfg.model, self.pool.key_count)

    def _prompt(self, attr: str, default: str) -> str:
        text = getattr(self.prompts, attr, "") if self.prompts else ""
        return text.strip() if isinstance(text, str) and text.strip() else default

    # shared completion helper
    def _complete(self, messages, max_tokens=None, temperature=None):
        """One pooled, retried JSON completion. Returns (raw_text, latency_ms)
        or raises the last exception after exhausting keys."""
        max_tokens = max_tokens or self.cfg.max_tokens
        temperature = self.cfg.temperature if temperature is None else temperature
        last_exc = None
        for attempt in range(self.pool.retry_budget):
            client, ks = self.pool.get_client()
            t0 = time.perf_counter()
            try:
                params = dict(
                    model=self.cfg.model, messages=messages,
                    max_tokens=max_tokens, temperature=temperature,
                    response_format={"type": "json_object"},
                )
                effort = getattr(self.cfg, "reasoning_effort", "") or ""
                if effort:
                    params["reasoning_effort"] = effort
                comp = client.chat.completions.create(**params)
                latency = (time.perf_counter() - t0) * 1000
                self.pool.report_success(ks)
                return self._extract_text(comp.choices[0].message.content), latency
            except Exception as e:
                last_exc = e
                s = str(e).lower()
                if "429" in s or "rate" in s or "quota" in s:
                    self.pool.report_rate_limit(ks, exception=e)
                    continue
                if _is_transient_error(e):
                    self.pool.report_error(ks)
                    continue
                self.pool.report_error(ks)
                raise
        raise last_exc if last_exc else RuntimeError("no keys")

    # UNIFIED TURN
    def send_turn(
        self,
        user_text: str,
        scene_text: str,
        conversation_history: List[dict],
        trimmed_summary: str = "",
        interlocutor_brief: str = "",
        candidate_labels: Optional[Dict[str, str]] = None,
    ) -> TurnResponse:
        """One identity-aware turn, sent as TEXT ONLY. The utterance is transcribed
        on-device (faster-whisper) and passed as ``user_text``; identity, the
        active speaker, and demographics are resolved locally and handed over via
        ``scene_text``. No audio and no image are uploaded."""
        sys_prompt = self._prompt("system_prompt", UNIFIED_TURN_SYSTEM_PROMPT)
        messages: List[dict] = [{"role": "system", "content": sys_prompt}]
        if trimmed_summary:
            messages.append({"role": "system",
                             "content": f"[حافظه — نوبت‌های قدیمی]\n{trimmed_summary}"})
        messages.extend(conversation_history)

        # Textual scene + recognition context (no pixels, no audio).
        ctx = [scene_text]
        if interlocutor_brief:
            ctx.append(f"مخاطب قبلی این گفتگو: {interlocutor_brief} "
                       f"(اگر همین فرد است، identity.candidate_label را \"SELF\" بگذارید).")
        if candidate_labels:
            names = "، ".join(f"{lbl}={pid}" for lbl, pid in candidate_labels.items())
            ctx.append(f"نامزدهای احتمالی برای تطبیق هویت: {names}. "
                       f"اگر از روی گفتگو مطمئن شدی گوینده یکی از آن‌هاست، حرف خانه را در "
                       f"candidate_label بگذار، وگرنه ناشناس در نظر بگیر.")
        else:
            ctx.append("نامزدی برای تطبیق داده نشده؛ اگر مخاطب قبلی نیست، ناشناس در نظر بگیر.")
        # The utterance arrives as a local STT transcript (no audio is sent).
        spoken = (user_text or "").strip() or "[inaudible]"
        ctx.append(f"متن گفته‌ی کاربر (از تبدیل گفتار به نوشتار محلی): «{spoken}». "
                   f"این همان چیزی است که کاربر گفت؛ آن را در user_speech_text بازتاب بده "
                   f"و بر اساس آن پاسخ بده.")
        messages.append({"role": "user", "content": "\n".join(ctx)})

        try:
            raw, latency = self._complete(messages)
        except Exception as e:
            logger.error("send_turn failed: %s", e)
            return TurnResponse(response_text="اوه! یه لحظه مدارهام قاطی شد، دوباره بگو.",
                                avatar_state="confused", avatar_intensity=0.7,
                                parse_ok=False, addressed=True)
        logger.info("──────── RAW MODEL JSON ────────\n%s\n────────────────────────────────", raw)
        resp = self._parse_turn(raw, latency)
        # The STT transcript is authoritative for what was said.
        if not resp.user_speech_text and spoken != "[inaudible]":
            resp.user_speech_text = spoken
        return resp

    # Thin instance wrappers around the shared module-level parsers, kept so the
    # remote and local clients (and any external callers) share one contract.
    def _parse_turn(self, raw_text: str, latency_ms: float) -> TurnResponse:
        return parse_turn_response(raw_text, latency_ms)

    @staticmethod
    def _strip_to_json(raw_text: str) -> str:
        return strip_to_json(raw_text)

    @staticmethod
    def _salvage_turn(raw_text: str) -> Optional[dict]:
        return salvage_turn(raw_text)

    # idle engagement remark (text-only: no frame uploaded)
    def send_idle_roast(self, name_hint: str = "", scene_text: str = "") -> IdleRoastResponse:
        prompt = self._prompt("idle_engagement_prompt", IDLE_ROAST_SYSTEM_PROMPT)
        extra = f" نام این فرد: {name_hint}." if name_hint else ""
        user_text = "یه نفر ساکت جلوی دوربین ایستاده و به تو نگاه می‌کند. یه جمله‌ی گرم و کوتاه بگو." + extra
        if scene_text:
            user_text = f"{scene_text}\n{user_text}"
        messages = [{"role": "system", "content": prompt},
                    {"role": "user", "content": user_text}]
        try:
            raw, latency = self._complete(messages, max_tokens=512, temperature=0.95)
        except Exception as e:
            logger.error("idle roast failed: %s", e)
            return IdleRoastResponse(roast_text="هی! نمی‌خوای بیای حرف بزنیم؟",
                                     parse_ok=False)
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                data = next((d for d in data if isinstance(d, dict)), {})
            return IdleRoastResponse(
                roast_text=data.get("roast_text", "هی تو! بیا حرف بزنیم!"),
                thinking_text=data.get("thinking_text", ""),
                avatar_state=data.get("avatar_state", "amused"),
                avatar_intensity=float(data.get("avatar_intensity", 0.8) or 0.8),
                latency_ms=latency, parse_ok=True)
        except (json.JSONDecodeError, TypeError):
            m = re.search(r'"roast_text"\s*:\s*"((?:[^"\\]|\\.)*)"', raw)
            return IdleRoastResponse(roast_text=m.group(1) if m else "بیا گپ بزنیم!",
                                     latency_ms=latency, parse_ok=False)

    @staticmethod
    def _extract_text(content) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for p in content:
                t = getattr(p, "text", None)
                if t is not None:
                    parts.append(t)
                elif isinstance(p, dict) and "text" in p:
                    parts.append(p["text"])
            if parts:
                return "".join(parts)
        return str(content)
