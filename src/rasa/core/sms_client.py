"""
Outbound SMS client — service-request notifications via the sms.ir gateway.

WHY THIS EXISTS
---------------
The hotel-style "service request" feature lets a guest holding a valid access
token submit a request that is (a) registered in the system and (b) forwarded as
a notification SMS to a destination number (reception / a department).

This client owns ONLY the provider call. It mirrors the project's other network
clients (``tts_client`` / ``llm_client``): heavy/optional deps import lazily, and
it **degrades gracefully** — when SMS is disabled or unconfigured, or the gateway
errors, it logs and returns a failure result rather than raising, so the caller
can still persist the request (status="failed") and never crash a web handler.

It deliberately uses the standard library (``urllib.request``) for the HTTP POST
so it adds no new dependency; ``requests`` is used only if already importable.

The API key and numbers are read from ``SMSConfig`` (which sources them from the
environment). Secrets are NEVER logged.
"""

from __future__ import annotations

import re
import json
import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger("rasa.sms")

# Persian/Arabic-Indic digits → ASCII, so numbers typed in Persian still send.
_DIGIT_MAP = {ord(c): str(i % 10) for i, c in enumerate(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩")}


def _normalize_digits(text: str) -> str:
    return (text or "").translate(_DIGIT_MAP)


def canonical_iran_mobile(raw: str) -> Optional[str]:
    """Reduce a raw mobile string to canonical ``09XXXXXXXXX`` or return None.

    Tolerates spaces/dashes/dots, Persian/Arabic numerals, and the ``+98`` /
    ``0098`` / bare ``9XXXXXXXXX`` forms. Kept local (a tiny copy of the analytics
    helper) so this module stays import-light and self-contained.
    """
    digits = re.sub(r"\D", "", _normalize_digits(raw or ""))
    if digits.startswith("0098"):
        digits = digits[4:]
    elif digits.startswith("98") and len(digits) == 12:
        digits = digits[2:]
    if digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits.startswith("9"):
        return "0" + digits
    return None


class RasaSMSClient:
    """Thin, dependency-light sms.ir ``likeToLike`` sender."""

    def __init__(self, config):
        # Accept either the full RasaConfig or an SMSConfig directly.
        self.cfg = getattr(config, "sms", config)

    # public API
    def send_sms(self, mobiles: List[str], text: str) -> Dict[str, Any]:
        """Send ``text`` to each number in ``mobiles`` (like-to-like).

        Returns ``{"ok": bool, "message_ids": [...], "error": str|None,
        "recipients": [...] }``. Never raises — failures are reported in the dict.
        """
        cfg = self.cfg
        if not getattr(cfg, "enabled", True):
            logger.info("SMS disabled by config — skipping send")
            return {"ok": False, "message_ids": [], "error": "sms_disabled",
                    "recipients": []}
        api_key = getattr(cfg, "api_key", "") or ""
        if not api_key:
            logger.warning("No SMSIR_API_KEY configured — cannot send SMS")
            return {"ok": False, "message_ids": [], "error": "no_api_key",
                    "recipients": []}

        # Canonicalise + dedupe recipients; drop anything invalid.
        recipients: List[str] = []
        for m in (mobiles or []):
            c = canonical_iran_mobile(m)
            if c and c not in recipients:
                recipients.append(c)
        if not recipients:
            logger.warning("SMS send aborted — no valid recipient numbers")
            return {"ok": False, "message_ids": [], "error": "no_valid_recipients",
                    "recipients": []}

        body = (text or "").strip()
        max_chars = int(getattr(cfg, "max_text_chars", 480) or 480)
        if len(body) > max_chars:
            body = body[:max_chars]
        if not body:
            return {"ok": False, "message_ids": [], "error": "empty_text",
                    "recipients": recipients}

        payload = {
            "lineNumber": str(getattr(cfg, "line_number", "")),
            # like-to-like: messageTexts[i] → mobiles[i]
            "messageTexts": [body] * len(recipients),
            "mobiles": recipients,
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-API-KEY": api_key,
        }
        url = str(getattr(cfg, "api_url", "https://api.sms.ir/v1/send/likeToLike"))
        timeout = float(getattr(cfg, "timeout_s", 10.0) or 10.0)

        # Never log the key; the recipient count is enough to trace.
        logger.info("Sending SMS via %s (line=%s) to %d recipient(s)",
                    getattr(cfg, "provider", "sms.ir"),
                    payload["lineNumber"], len(recipients))

        try:
            result = self._post_json(url, payload, headers, timeout)
        except Exception as exc:                       # noqa: BLE001 — report, don't crash
            logger.warning("SMS send failed: %s", exc)
            return {"ok": False, "message_ids": [], "error": str(exc),
                    "recipients": recipients}

        # sms.ir returns {"status":1,"message":"...","data":{"messageIds":[...]}}
        ok = bool(result.get("status") in (1, "1", True)) or result.get("ok") is True
        data = result.get("data") or {}
        message_ids = data.get("messageIds") or data.get("messageId") or []
        if not isinstance(message_ids, list):
            message_ids = [message_ids]
        return {
            "ok": ok,
            "message_ids": message_ids,
            "error": None if ok else (result.get("message") or "send_failed"),
            "recipients": recipients,
        }

    # transport (stdlib; lazy ``requests`` if present)
    @staticmethod
    def _post_json(url: str, payload: dict, headers: dict, timeout: float) -> dict:
        try:
            import requests  # type: ignore
            resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
            try:
                return resp.json()
            except Exception:
                return {"status": resp.status_code, "message": resp.text[:300]}
        except ImportError:
            pass
        # Stdlib fallback — no third-party dependency required.
        import urllib.request
        import urllib.error
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace") if exc.fp else ""
            try:
                return json.loads(raw) if raw else {"status": exc.code, "message": str(exc)}
            except Exception:
                return {"status": exc.code, "message": (raw or str(exc))[:300]}
        try:
            return json.loads(raw)
        except Exception:
            return {"status": 0, "message": (raw or "")[:300]}
