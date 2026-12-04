"""
API key pool with scoped cooldowns and drain-first rotation.
"""

import re
import time
import logging
import threading
from dataclasses import dataclass, field

import httpx
from openai import OpenAI

logger = logging.getLogger("rasa.keypool")

DEFAULT_COOLDOWN_S = 60.0
MIN_COOLDOWN_S = 5.0
MAX_COOLDOWN_S = 300.0

# Cap on how long get_client() may block when every key is rate-limited; fail
# fast and let the caller speak a short fallback rather than freeze the pipeline.
MAX_WAIT_S = 5.0
MAX_SLEEP_RETRIES = 1

# Bounded network timeouts (the SDK default of 600s lets a stalled upstream freeze
# the avatar). Under httpx these apply per-read, so for streaming TTS they bound
# stalls between chunks without cutting a long, flowing reply; connect is short so
# a dead endpoint fails quickly.
DEFAULT_LLM_TIMEOUT = httpx.Timeout(20.0, connect=5.0)
DEFAULT_TTS_TIMEOUT = httpx.Timeout(60.0, connect=5.0)


@dataclass
class KeyState:
    """
    Tracks usage and health of a single API key.

    Cooldowns are stored per scope so rate-limit events on one
    endpoint do not block another.
    """
    key: str
    index: int

    total_calls: int = 0
    total_errors: int = 0
    last_used: float = 0.0
    consecutive_errors: int = 0

    _scoped_cooldowns: dict[str, float] = field(default_factory=dict)

    def is_available(self, scope: str) -> bool:
        """Return True if this key is usable for the given scope."""
        return time.time() >= self._scoped_cooldowns.get(scope, 0.0)

    def mark_success(self, scope: str):
        self.total_calls += 1
        self.last_used = time.time()
        self.consecutive_errors = 0

    def mark_rate_limited(self, scope: str, cooldown_seconds: float = DEFAULT_COOLDOWN_S):
        cooldown_seconds = max(MIN_COOLDOWN_S, min(cooldown_seconds, MAX_COOLDOWN_S))
        self._scoped_cooldowns[scope] = time.time() + cooldown_seconds
        self.total_errors += 1
        self.consecutive_errors += 1
        logger.warning(
            f"Key #{self.index} rate-limited on [{scope}], "
            f"cooldown {cooldown_seconds:.0f}s "
            f"(total errors: {self.total_errors})"
        )

    def mark_error(self):
        self.total_errors += 1
        self.consecutive_errors += 1
        self.last_used = time.time()

    def cooldown_remaining(self, scope: str) -> float:
        return max(0.0, self._scoped_cooldowns.get(scope, 0.0) - time.time())


def _parse_retry_after(exception: Exception) -> float:
    """Extract a retry-after duration from a rate-limit exception."""
    retry_val = getattr(exception, "retry_after", None)
    if retry_val is not None:
        try:
            return max(MIN_COOLDOWN_S, min(float(retry_val), MAX_COOLDOWN_S))
        except (TypeError, ValueError):
            pass

    response = getattr(exception, "response", None)
    if response is not None:
        headers = getattr(response, "headers", {})
        ra_header = headers.get("retry-after") or headers.get("Retry-After")
        if ra_header is not None:
            try:
                return max(MIN_COOLDOWN_S, min(float(ra_header), MAX_COOLDOWN_S))
            except (TypeError, ValueError):
                pass

    msg = str(exception)
    m = re.search(r"retry[\s_-]*after[\s:=]*(\d+\.?\d*)", msg, re.IGNORECASE)
    if m:
        try:
            return max(MIN_COOLDOWN_S, min(float(m.group(1)), MAX_COOLDOWN_S))
        except (TypeError, ValueError):
            pass

    return DEFAULT_COOLDOWN_S


class KeyRegistry:
    """
    Owns the shared key list, lock, and OpenAI clients.

    Create once per application, then call create_pool() for each scope.
    """

    def __init__(self, config):
        self._lock = threading.Lock()
        self._keys: list[KeyState] = []
        self._clients: dict[tuple, OpenAI] = {}
        self._config = config

        keys = config.api_keys
        if not keys:
            raise ValueError(
                "No API keys configured. Set GEMINI_API_KEY or "
                "GEMINI_API_KEY_1, GEMINI_API_KEY_2, etc."
            )

        for i, key in enumerate(keys):
            self._keys.append(KeyState(key=key, index=i))

        logger.info(f"Key registry initialized: {len(self._keys)} key(s) loaded")

    def _get_or_create_client(
        self, key_index: int, max_retries: int, timeout=None
    ) -> OpenAI:
        """Lazily create an OpenAI client per (key, max_retries, timeout)."""
        cache_key = (key_index, max_retries, repr(timeout))
        if cache_key not in self._clients:
            ks = self._keys[key_index]
            self._clients[cache_key] = OpenAI(
                api_key=ks.key,
                base_url=self._config.base_url,
                max_retries=max_retries,
                timeout=timeout,
            )
        return self._clients[cache_key]

    def create_pool(
        self, scope: str, max_retries: int = 2, timeout=DEFAULT_LLM_TIMEOUT
    ) -> "APIKeyPool":
        """
        Return a scoped pool view.

        Args:
            scope:       Endpoint identifier (e.g. "llm", "tts").
            max_retries: SDK-level retry count.
            timeout:     Per-request timeout (float or httpx.Timeout). Defaults
                         to a bounded value so no path silently inherits the
                         SDK's 600s default.
        """
        clients: dict[int, OpenAI] = {}
        for i in range(len(self._keys)):
            clients[i] = self._get_or_create_client(i, max_retries, timeout)

        pool = APIKeyPool(
            keys=self._keys,
            clients=clients,
            lock=self._lock,
            scope=scope,
        )
        logger.info(
            f"Scoped pool created: scope={scope}, "
            f"keys={len(self._keys)}, sdk_max_retries={max_retries}, "
            f"timeout={timeout}"
        )
        return pool

    @property
    def key_count(self) -> int:
        return len(self._keys)


class APIKeyPool:
    """
    Drain-first key rotation for a single endpoint scope.

    Not created directly — use KeyRegistry.create_pool().
    """

    def __init__(
        self,
        keys: list[KeyState],
        clients: dict[int, OpenAI],
        lock: threading.Lock,
        scope: str,
    ):
        self._keys = keys
        self._clients = clients
        self._lock = lock
        self._scope = scope
        self._robin_index = 0

    def get_client(self) -> tuple[OpenAI, KeyState]:
        """Return the next available client using drain-first strategy."""
        max_sleep_retries = MAX_SLEEP_RETRIES

        for _sleep_attempt in range(max_sleep_retries):
            with self._lock:
                n = len(self._keys)

                current_idx = self._robin_index % n
                current_ks = self._keys[current_idx]
                if current_ks.is_available(self._scope):
                    return self._clients[current_idx], current_ks

                for offset in range(1, n):
                    idx = (self._robin_index + offset) % n
                    ks = self._keys[idx]
                    if ks.is_available(self._scope):
                        self._robin_index = idx
                        return self._clients[idx], ks

                soonest = min(
                    self._keys,
                    key=lambda k: k._scoped_cooldowns.get(self._scope, 0.0),
                )
                wait = soonest._scoped_cooldowns.get(self._scope, 0.0) - time.time()

            if wait <= 0:
                with self._lock:
                    self._robin_index = soonest.index
                return self._clients[soonest.index], soonest

            clamped_wait = min(wait, MAX_WAIT_S)
            logger.warning(
                f"[{self._scope}] All {len(self._keys)} keys rate-limited. "
                f"Waiting {clamped_wait:.1f}s for key #{soonest.index} "
                f"(sleep retry {_sleep_attempt + 1}/{max_sleep_retries})."
            )
            time.sleep(clamped_wait)

        logger.error(
            f"[{self._scope}] Still no keys available after "
            f"{max_sleep_retries} sleep retries. Returning best candidate."
        )
        with self._lock:
            self._robin_index = soonest.index
        return self._clients[soonest.index], soonest

    def report_success(self, key_state: KeyState):
        with self._lock:
            key_state.mark_success(self._scope)

    def report_rate_limit(
        self,
        key_state: KeyState,
        exception: Exception | None = None,
        cooldown: float | None = None,
    ):
        """Record a rate-limit event for this scope."""
        if exception is not None:
            cd = _parse_retry_after(exception)
        elif cooldown is not None:
            cd = cooldown
        else:
            cd = DEFAULT_COOLDOWN_S
        with self._lock:
            key_state.mark_rate_limited(self._scope, cd)

    def report_error(self, key_state: KeyState):
        with self._lock:
            key_state.mark_error()

    @property
    def scope(self) -> str:
        return self._scope

    @property
    def retry_budget(self) -> int:
        """Number of attempts before giving up."""
        return len(self._keys)

    @property
    def key_count(self) -> int:
        return len(self._keys)

    @property
    def available_count(self) -> int:
        with self._lock:
            return sum(1 for k in self._keys if k.is_available(self._scope))

    def get_stats(self) -> list[dict]:
        with self._lock:
            return [
                {
                    "index": ks.index,
                    "key_prefix": ks.key[:8] + "...",
                    "total_calls": ks.total_calls,
                    "total_errors": ks.total_errors,
                    "scope": self._scope,
                    "is_available": ks.is_available(self._scope),
                    "cooldown_remaining": ks.cooldown_remaining(self._scope),
                }
                for ks in self._keys
            ]
