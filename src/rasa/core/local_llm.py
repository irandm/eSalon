"""
Local (offline) LLM client — Gemma via Ollama.

Drop-in counterpart to ``RasaLLMClient.send_turn`` for offline mode. The remote
path ships audio+image to a multimodal endpoint that transcribes and replies in
one call; offline we can't feed audio to a local Gemma, so the orchestrator
transcribes first (``core.stt.WhisperSTT``) and hands us the TEXT plus the camera
frame. We talk to Ollama's OpenAI-compatible endpoint, honour the exact same
system prompt + JSON reply contract, and parse it with the shared
``parse_turn_response`` so everything downstream is identical to the API path.

To keep a 4B model fast on a laptop we send only the single primary frame — not
the multi-frame montage or the candidate contact-sheet. Identity is still
resolved by the local biometric engine and injected as text (interlocutor brief
+ recognition hint), exactly as in API mode.
"""

import logging
import time
from typing import List, Optional

from .llm_client import TurnResponse, parse_turn_response, RasaLLMClient
from ..prompts import UNIFIED_TURN_SYSTEM_PROMPT

logger = logging.getLogger("rasa.local_llm")


class LocalLLMClient:
    def __init__(self, config):
        self.config = config
        self.cfg = config.llm
        self.prompts = getattr(config, "prompts", None)
        self._client = None
        self._client_url = None

    def _prompt(self, attr: str, default: str) -> str:
        text = getattr(self.prompts, attr, "") if self.prompts else ""
        return text.strip() if isinstance(text, str) and text.strip() else default

    def _get_client(self):
        """Build (and cache) the OpenAI client pointed at Ollama. Rebuilt if the
        base URL changes live from the Control Center."""
        url = self.cfg.local_base_url
        if self._client is None or self._client_url != url:
            from openai import OpenAI
            self._client = OpenAI(base_url=url,
                                  api_key=self.cfg.local_api_key or "ollama")
            self._client_url = url
            logger.info("Local LLM client ready: url=%s model=%s",
                        url, self.cfg.local_model)
        return self._client

    def send_turn(
        self,
        user_text: str,
        frame_b64: Optional[str],
        scene_text: str,
        conversation_history: List[dict],
        trimmed_summary: str = "",
        interlocutor_brief: str = "",
    ) -> TurnResponse:
        """Run one offline turn. ``user_text`` is the local STT transcript."""
        sys_prompt = self._prompt("system_prompt", UNIFIED_TURN_SYSTEM_PROMPT)
        messages: List[dict] = [{"role": "system", "content": sys_prompt}]
        if trimmed_summary:
            messages.append({"role": "system",
                             "content": f"[حافظه — نوبت‌های قدیمی]\n{trimmed_summary}"})
        messages.extend(conversation_history)

        content: List[dict] = []
        if frame_b64:
            content.append({"type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{frame_b64}"}})

        ctx = [scene_text]
        if interlocutor_brief:
            ctx.append(f"مخاطب قبلی این گفتگو: {interlocutor_brief} "
                       f"(اگر همین فرد است، identity.candidate_label را \"SELF\" بگذارید).")
        # The transcript is given as text (no audio in offline mode). Tell the
        # model to treat it as the spoken utterance and echo it in user_speech_text.
        spoken = (user_text or "").strip() or "[inaudible]"
        ctx.append(f"متن گفته‌ی کاربر (از تبدیل گفتار به نوشتار): «{spoken}». "
                   f"این همان چیزی است که کاربر گفت؛ آن را در user_speech_text بازتاب بده "
                   f"و بر اساس آن پاسخ بده.")
        content.append({"type": "text", "text": "\n".join(ctx)})
        messages.append({"role": "user", "content": content})

        t0 = time.perf_counter()
        try:
            client = self._get_client()
            comp = client.chat.completions.create(
                model=self.cfg.local_model,
                messages=messages,
                max_tokens=self.cfg.max_tokens,
                temperature=self.cfg.temperature,
                response_format={"type": "json_object"},
            )
            latency = (time.perf_counter() - t0) * 1000
            raw = RasaLLMClient._extract_text(comp.choices[0].message.content)
        except Exception as e:
            logger.error("Local LLM turn failed: %s", e)
            return TurnResponse(
                response_text=self._error_caption(e),
                user_speech_text=spoken,
                avatar_state="confused", avatar_intensity=0.7,
                parse_ok=False, addressed=True)

        logger.info("──────── RAW LOCAL MODEL JSON ────────\n%s\n──────────────────────────────",
                    raw)
        resp = parse_turn_response(raw, latency)
        # The STT transcript is authoritative for what was said.
        if not resp.user_speech_text and spoken != "[inaudible]":
            resp.user_speech_text = spoken
        return resp

    @staticmethod
    def _error_caption(exc: Exception) -> str:
        """A Persian, on-screen-friendly message for a local-backend failure."""
        s = str(exc).lower()
        if any(k in s for k in ("connection", "refused", "connect", "max retries")):
            return ("حالت آفلاین در دسترس نیست: به Ollama وصل نشدم. "
                    "مطمئن شو «ollama serve» در حال اجراست.")
        return "اوه! مدل محلی پاسخ نداد، دوباره بگو."
