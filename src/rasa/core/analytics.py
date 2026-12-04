"""
Executive market, pipeline & sentiment BI engine.

A read-only analytics layer that turns conversation transcripts (ArchiveStore)
and per-person profiles (IdentityStore) into the figures the dashboard consumes:
KPI cards with week-over-week deltas, a 7-day trend, a sentiment breakdown, a
service-interest breakdown, a HOT/WARM pipeline and Persian recommendations.

Stdlib-only and empty-safe (every public method returns well-formed empty
structures rather than raising), with a single lock guarding the scan + cache.

The report shape (also what index.html expects) is::

    {
      "generated_at": <epoch float>,
      "totals": {
        "conversations": int, "messages": int, "user_messages": int,
        "leads": int, "hot_leads": int, "warm_leads": int, "people": int
      },
      "deltas": {                                  # week-over-week, for KPI badges
        "conversations":  {"pct": int, "dir": "up|down|flat"},
        "user_messages":  {...}, "leads": {...}, "hot_leads": {...}
      },
      "trend_7d": [ {date:"YYYY-MM-DD", label:"MM/DD", dow:"Mon",
                     conversations:int, messages:int, user_messages:int}, ... ],
      "leads":  [ {name, person_id, phone, phones[], excerpt, conversation_id,
                   ts, intent:"HOT|WARM", intent_reason:str} , ... ],
      "topics": [ {topic, count, pct}, ... ],       # service-interest, sorted desc
      "moods":  [ {mood, count}, ... ],             # raw mood distribution
      "sentiment": [ {label, polarity, count, pct}, ... ],  # Positive/Neutral/Negative
      "recommendations": [ {title, body, tag, priority:"high|medium|low"}, ... ],
      "recent_activity": [ {date:"YYYY-MM-DD", count}, ... ]  # last 14 days
    }
"""

from __future__ import annotations

import os
import re
import json
import time
import sqlite3
import logging
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from . import db

logger = logging.getLogger("rasa.analytics")


#  Digit / text normalisation helpers
_PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
_ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_DIGIT_MAP = {ord(p): str(i) for i, p in enumerate(_PERSIAN_DIGITS)}
_DIGIT_MAP.update({ord(a): str(i) for i, a in enumerate(_ARABIC_DIGITS)})

_SEPARATORS = " \u200c\u200f\u202b\u202c-‐-‒–—_.()/\t"
_SEP_STRIP = {ord(c): None for c in _SEPARATORS}


def _normalize_digits(text: str) -> str:
    """Map Persian/Arabic numerals to ASCII without touching other characters."""
    return (text or "").translate(_DIGIT_MAP)


_LEAD_DEFAULT_REGEX = (
    r"(?<![\d])"
    r"(?:\+?98|0098|0)?"
    r"[\s\-\.\(\)]*"
    r"9"
    r"(?:[\s\-\.\(\)]*\d){9}"
    r"(?![\d])"
)


def canonical_iran_mobile(raw: str) -> Optional[str]:
    """Reduce a matched fragment to canonical ``09XXXXXXXXX`` or return None."""
    digits = _normalize_digits(raw).translate(_SEP_STRIP)
    digits = re.sub(r"\D", "", digits)
    if digits.startswith("0098"):
        digits = digits[4:]
    elif digits.startswith("98") and len(digits) == 12:
        digits = digits[2:]
    if digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits.startswith("9"):
        return "0" + digits
    return None


#  Service-interest taxonomy (doubles as the "Topics" breakdown).
#  Labels carry a stable English key (left of "/") that the recommendation
#  engine matches against, plus a Persian label for the dashboard.
_DEFAULT_TOPIC_KEYWORDS: Dict[str, List[str]] = {
    "AI & Training / هوش مصنوعی و آموزش": [
        "هوش مصنوعی", "هوش‌مصنوعی", "ai", "machine learning", "یادگیری ماشین",
        "دوره", "آموزش", "کارگاه", "workshop", "چت‌بات", "chatbot", "training",
    ],
    "Branding / برندینگ": [
        "برند", "برندینگ", "هویت بصری", "branding", "brand", "لوگو", "logo",
        "استراتژی برند", "rebrand",
    ],
    "Content / تولید محتوا": [
        "موشن", "موشن‌گرافیک", "motion", "ویدیو", "video", "تیزر", "teaser",
        "گرافیک", "graphic", "محتوا", "content", "تدوین", "عکاسی",
    ],
    "Marketing / بازاریابی": [
        "بازاریابی", "تبلیغات", "کمپین", "marketing", "advertising", "campaign",
        "دیجیتال مارکتینگ", "سئو", "seo", "شبکه‌های اجتماعی", "social",
    ],
    "Public Speaking / فن بیان": [
        "فن بیان", "سخنرانی", "مذاکره", "elocution", "public speaking",
        "negotiation", "ارتباط مؤثر", "presentation",
    ],
    "Events / رویداد": [
        "نمایشگاه", "سمینار", "رویداد", "event", "exhibition", "seminar",
        "غرفه", "همایش", "کنفرانس", "conference",
    ],
    "Pricing / قیمت": [
        "قیمت", "هزینه", "تعرفه", "price", "pricing", "cost", "quote",
        "تخفیف", "پلن", "package", "بودجه", "budget",
    ],
    "Support / پشتیبانی": [
        "پشتیبانی", "مشکل", "خطا", "support", "issue", "bug", "error",
        "help", "شکایت", "complaint", "نارضایتی",
    ],
    "Partnership / همکاری": [
        "همکاری", "شراکت", "partnership", "collaborate", "نمایندگی",
        "reseller", "تفاهم", "joint",
    ],
}

# Signals used to classify a person into the sales pipeline.
_PURCHASE_INTENT_KW: List[str] = [
    "خرید", "می‌خوام بخرم", "میخوام بخرم", "می‌خرم", "سفارش", "ثبت سفارش",
    "قرارداد", "پرداخت", "فاکتور", "نهایی کنیم", "ثبت‌نام", "ثبت نام", "رزرو",
    "buy", "purchase", "order", "checkout", "invoice", "contract", "sign up",
    "subscribe", "proceed",
]
_INTEREST_KW: List[str] = [
    "علاقه", "علاقه‌مند", "علاقه مند", "مایلم", "مایل", "اطلاعات", "مشاوره",
    "دمو", "نمونه کار", "نمونه‌کار", "قیمت", "تعرفه", "جلسه", "مشخصات",
    "امکانات", "چطور", "چگونه", "بیشتر بدونم", "interested", "info", "demo",
    "consultation", "pricing", "sample", "quote", "learn more", "tell me",
]

# Mood → sentiment polarity buckets.
_POSITIVE_MOODS = {
    "happy", "joy", "joyful", "positive", "satisfied", "excited", "interested",
    "curious", "pleased", "glad", "hopeful", "delighted", "enthusiastic",
}
_NEGATIVE_MOODS = {
    "sad", "angry", "frustrated", "negative", "confused", "tired", "bored",
    "annoyed", "disappointed", "upset", "anxious", "worried",
}


class AnalyticsEngine:
    """Scan the conversation + identity stores and produce a cached BI report."""

    def __init__(
        self,
        archive_store,
        identity_store=None,
        *,
        cache_path: Optional[str] = None,
        config: Optional[Any] = None,
    ):
        self.archive = archive_store
        self.identity = identity_store
        self.cfg = config

        self._cache_path = (
            cache_path
            or getattr(config, "cache_path", None)
            or self._default_cache_path()
        )
        # The report is a single derived document, cached in a one-row SQLite
        # key-value table rather than a JSON file. Accept a legacy ``*.json``
        # path and transparently use a sibling ``*.db`` for the database.
        if self._cache_path.endswith(".json"):
            self._cache_path = self._cache_path[:-5] + ".db"
        cache_dir = os.path.dirname(self._cache_path)
        if cache_dir:
            os.makedirs(cache_dir, exist_ok=True)
        self._conn = db.connect(self._cache_path)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT)"
        )
        self._conn.commit()

        pattern = getattr(config, "lead_phone_regex", None) or _LEAD_DEFAULT_REGEX
        try:
            self._lead_re = re.compile(pattern)
        except re.error as exc:
            logger.warning("Bad lead_phone_regex (%s); using default.", exc)
            self._lead_re = re.compile(_LEAD_DEFAULT_REGEX)

        self._topic_keywords: Dict[str, List[str]] = (
            getattr(config, "topic_keywords", None) or _DEFAULT_TOPIC_KEYWORDS
        )
        self._mood_paths: List[str] = (
            getattr(config, "mood_attribute_paths", None)
            or ["user_profile.detected_mood", "detected_mood", "mood"]
        )
        self._excerpt_chars: int = int(getattr(config, "excerpt_chars", 160) or 160)

        self._lock = threading.RLock()
        logger.info("AnalyticsEngine ready (cache=%s)", self._cache_path)

    # paths
    def _default_cache_path(self) -> str:
        base = ""
        for attr in ("_dir", "archive_dir", "dir"):
            base = getattr(self.archive, attr, "") or ""
            if base:
                break
        if base:
            return os.path.join(os.path.dirname(base) or base, "analytics_cache.db")
        return os.path.join(os.getcwd(), "analytics_cache.db")

    # public API
    def refresh(self) -> Dict[str, Any]:
        """Re-scan both stores, rebuild the report, persist it, and return it."""
        with self._lock:
            report = self._build_report()
            self._write_cache(report)
            logger.info(
                "Analytics refreshed: %d lead(s) [%d HOT / %d WARM], %d topic(s), "
                "%d conversation(s), %d recommendation(s)",
                report["totals"]["leads"],
                report["totals"]["hot_leads"],
                report["totals"]["warm_leads"],
                len(report["topics"]),
                report["totals"]["conversations"],
                len(report["recommendations"]),
            )
            return report

    def get_cached(self) -> Dict[str, Any]:
        """Return the cached report, building it once if no cache exists yet."""
        with self._lock:
            cached = self._read_cache()
            if cached is not None:
                return cached
        return self.refresh()

    def report(self) -> Dict[str, Any]:
        return self.get_cached()

    # cache I/O
    def _read_cache(self) -> Optional[Dict[str, Any]]:
        try:
            row = self._conn.execute(
                "SELECT value FROM kv WHERE key = 'report'"
            ).fetchone()
            if row is None:
                return None
            data = json.loads(row["value"])
            # Require the richer shape; an old cache (no "trend_7d") is treated as
            # stale so the first read rebuilds it with the new fields.
            if isinstance(data, dict) and "totals" in data and "trend_7d" in data:
                return data
        except (sqlite3.Error, TypeError, json.JSONDecodeError):
            pass
        return None

    def _write_cache(self, report: Dict[str, Any]) -> None:
        try:
            self._conn.execute(
                "INSERT OR REPLACE INTO kv (key, value) VALUES ('report', ?)",
                (json.dumps(report, ensure_ascii=False),),
            )
            self._conn.commit()
        except sqlite3.Error as exc:
            logger.warning("Could not persist analytics cache: %s", exc)

    # scanning
    def _iter_conversations(self) -> List[Dict[str, Any]]:
        try:
            it = self.archive.iter_conversations()
            return list(it) if it is not None else []
        except AttributeError:
            try:
                summaries = self.archive.list_conversations(limit=100000)
                out = []
                for s in summaries:
                    cv = self.archive.get_conversation(s.get("conversation_id", ""))
                    if cv:
                        out.append(cv)
                return out
            except Exception as exc:  # pragma: no cover - defensive
                logger.debug("conversation scan fallback failed: %s", exc)
                return []
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("conversation scan failed: %s", exc)
            return []

    def _iter_profiles(self) -> List[Dict[str, Any]]:
        if self.identity is None:
            return []
        try:
            it = self.identity.iter_profiles()
            return list(it) if it is not None else []
        except AttributeError:
            return []
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("profile scan failed: %s", exc)
            return []

    # report assembly
    def _build_report(self) -> Dict[str, Any]:
        convs = self._iter_conversations()
        profiles = self._iter_profiles()

        leads = self._build_leads(convs)
        topics = self._mine_topics(convs)
        moods = self._aggregate_moods(profiles)
        sentiment = self._sentiment_breakdown(moods)
        trend = self._trend(convs, days=7)
        activity = self._recent_activity(convs)
        deltas = self._deltas(convs, leads)

        total_messages = 0
        total_user_messages = 0
        for cv in convs:
            msgs = cv.get("messages", []) or []
            total_messages += len(msgs)
            total_user_messages += sum(1 for m in msgs if m.get("role") == "user")

        hot = sum(1 for ld in leads if ld.get("intent") == "HOT")
        warm = sum(1 for ld in leads if ld.get("intent") == "WARM")

        recommendations = self._recommendations(
            topics, sentiment, hot, warm,
            {"conversations": len(convs), "user_messages": total_user_messages},
            leads,
        )

        return {
            "generated_at": time.time(),
            "totals": {
                "conversations": len(convs),
                "messages": total_messages,
                "user_messages": total_user_messages,
                "leads": len(leads),
                "hot_leads": hot,
                "warm_leads": warm,
                "people": len(profiles),
            },
            "deltas": deltas,
            "trend_7d": trend,
            "leads": leads,
            "topics": topics,
            "moods": moods,
            "sentiment": sentiment,
            "recommendations": recommendations,
            "recent_activity": activity,
        }

    # timestamp helpers
    @staticmethod
    def _epoch(value: Any) -> float:
        """Best-effort epoch-seconds from an int/float/numeric-string. Handles
        millisecond timestamps and returns 0.0 when it cannot parse."""
        try:
            n = float(value)
        except (TypeError, ValueError):
            return 0.0
        if n > 1e12:          # milliseconds → seconds
            n /= 1000.0
        return n if n > 0 else 0.0

    def _conv_ts(self, cv: Dict[str, Any]) -> float:
        """Representative timestamp for a whole conversation (its first message,
        falling back to started_at / ended_at)."""
        msgs = cv.get("messages", []) or []
        ts_list = [self._epoch(m.get("ts")) for m in msgs]
        ts_list = [t for t in ts_list if t > 0]
        if ts_list:
            return min(ts_list)
        return self._epoch(cv.get("started_at")) or self._epoch(cv.get("ended_at"))

    # 7-day historical trend
    def _trend(self, convs: List[Dict[str, Any]], days: int = 7) -> List[Dict[str, Any]]:
        now = time.time()
        cutoff = now - days * 86400
        conv_by_day: Dict[str, int] = {}
        msg_by_day: Dict[str, int] = {}
        umsg_by_day: Dict[str, int] = {}

        def daykey(ts: float) -> str:
            return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")

        for cv in convs:
            cts = self._conv_ts(cv)
            if cts >= cutoff:
                conv_by_day[daykey(cts)] = conv_by_day.get(daykey(cts), 0) + 1
            for m in cv.get("messages", []) or []:
                ts = self._epoch(m.get("ts"))
                if ts < cutoff:
                    continue
                k = daykey(ts)
                msg_by_day[k] = msg_by_day.get(k, 0) + 1
                if m.get("role") == "user":
                    umsg_by_day[k] = umsg_by_day.get(k, 0) + 1

        out: List[Dict[str, Any]] = []
        for i in range(days - 1, -1, -1):
            d = datetime.fromtimestamp(now - i * 86400, tz=timezone.utc)
            key = d.strftime("%Y-%m-%d")
            out.append({
                "date": key,
                "label": d.strftime("%m/%d"),
                "dow": d.strftime("%a"),
                "conversations": conv_by_day.get(key, 0),
                "messages": msg_by_day.get(key, 0),
                "user_messages": umsg_by_day.get(key, 0),
            })
        return out

    # week-over-week deltas (KPI trend badges)
    def _deltas(
        self, convs: List[Dict[str, Any]], leads: List[Dict[str, Any]]
    ) -> Dict[str, Dict[str, Any]]:
        now = time.time()
        w1 = now - 7 * 86400          # this week  : [w1, now]
        w2 = now - 14 * 86400         # prev week  : [w2, w1)

        this = {"conversations": 0, "user_messages": 0, "leads": 0, "hot_leads": 0}
        prev = {"conversations": 0, "user_messages": 0, "leads": 0, "hot_leads": 0}

        for cv in convs:
            cts = self._conv_ts(cv)
            if cts >= w1:
                this["conversations"] += 1
            elif w2 <= cts < w1:
                prev["conversations"] += 1
            for m in cv.get("messages", []) or []:
                if m.get("role") != "user":
                    continue
                ts = self._epoch(m.get("ts"))
                if ts >= w1:
                    this["user_messages"] += 1
                elif w2 <= ts < w1:
                    prev["user_messages"] += 1

        for ld in leads:
            ts = self._epoch(ld.get("ts"))
            hot = ld.get("intent") == "HOT"
            if ts >= w1:
                this["leads"] += 1
                if hot:
                    this["hot_leads"] += 1
            elif w2 <= ts < w1:
                prev["leads"] += 1
                if hot:
                    prev["hot_leads"] += 1

        def pct(t: int, p: int) -> Dict[str, Any]:
            if p > 0:
                change = round((t - p) / p * 100)
            elif t > 0:
                change = 100
            else:
                change = 0
            direction = "up" if change > 0 else ("down" if change < 0 else "flat")
            return {"pct": change, "dir": direction}

        return {k: pct(this[k], prev[k]) for k in this}

    # sales pipeline (HOT / WARM lead classification)
    def _build_leads(self, convs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Aggregate each speaker into a single pipeline lead, then classify:

          * **HOT**  — shared an Iranian mobile number OR voiced explicit
            purchase intent (order/contract/sign-up …).
          * **WARM** — no contact yet, but showed strong interest in a service
            or asked questions.

        People who did neither are not leads and are skipped.
        """
        agg: Dict[str, Dict[str, Any]] = {}

        for cv in convs:
            pid = cv.get("person_id", "") or cv.get("conversation_id", "")
            if not pid:
                continue
            name = (cv.get("person_name") or "").strip() or "ناشناس / Unknown"
            cid = cv.get("conversation_id", "") or ""
            rec = agg.setdefault(pid, {
                "name": name,
                "person_id": cv.get("person_id", "") or "",
                "conversation_id": cid,
                "phones": set(),
                "ts": 0.0,
                "phone_excerpt": ("", 0.0),
                "intent_excerpt": ("", 0.0),
                "interest_excerpt": ("", 0.0),
                "purchase": False,
                "interest": False,
                "question": False,
            })
            if name != "ناشناس / Unknown":
                rec["name"] = name
            if cid and not rec["conversation_id"]:
                rec["conversation_id"] = cid

            for m in cv.get("messages", []) or []:
                if m.get("role") not in (None, "user"):
                    # Only mine the customer's own words for intent/contact.
                    if m.get("role") != "user":
                        continue
                text = m.get("text", "") or ""
                if not text:
                    continue
                ts = self._epoch(m.get("ts"))
                rec["ts"] = max(rec["ts"], ts)
                low = text.lower()

                # phones
                norm = _normalize_digits(text)
                for match in self._lead_re.finditer(norm):
                    phone = canonical_iran_mobile(match.group(0))
                    if phone:
                        rec["phones"].add(phone)
                        if ts >= rec["phone_excerpt"][1]:
                            rec["phone_excerpt"] = (text, ts)

                # purchase intent
                if any(k in low for k in _PURCHASE_INTENT_KW):
                    rec["purchase"] = True
                    if ts >= rec["intent_excerpt"][1]:
                        rec["intent_excerpt"] = (text, ts)

                # interest
                if any(k in low for k in _INTEREST_KW):
                    rec["interest"] = True
                    if ts >= rec["interest_excerpt"][1]:
                        rec["interest_excerpt"] = (text, ts)

                # asked a question
                if "؟" in text or "?" in text:
                    rec["question"] = True
                    if not rec["interest_excerpt"][0] or ts >= rec["interest_excerpt"][1]:
                        rec["interest_excerpt"] = (text, ts)

        leads: List[Dict[str, Any]] = []
        for rec in agg.values():
            phones = sorted(rec["phones"])
            has_phone = bool(phones)
            if has_phone or rec["purchase"]:
                intent = "HOT"
            elif rec["interest"] or rec["question"]:
                intent = "WARM"
            else:
                continue

            if has_phone:
                reason = "شماره تماس به اشتراک گذاشته شد"
                excerpt_src = rec["phone_excerpt"][0]
            elif rec["purchase"]:
                reason = "قصد خرید صریح"
                excerpt_src = rec["intent_excerpt"][0]
            elif rec["interest"]:
                reason = "علاقه‌مندی به خدمات"
                excerpt_src = rec["interest_excerpt"][0]
            else:
                reason = "پرسش درباره خدمات"
                excerpt_src = rec["interest_excerpt"][0]

            leads.append({
                "name": rec["name"],
                "person_id": rec["person_id"],
                "phone": phones[0] if phones else "",
                "phones": phones,
                "conversation_id": rec["conversation_id"],
                "excerpt": self._excerpt(excerpt_src),
                "ts": rec["ts"],
                "intent": intent,
                "intent_reason": reason,
            })

        # HOT first, then most-recent within each tier.
        leads.sort(key=lambda x: (x["intent"] != "HOT", -x.get("ts", 0)))
        return leads

    def _excerpt(self, text: str) -> str:
        text = " ".join((text or "").split())
        n = self._excerpt_chars
        return text if len(text) <= n else (text[: n - 1].rstrip() + "…")

    def _excerpt_short(self, text: str, n: int = 96) -> str:
        """A tight, quote-friendly excerpt of a customer's own words."""
        text = " ".join((text or "").split())
        return text if len(text) <= n else (text[: n - 1].rstrip() + "…")

    # service-interest mining (CUSTOMER VOICE ONLY)
    def _mine_topics(self, convs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Count service-interest topics **strictly from user messages**.

        Rasa's (assistant) replies are deliberately ignored: if the avatar
        pitches branding or quotes a price, that is *not* customer demand. Each
        topic also keeps the actual customer voices (name + verbatim excerpt)
        that triggered it, so recommendations can cite who asked for what.
        """
        counts: Dict[str, int] = {label: 0 for label in self._topic_keywords}
        voices: Dict[str, List[Dict[str, Any]]] = {label: [] for label in self._topic_keywords}
        lowered_kw = {
            label: [k.lower() for k in kws if k]
            for label, kws in self._topic_keywords.items()
        }
        for cv in convs:
            name = (cv.get("person_name") or "").strip() or "ناشناس / Unknown"
            pid = cv.get("person_id", "") or cv.get("conversation_id", "")
            for m in cv.get("messages", []) or []:
                if m.get("role") != "user":          # ← Voice of the Customer only
                    continue
                raw = m.get("text", "") or ""
                text = raw.lower()
                if not text:
                    continue
                ts = self._epoch(m.get("ts"))
                for label, kws in lowered_kw.items():
                    if any(k in text for k in kws):
                        counts[label] += 1
                        voices[label].append({
                            "name": name, "person_id": pid,
                            "excerpt": self._excerpt_short(raw), "ts": ts,
                        })
        total = sum(counts.values()) or 0
        topics = []
        for label, c in counts.items():
            vs = sorted(voices[label], key=lambda x: x["ts"], reverse=True)[:3]
            topics.append({
                "topic": label,
                "count": c,
                "pct": round(c / total * 100) if total else 0,
                "voices": vs,
            })
        topics.sort(key=lambda x: x["count"], reverse=True)
        return topics

    # mood aggregation
    def _aggregate_moods(self, profiles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        counts: Dict[str, int] = {}
        for p in profiles:
            attrs = p.get("attributes") or {}
            mood = self._resolve_mood(attrs)
            if not mood:
                continue
            mood = str(mood).strip().lower()
            if not mood:
                continue
            counts[mood] = counts.get(mood, 0) + 1
        moods = [{"mood": k, "count": v} for k, v in counts.items()]
        moods.sort(key=lambda x: x["count"], reverse=True)
        return moods

    def _resolve_mood(self, attributes: Dict[str, Any]) -> Optional[Any]:
        for path in self._mood_paths:
            cur: Any = attributes
            ok = True
            for part in path.split("."):
                if isinstance(cur, dict) and part in cur:
                    cur = cur[part]
                else:
                    ok = False
                    break
            if ok and cur not in (None, "", {}, []):
                return cur
        return None

    # sentiment polarity breakdown (Positive / Neutral / Negative)
    def _sentiment_breakdown(self, moods: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        pos = neu = neg = 0
        for m in moods:
            name = (m.get("mood") or "").lower()
            c = int(m.get("count") or 0)
            if name in _POSITIVE_MOODS:
                pos += c
            elif name in _NEGATIVE_MOODS:
                neg += c
            else:
                neu += c
        total = pos + neu + neg
        rows = [
            ("Positive / مثبت", "positive", pos),
            ("Neutral / خنثی", "neutral", neu),
            ("Negative / منفی", "negative", neg),
        ]
        return [
            {
                "label": label,
                "polarity": polarity,
                "count": count,
                "pct": round(count / total * 100) if total else 0,
            }
            for label, polarity, count in rows
        ]

    # AI strategic recommendations (Persian, rule-driven)
    def _recommendations(
        self,
        topics: List[Dict[str, Any]],
        sentiment: List[Dict[str, Any]],
        hot: int,
        warm: int,
        totals: Dict[str, int],
        leads: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Synthesise executive-grade Persian recommendations from the **Voice of
        the Customer**. Topic signals come only from user messages, and each
        recommendation, where possible, names the specific customer and quotes
        their actual words as ``evidence`` so the CEO sees the real demand."""

        def topic_of(fragment: str) -> Optional[Dict[str, Any]]:
            f = fragment.lower()
            for t in topics:
                if f in t["topic"].lower():
                    return t
            return None

        def count_of(fragment: str) -> int:
            t = topic_of(fragment)
            return int(t.get("count") or 0) if t else 0

        def voice_of(fragment: str) -> Optional[Dict[str, str]]:
            t = topic_of(fragment)
            if t and t.get("voices"):
                v = t["voices"][0]
                return {"name": v.get("name", ""), "person_id": v.get("person_id", ""),
                        "quote": v.get("excerpt", "")}
            return None

        def who(ev: Optional[Dict[str, str]], fallback: str) -> str:
            if ev and ev.get("name") and ev["name"] != "ناشناس / Unknown":
                return "«" + ev["name"] + "»"
            return fallback

        neg_pct = next((s["pct"] for s in sentiment if s["polarity"] == "negative"), 0)
        pos_pct = next((s["pct"] for s in sentiment if s["polarity"] == "positive"), 0)

        ai, branding, content, marketing = (
            count_of("AI"), count_of("Branding"), count_of("Content"), count_of("Marketing")
        )
        speaking, events, pricing, support, partnership = (
            count_of("Public Speaking"), count_of("Events"), count_of("Pricing"),
            count_of("Support"), count_of("Partnership")
        )
        hot_lead = next((l for l in leads if l.get("intent") == "HOT"), None)
        warm_lead = next((l for l in leads if l.get("intent") == "WARM"), None)

        cands: List[Tuple[int, Dict[str, Any]]] = []

        if ai > 0:
            ev = voice_of("AI")
            cands.append((100 + ai, {
                "title": "موج تقاضای هوش مصنوعی و آموزش",
                "body": (
                    f"{who(ev, 'چند کاربر')} صراحتاً درباره دوره/خدمات هوش مصنوعی و آموزش "
                    "پرس‌وجو کرد؛ پیشنهاد می‌شود کمپین ویژه‌ای برای دوره‌های سازمانی هوش "
                    "مصنوعی در هاب نوآوری یاسوج لانچ شود و یک پکیج «کارگاه + مشاوره» معرفی گردد."
                ),
                "tag": "آموزش / هوش مصنوعی", "priority": "high", "evidence": ev,
            }))
        if hot > 0:
            ev = ({"name": hot_lead.get("name", ""), "person_id": hot_lead.get("person_id", ""),
                   "quote": hot_lead.get("excerpt", "")} if hot_lead else None)
            cands.append((95 + hot * 5, {
                "title": "پیگیری فوری لیدهای داغ",
                "body": (
                    f"{who(ev, 'یک مشتری')} قصد خرید یا تماس مستقیم نشان داد ({hot} لید داغ "
                    "در پایپ‌لاین)؛ توصیه می‌شود تیم فروش طی ۲۴ ساعت آینده تماس بگیرد، چون "
                    "نرخ تبدیل در روز نخست چند برابر است."
                ),
                "tag": "فروش / پایپ‌لاین", "priority": "high", "evidence": ev,
            }))
        if pricing > 0:
            ev = voice_of("Pricing")
            cands.append((78 + pricing, {
                "title": "حساسیت بالای قیمتی",
                "body": (
                    f"{who(ev, 'کاربران')} صراحتاً درباره قیمت/هزینه سؤال پرسید؛ معرفی "
                    "پلن‌های پلکانی و یک بسته اقتصادی ورودی می‌تواند تردید مشتری را به "
                    "خرید تبدیل کند."
                ),
                "tag": "قیمت‌گذاری", "priority": "medium", "evidence": ev,
            }))
        if neg_pct >= 20:
            cands.append((90 + neg_pct, {
                "title": "کنترل نارضایتی مشتریان",
                "body": (
                    f"حدود {neg_pct}٪ از حال‌وهوای ثبت‌شده‌ی مشتریان منفی است؛ پیشنهاد "
                    "می‌شود یک فرایند پیگیری سریع برای شکایات و یک نظرسنجی کوتاه رضایت "
                    "راه‌اندازی شود تا ریزش مشتری کاهش یابد."
                ),
                "tag": "تجربه مشتری", "priority": "high", "evidence": None,
            }))
        if branding + content > 0:
            ev = voice_of("Branding") or voice_of("Content")
            cands.append((60 + branding + content, {
                "title": "نمایش نمونه‌کارهای خلاقانه",
                "body": (
                    f"{who(ev, 'مشتری')} به برندینگ و تولید محتوا اشاره کرد؛ ارسال خودکار "
                    "یک پورتفولیوی موشن‌گرافیک و هویت بصری پس از گفت‌وگو، اعتماد و نرخ "
                    "بستن قرارداد را بالا می‌برد."
                ),
                "tag": "برندینگ / محتوا", "priority": "medium", "evidence": ev,
            }))
        if marketing > 0:
            ev = voice_of("Marketing")
            cands.append((55 + marketing, {
                "title": "بسته رشد دیجیتال مارکتینگ",
                "body": (
                    f"{who(ev, 'مشتری')} درباره بازاریابی و تبلیغات صحبت کرد؛ پیشنهاد یک "
                    "بسته سه‌ماهه «استراتژی + اجرای کمپین» با گزارش‌دهی شفاف KPI توصیه می‌شود."
                ),
                "tag": "بازاریابی", "priority": "medium", "evidence": ev,
            }))
        if support > 0:
            ev = voice_of("Support")
            cands.append((52 + support, {
                "title": "تقویت پشتیبانی",
                "body": (
                    f"{who(ev, 'مشتری')} از مشکل یا نیاز پشتیبانی گفت؛ تعریف یک SLA مشخص "
                    "و پایگاه دانش پاسخ‌های پرتکرار، فشار تیم را کم و رضایت را زیاد می‌کند."
                ),
                "tag": "پشتیبانی", "priority": "medium", "evidence": ev,
            }))
        if speaking + events > 0:
            ev = voice_of("Public Speaking") or voice_of("Events")
            cands.append((45 + speaking + events, {
                "title": "بسته رویداد و فن بیان",
                "body": (
                    f"{who(ev, 'مشتری')} به فن بیان یا رویداد علاقه نشان داد؛ ترکیب کارگاه "
                    "سخنرانی با مدیریت غرفه/سمینار به‌صورت یک پکیج، ارزش سفارش را افزایش می‌دهد."
                ),
                "tag": "رویداد / فن بیان", "priority": "low", "evidence": ev,
            }))
        if partnership > 0:
            ev = voice_of("Partnership")
            cands.append((40 + partnership, {
                "title": "فرصت‌های همکاری راهبردی",
                "body": (
                    f"{who(ev, 'یک مخاطب')} درخواست همکاری/نمایندگی مطرح کرد؛ تدوین یک طرح "
                    "نمایندگی روشن با حاشیه سود مشخص می‌تواند کانال فروش جدیدی باز کند."
                ),
                "tag": "توسعه کسب‌وکار", "priority": "low", "evidence": ev,
            }))
        if warm > 0:
            ev = ({"name": warm_lead.get("name", ""), "person_id": warm_lead.get("person_id", ""),
                   "quote": warm_lead.get("excerpt", "")} if warm_lead else None)
            cands.append((35 + warm, {
                "title": "پرورش لیدهای گرم",
                "body": (
                    f"{warm} لید گرم — از جمله {who(ev, 'یک مشتری')} — در حال بررسی هستند؛ "
                    "یک دنباله پیام آموزشی کوتاه می‌تواند آن‌ها را به مرحله خرید هدایت کند."
                ),
                "tag": "پرورش لید", "priority": "low", "evidence": ev,
            }))

        # Always-available fallbacks so the briefing is never thin.
        fallbacks: List[Dict[str, Any]] = [
            {
                "title": "ختم هر گفت‌وگو با فراخوان اقدام",
                "body": (
                    "افزودن یک پیشنهاد مشخص (دمو رایگان یا مشاوره) در پایان هر گفت‌وگو، "
                    "نرخ تبدیل بازدیدکننده به لید را به‌طور محسوس بالا می‌برد."
                ),
                "tag": "نرخ تبدیل", "priority": "medium", "evidence": None,
            },
            {
                "title": "ثبت سیستماتیک اطلاعات تماس",
                "body": (
                    "ترغیب فعال مهمانان به اشتراک شماره تماس، پایپ‌لاین فروش را تغذیه "
                    "می‌کند؛ یک مشوق کوچک (ارسال نمونه‌کار) می‌تواند مؤثر باشد."
                ),
                "tag": "جذب لید", "priority": "low", "evidence": None,
            },
        ]
        if pos_pct >= 50:
            fallbacks.insert(0, {
                "title": "استفاده از رضایت بالا",
                "body": (
                    f"حدود {pos_pct}٪ حال‌وهوای مشتریان مثبت است؛ از مشتریان راضی برای "
                    "دریافت نظر و معرفی (referral) دعوت کنید تا اعتبار برند تقویت شود."
                ),
                "tag": "وفاداری", "priority": "medium", "evidence": None,
            })

        cands.sort(key=lambda x: x[0], reverse=True)
        out = [c[1] for c in cands[:4]]
        i = 0
        while len(out) < 3 and i < len(fallbacks):
            if fallbacks[i] not in out:
                out.append(fallbacks[i])
            i += 1
        return out[:4]

    # activity sparkline (last 14 days)
    def _recent_activity(self, convs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        days = 14
        buckets: Dict[str, int] = {}
        now = time.time()
        cutoff = now - days * 86400
        for cv in convs:
            for m in cv.get("messages", []) or []:
                if m.get("role") != "user":
                    continue
                ts = self._epoch(m.get("ts"))
                if ts < cutoff:
                    continue
                day = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
                buckets[day] = buckets.get(day, 0) + 1
        out: List[Dict[str, Any]] = []
        for i in range(days - 1, -1, -1):
            day = datetime.fromtimestamp(now - i * 86400, tz=timezone.utc).strftime("%Y-%m-%d")
            out.append({"date": day, "count": buckets.get(day, 0)})
        return out


def empty_report() -> Dict[str, Any]:
    """A well-formed, all-zero report — used when no engine is wired in so the
    HTTP route still answers with the exact shape the frontend expects."""
    return {
        "generated_at": 0,
        "totals": {"conversations": 0, "messages": 0, "user_messages": 0,
                   "leads": 0, "hot_leads": 0, "warm_leads": 0, "people": 0},
        "deltas": {
            "conversations": {"pct": 0, "dir": "flat"},
            "user_messages": {"pct": 0, "dir": "flat"},
            "leads": {"pct": 0, "dir": "flat"},
            "hot_leads": {"pct": 0, "dir": "flat"},
        },
        "trend_7d": [],
        "leads": [],
        "topics": [],
        "moods": [],
        "sentiment": [
            {"label": "Positive / مثبت", "polarity": "positive", "count": 0, "pct": 0},
            {"label": "Neutral / خنثی", "polarity": "neutral", "count": 0, "pct": 0},
            {"label": "Negative / منفی", "polarity": "negative", "count": 0, "pct": 0},
        ],
        "recommendations": [],
        "recent_activity": [],
    }
