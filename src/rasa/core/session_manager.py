"""
Conversation session lifecycle and history management.

Now participant-aware: a session tracks the set of present ``person_id``s and a
*current interlocutor*, with sticky binding (confidence smoothing + a switch
margin) so the recognized name doesn't flip-flop turn to turn. Durable memory
write-back lives in the IdentityStore; this module only decides *who* the
interlocutor is and exposes it to the orchestrator.
"""

import time
import uuid
import logging
from dataclasses import dataclass, field
from typing import Optional, Set, Dict
from collections import deque

logger = logging.getLogger("rasa.session")


@dataclass
class UserProfile:
    estimated_age_group: str = "unknown"
    estimated_gender: str = "unknown"
    detected_mood: str = "neutral"
    confidence: float = 0.0
    turn_count: int = 0

    def update(self, profile_dict: dict):
        self.turn_count += 1
        new_conf = profile_dict.get("confidence", 0.0)
        if new_conf > self.confidence * 0.6:
            self.estimated_age_group = profile_dict.get("estimated_age_group", self.estimated_age_group)
            self.estimated_gender = profile_dict.get("estimated_gender", self.estimated_gender)
            self.confidence = round(self.confidence * 0.4 + new_conf * 0.6, 2)
        self.detected_mood = profile_dict.get("detected_mood", self.detected_mood)

    def to_dict(self) -> dict:
        return {"estimated_age_group": self.estimated_age_group,
                "estimated_gender": self.estimated_gender,
                "detected_mood": self.detected_mood,
                "confidence": self.confidence, "turn_count": self.turn_count}


@dataclass
class Session:
    session_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    created_at: float = field(default_factory=time.time)
    last_activity: float = field(default_factory=time.time)
    user_profile: UserProfile = field(default_factory=UserProfile)
    history: list = field(default_factory=list)
    trimmed_summary: str = ""
    has_been_trimmed: bool = False
    is_active: bool = True

    # Participant awareness.
    participants: Set[str] = field(default_factory=set)
    current_interlocutor: Optional[str] = None
    _bound_confidence: float = 0.0

    # Voice-driven, token-gated service request. ``svc_verified_code`` holds the
    # full code record (incl. notify_number) once the guest has spoken a valid
    # access code and is awaiting the spoken request. ``svc_status`` is a one-shot
    # outcome string surfaced to the avatar on the NEXT turn, then cleared.
    svc_verified_code: Optional[dict] = None
    svc_status: Optional[str] = None
    # Failed spoken-code attempts this conversation — caps voice brute-forcing.
    svc_fail_count: int = 0

    @property
    def duration_seconds(self) -> float:
        return round(self.last_activity - self.created_at, 1)

    @property
    def turn_count(self) -> int:
        return len([h for h in self.history if h.get("role") == "user"])

    def to_summary(self) -> dict:
        return {"session_id": self.session_id, "duration_seconds": self.duration_seconds,
                "turn_count": self.turn_count, "user_profile": self.user_profile.to_dict(),
                "current_interlocutor": self.current_interlocutor,
                "participants": list(self.participants),
                "is_active": self.is_active}


class SessionManager:
    def __init__(self, config):
        self.cfg = config.session
        self._identity_cfg = getattr(config, "identity", None)
        self._current_session: Optional[Session] = None
        self._archived: deque = deque(maxlen=100)
        self._rasa_state = "idle"
        self._last_llm_latency = 0.0
        self._total_interactions = 0
        self._key_pool_stats: list = []
        self._identity_snapshot: dict = {}
        self._start_new_session("system_init")

    def _start_new_session(self, reason: str) -> Session:
        if self._current_session and self._current_session.is_active:
            self._current_session.is_active = False
            if self.cfg.archive_sessions:
                self._archived.append(self._current_session)
        self._current_session = Session()
        logger.info("New session %s (%s)", self._current_session.session_id, reason)
        return self._current_session

    def reset_session(self) -> Session:
        return self._start_new_session("new_conversation")

    def manual_reset(self) -> Session:
        return self._start_new_session("manual_reset")

    # participant / interlocutor binding
    def set_interlocutor(self, person_id: Optional[str], confidence: float,
                         force: bool = False) -> Optional[str]:
        """Sticky binding with smoothing + a switch margin. Returns the bound
        interlocutor after applying hysteresis.

        ``force`` bypasses the switch margin for a *deterministic* identity signal
        (a confident face or voice match): such a match is ground truth for who is
        speaking, so it must not be blocked by gaze/identity hysteresis tuned for
        noisy frame-to-frame guesses."""
        s = self._current_session
        alpha = getattr(self._identity_cfg, "confidence_smooth_alpha", 0.5)
        margin = getattr(self._identity_cfg, "switch_margin", 0.15)

        if person_id:
            s.participants.add(person_id)

        # Same person (or first bind): smooth confidence up.
        if person_id and person_id == s.current_interlocutor:
            s._bound_confidence = round(s._bound_confidence * (1 - alpha) + confidence * alpha, 3)
            return s.current_interlocutor

        if s.current_interlocutor is None:
            s.current_interlocutor = person_id
            s._bound_confidence = confidence
            return s.current_interlocutor

        # Different candidate: switch if forced (deterministic match) or it clears
        # the incumbent by the hysteresis margin.
        if person_id and (force or confidence >= s._bound_confidence + margin):
            logger.info("Interlocutor switch %s -> %s (conf %.2f)",
                        s.current_interlocutor, person_id, confidence)
            s.current_interlocutor = person_id
            s._bound_confidence = confidence
        return s.current_interlocutor

    def get_interlocutor(self) -> Optional[str]:
        return self._current_session.current_interlocutor

    def clear_interlocutor(self):
        self._current_session.current_interlocutor = None
        self._current_session._bound_confidence = 0.0

    # voice-driven service request (token-gated)
    def set_service_verified_code(self, code: Optional[dict]):
        self._current_session.svc_verified_code = code

    def get_service_verified_code(self) -> Optional[dict]:
        return self._current_session.svc_verified_code

    def set_service_status(self, status: Optional[str]):
        self._current_session.svc_status = status

    def take_service_status(self) -> Optional[str]:
        """Read and clear the one-shot service-request status (next-turn feedback)."""
        s = self._current_session
        status, s.svc_status = s.svc_status, None
        return status

    # history
    def add_user_turn(self, text: str):
        if not text or text == "[inaudible]":
            text = "[بازدیدکننده چیزی گفت که قابل تشخیص نبود]"
        self._current_session.history.append({"role": "user", "content": text})
        self._current_session.last_activity = time.time()
        self._trim_history()

    def add_assistant_turn(self, text: str):
        self._current_session.history.append({"role": "assistant", "content": text})
        self._current_session.last_activity = time.time()
        self._total_interactions += 1
        self._trim_history()

    def _trim_history(self):
        max_messages = self.cfg.max_history_turns * 2
        hist = self._current_session.history
        if len(hist) <= max_messages:
            return
        dropped, kept = hist[:len(hist) - max_messages], hist[-max_messages:]
        summary = self._summarize(dropped)
        existing = self._current_session.trimmed_summary
        self._current_session.trimmed_summary = (f"{existing}\n{summary}" if existing else summary)
        self._current_session.has_been_trimmed = True
        self._current_session.history = kept

    @staticmethod
    def _summarize(turns) -> str:
        out = []
        for t in turns:
            c = t.get("content", "")
            if len(c) > 150:
                c = c[:147] + "..."
            who = "بازدیدکننده" if t.get("role") == "user" else "رسا"
            out.append(f"- {who}: {c}")
        return "\n".join(out)

    def get_conversation_history(self) -> list:
        return list(self._current_session.history)

    def get_trimmed_summary(self) -> str:
        return self._current_session.trimmed_summary if self._current_session.has_been_trimmed else ""

    def check_idle_timeout(self) -> bool:
        s = self._current_session
        if not s or not s.is_active:
            return False
        if time.time() - s.last_activity > self.cfg.idle_timeout_s:
            self._start_new_session("idle_timeout")
            return True
        return False

    def update_user_profile(self, profile_dict: dict):
        self._current_session.user_profile.update(profile_dict)

    # dashboard plumbing
    def set_rasa_state(self, state: str):
        self._rasa_state = state

    def set_llm_latency(self, ms: float):
        self._last_llm_latency = ms

    def set_key_pool_stats(self, stats: list):
        self._key_pool_stats = stats

    def set_identity_snapshot(self, snap: dict):
        self._identity_snapshot = snap

    def get_dashboard_state(self) -> dict:
        s = self._current_session
        return {"current_session": s.to_summary() if s else None,
                "rasa_state": self._rasa_state,
                "last_llm_latency_ms": self._last_llm_latency,
                "total_interactions_today": self._total_interactions,
                "archived_session_count": len(self._archived),
                "recent_sessions": [a.to_summary() for a in list(self._archived)[-5:]],
                "key_pool_stats": self._key_pool_stats,
                "identity_store": self._identity_snapshot}

    @property
    def current_session(self) -> Optional[Session]:
        return self._current_session
