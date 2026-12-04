"""
Identity & memory store — the durable, cross-session "who is this person" DB.

The store owns a deterministic biometric matcher: every reference image carries a
face embedding (from face_recognition_engine), recognize() compares a probe
against the gallery and returns a match + similarity + confident/ambiguous
verdict, and enrollment is gated on "the matcher found no existing person" to
prevent duplicates. The LLM only arbitrates ambiguous cases and authors the
dossier text.

Persistence: schema-versioned, per-record isolation on load, an atomic write with
a rolling .bak, and embedding-similarity auto-merge.

Two tiers plus a per-person memory log:
  Tier A — employees / known visitors: curated, authoritative.
  Tier B — provisional / unknown: auto-captured, short retention, promotable.

No embedding model lives here — image→vector is the engine's job, injected via
context['embedding']. The store only stores, indexes, and matches vectors, so it
imports cleanly even without the heavy face libraries.
"""

from __future__ import annotations

import os
import json
import time
import uuid
import math
import base64
import sqlite3
import logging
import threading
from datetime import datetime, timedelta
from dataclasses import dataclass, field, asdict, fields as dc_fields
from typing import Any, Dict, List, Optional, Tuple

from . import db

logger = logging.getLogger("rasa.identity")

SCHEMA_VERSION = 3

# Column layout of the records table. Scalar fields get their own typed columns;
# structured fields are JSON-encoded into one TEXT column each. Together they
# cover every PersonRecord field, so a row round-trips losslessly.
_RECORD_SCALAR_COLUMNS = [
    "person_id", "tier", "status", "name", "role", "department", "pronouns",
    "language_pref", "relationship", "greeting", "dos_donts", "signature",
    "consent", "last_seen", "interaction_count", "created_at", "updated_at",
]
_RECORD_JSON_COLUMNS = [
    "topics_of_interest", "attributes", "reference_images",
    "voice_embeddings", "memory_notes",
]
_RECORD_COLUMNS = _RECORD_SCALAR_COLUMNS + _RECORD_JSON_COLUMNS

# Whitelisted action verbs the LLM may emit. Anything else is ignored.
ALLOWED_ACTIONS = {
    "enroll_provisional",
    "attach_reference_image",
    "promote_to_known",
    "merge",
    "update_dossier",
    "append_memory",
    "forget",
}

# Dossier fields the model is permitted to write via update_dossier.
ALLOWED_DOSSIER_FIELDS = {
    "name", "role", "department", "pronouns", "language_pref",
    "relationship", "greeting", "dos_donts", "topics_of_interest",
}

# Tiers counted as "defined users" for daily attendance. Curated people only;
# provisional auto-captures are excluded so the log never leaks unknown visitors.
ATTENDANCE_TIERS = ("employee", "known", "target_visitor")

_MAX_MEMORY_NOTES = 40


#  Recognition result
@dataclass
class RecognitionResult:
    """Outcome of a deterministic biometric match against the gallery."""
    person_id: Optional[str] = None
    similarity: float = 0.0          # higher = more similar (normalised, see below)
    confident: bool = False          # cleared accept threshold AND margin
    tentative: bool = False          # matched, but inside the ambiguity band
    runner_up_id: Optional[str] = None
    runner_up_similarity: float = 0.0
    reason: str = "no_gallery"

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ReferenceImage:
    path: str
    quality: float = 0.5
    captured_at: float = field(default_factory=time.time)
    embedding: Optional[List[float]] = None   # face vector for this image


@dataclass
class PersonRecord:
    person_id: str
    tier: str = "provisional"           # employee | known | provisional | target_visitor
    status: str = "active"              # active | archived | forgotten

    # Dossier ("the details").
    name: str = ""
    role: str = ""
    department: str = ""
    pronouns: str = ""
    language_pref: str = "fa"
    relationship: str = ""
    greeting: str = ""
    dos_donts: str = ""
    topics_of_interest: List[str] = field(default_factory=list)

    # Appearance signature (LLM-authored) + structured soft biometrics.
    signature: str = ""
    attributes: Dict[str, Any] = field(default_factory=dict)
    reference_images: List[Dict[str, Any]] = field(default_factory=list)

    # Voiceprints: speaker embeddings of this person's past utterances (the
    # audio-side twin of reference_images). Each entry is {"vector", "quality",
    # "captured_at"}. No raw audio is stored, only the embedding.
    voice_embeddings: List[Dict[str, Any]] = field(default_factory=list)

    # Durable cross-session memory.
    memory_notes: List[str] = field(default_factory=list)
    last_seen: float = 0.0
    interaction_count: int = 0

    # Consent / retention.
    consent: bool = False
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    # embedding helpers
    def embeddings(self) -> List[List[float]]:
        """All stored face vectors for this person (skips images without one)."""
        out = []
        for ref in self.reference_images:
            emb = ref.get("embedding")
            if emb:
                out.append(emb)
        return out

    def has_embeddings(self) -> bool:
        return any(ref.get("embedding") for ref in self.reference_images)

    def voice_vectors(self) -> List[List[float]]:
        """All stored speaker embeddings (voiceprints) for this person."""
        out = []
        for v in self.voice_embeddings:
            vec = v.get("vector")
            if vec:
                out.append(vec)
        return out

    def has_voice(self) -> bool:
        return any(v.get("vector") for v in self.voice_embeddings)

    # prompt helpers
    def brief(self) -> str:
        """Compact context handed to the model when this person is the
        interlocutor."""
        bits = []
        if self.name:
            bits.append(f"نام: {self.name}")
        if self.role:
            bits.append(f"نقش: {self.role}")
        if self.department:
            bits.append(f"بخش: {self.department}")
        if self.signature:
            bits.append(f"ظاهر: {self.signature}")
        if self.memory_notes:
            recent = " | ".join(self.memory_notes[-3:])
            bits.append(f"گفتگوهای قبلی: {recent}")
        if self.greeting:
            bits.append(f"نحوه‌ی سلام: {self.greeting}")
        return "؛ ".join(bits) if bits else "(بدون اطلاعات قبلی)"


def _quality_score(record: Dict[str, Any]) -> float:
    return float(record.get("quality", 0.0)) + record.get("captured_at", 0.0) / 1e12


# Vector math (lazy numpy; pure-python fallback so the store always imports).
def _l2_normalize(vec: List[float]) -> List[float]:
    n = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / n for v in vec]


def _cosine(a: List[float], b: List[float]) -> float:
    # a, b are L2-normalised, so the dot product is cosine similarity.
    return sum(x * y for x, y in zip(a, b))


def _euclidean(a: List[float], b: List[float]) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


class IdentityStore:
    """Thread-safe, SQLite-backed identity & memory store with biometric match."""

    def __init__(self, config):
        self.cfg = config
        self._lock = threading.RLock()
        self._records: Dict[str, PersonRecord] = {}
        # Campaign + lead state, persisted alongside the gallery in identity.db
        # (_products keyed by product_id, _leads by lead_id).
        self._products: Dict[str, Dict[str, Any]] = {}
        self._leads: Dict[str, Dict[str, Any]] = {}
        # Daily attendance log of defined users (see ATTENDANCE_TIERS), keyed by
        # local day → { person_id -> sighting }.
        self._attendance: Dict[str, Dict[str, Any]] = {}
        # Service-request access tokens and the submitted requests.
        self._access_codes: Dict[str, Dict[str, Any]] = {}
        self._sms_requests: Dict[str, Dict[str, Any]] = {}

        self._root = config.store_dir
        self._images_dir = os.path.join(self._root, "images")
        self._db_path = os.path.join(self._root, "identity.db")
        os.makedirs(self._images_dir, exist_ok=True)
        # One SQLite DB, opened WAL so the flush timer and dashboard handlers can
        # read/write concurrently. Every access is serialised by self._lock.
        self._conn = db.connect(self._db_path)
        self._init_schema()

        # Debounced persistence. High-frequency, low-value writes (last_seen /
        # attendance bumps) are coalesced into one rewrite every few seconds via
        # _save_soon(); durability-critical mutations persist immediately via
        # _save(). In-memory state is always current; the on-disk copy lags by at
        # most _save_debounce_s, and close() flushes on shutdown.
        self._save_debounce_s = float(getattr(config, "save_debounce_seconds", 2.0))
        self._dirty = False
        self._flush_timer: Optional[threading.Timer] = None
        self._closed = False

        # Matching policy. Defaults to cosine on L2-normalised vectors; the
        # recognition engine calls configure_matcher() at startup to pin the
        # metric/threshold/dim to the loaded backend.
        self._metric = getattr(config, "embedding_metric", "cosine")
        self._accept_threshold = float(getattr(config, "recognition_threshold", 0.62))
        self._ambiguity_margin = float(getattr(config, "recognition_margin", 0.06))
        self._embedding_dim: Optional[int] = None
        self._embedding_backend = "unset"

        # A separate matcher for voiceprints; face and voice vectors never share
        # one. The recognition service pins these via configure_voice_matcher().
        self._voice_metric = getattr(config, "voice_metric", "cosine")
        self._voice_accept_threshold = float(getattr(config, "voice_recognition_threshold", 0.75))
        self._voice_ambiguity_margin = float(getattr(config, "voice_recognition_margin", 0.06))
        self._voice_dim: Optional[int] = None
        self._voice_backend = "unset"
        self._max_voice_embeddings = int(getattr(config, "max_voice_embeddings", 12))

        # Vectorized-matcher caches: recognize()/recognize_voice() do one numpy
        # matmul against a cached pre-normalized matrix, rebuilt lazily on gallery
        # change (tracked by _gallery_gen). Pure-python fallbacks run without numpy.
        self._gallery_gen = 0
        self._face_index: Optional[Dict[str, Any]] = None
        self._voice_index: Optional[Dict[str, Any]] = None

        self._load()
        # Persist once on first run so the matcher meta row exists and an empty
        # gallery is observable on disk.
        self._save()
        self._expire_provisionals()
        if getattr(self.cfg, "auto_merge_on_start", True):
            merged = self.auto_merge_duplicates()
            if merged:
                logger.info("Startup auto-merge collapsed %d duplicate pair(s)", len(merged))
        logger.info(
            "IdentityStore ready: %d record(s), %d with embeddings, at %s",
            len(self._records),
            sum(1 for r in self._records.values() if r.has_embeddings()),
            self._root,
        )

    # matcher configuration
    def configure_matcher(self, *, metric: str, threshold: float, margin: float,
                          dim: Optional[int], backend: str):
        """Pin matching parameters to the loaded engine. Guards against mixing
        embeddings of different dimensionality/backends in one gallery."""
        with self._lock:
            self._metric = metric
            self._accept_threshold = float(threshold)
            self._ambiguity_margin = float(margin)
            self._embedding_backend = backend
            if dim is not None:
                if self._embedding_dim is not None and self._embedding_dim != dim:
                    logger.warning(
                        "Embedding dim changed %s -> %s (backend %s). Stored vectors "
                        "from the old backend will be ignored for matching.",
                        self._embedding_dim, dim, backend,
                    )
                self._embedding_dim = dim
        logger.info("Matcher configured: backend=%s metric=%s thr=%.3f margin=%.3f dim=%s",
                    backend, metric, threshold, margin, dim)

    def configure_voice_matcher(self, *, metric: str, threshold: float, margin: float,
                                dim: Optional[int], backend: str):
        """Pin the voice matching parameters to the loaded voice engine, kept
        separate from the face matcher so the two never mix dims/metrics."""
        with self._lock:
            self._voice_metric = metric
            self._voice_accept_threshold = float(threshold)
            self._voice_ambiguity_margin = float(margin)
            self._voice_backend = backend
            if dim is not None:
                if self._voice_dim is not None and self._voice_dim != dim:
                    logger.warning(
                        "Voice embedding dim changed %s -> %s (backend %s). Stored "
                        "voiceprints from the old backend will be ignored for matching.",
                        self._voice_dim, dim, backend,
                    )
                self._voice_dim = dim
        logger.info("Voice matcher configured: backend=%s metric=%s thr=%.3f margin=%.3f dim=%s",
                    backend, metric, threshold, margin, dim)

    # persistence
    def _valid_fields(self) -> set:
        return {f.name for f in dc_fields(PersonRecord)}

    def _coerce_record(self, pid: str, raw: Dict[str, Any]) -> Optional[PersonRecord]:
        """Build a PersonRecord from possibly-old/dirty JSON.

        Unknown keys are dropped (forward-compat), missing keys fall back to
        dataclass defaults, and reference images are normalised so a legacy
        entry (path/quality only) gains an ``embedding: None`` slot to backfill.
        """
        if not isinstance(raw, dict):
            return None
        valid = self._valid_fields()
        clean = {k: v for k, v in raw.items() if k in valid}
        clean["person_id"] = clean.get("person_id") or pid
        # Normalise reference image dicts.
        refs = []
        for ref in clean.get("reference_images", []) or []:
            if isinstance(ref, str):
                ref = {"path": ref}
            if not isinstance(ref, dict):
                continue
            refs.append({
                "path": ref.get("path", ""),
                "quality": float(ref.get("quality", 0.5) or 0.5),
                "captured_at": float(ref.get("captured_at", time.time()) or time.time()),
                "embedding": ref.get("embedding"),
            })
        clean["reference_images"] = refs
        # Normalise voiceprints (added in schema v3; legacy records have none).
        voices = []
        for v in clean.get("voice_embeddings", []) or []:
            if not isinstance(v, dict) or not v.get("vector"):
                continue
            voices.append({
                "vector": v.get("vector"),
                "quality": float(v.get("quality", 0.5) or 0.5),
                "captured_at": float(v.get("captured_at", time.time()) or time.time()),
            })
        clean["voice_embeddings"] = voices
        try:
            return PersonRecord(**clean)
        except TypeError as exc:
            logger.warning("Dropping unreadable record %s: %s", pid, exc)
            return None

    # SQLite schema + row mapping
    def _init_schema(self):
        """Create the gallery + campaign/lead/attendance/access tables once.
        Scalar person fields get typed columns; structured fields are JSON-encoded
        into a column each. The auxiliary tables keep a single `data` JSON column
        keyed by id."""
        record_cols = ",\n            ".join(
            f"{c} {'INTEGER' if c in ('consent', 'interaction_count') else 'REAL' if c in ('last_seen', 'created_at', 'updated_at') else 'TEXT'}"
            + (" PRIMARY KEY" if c == "person_id" else "")
            for c in _RECORD_COLUMNS
        )
        self._conn.executescript(
            f"""
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS records (
                {record_cols}
            );
            CREATE TABLE IF NOT EXISTS products (id TEXT PRIMARY KEY, data TEXT);
            CREATE TABLE IF NOT EXISTS leads (id TEXT PRIMARY KEY, data TEXT);
            CREATE TABLE IF NOT EXISTS attendance (
                day TEXT, person_id TEXT, data TEXT,
                PRIMARY KEY (day, person_id)
            );
            CREATE TABLE IF NOT EXISTS access_codes (id TEXT PRIMARY KEY, data TEXT);
            CREATE TABLE IF NOT EXISTS sms_requests (id TEXT PRIMARY KEY, data TEXT);
            """
        )
        self._conn.commit()

    @staticmethod
    def _record_to_row(rec: PersonRecord) -> Tuple[Any, ...]:
        d = asdict(rec)
        row: List[Any] = []
        for c in _RECORD_SCALAR_COLUMNS:
            v = d.get(c)
            row.append(int(v) if c == "consent" else v)
        for c in _RECORD_JSON_COLUMNS:
            row.append(json.dumps(d.get(c), ensure_ascii=False))
        return tuple(row)

    def _row_to_record(self, row: sqlite3.Row) -> Optional[PersonRecord]:
        raw: Dict[str, Any] = {c: row[c] for c in _RECORD_SCALAR_COLUMNS}
        raw["consent"] = bool(row["consent"])
        defaults = {"attributes": {}}
        for c in _RECORD_JSON_COLUMNS:
            val = row[c]
            raw[c] = json.loads(val) if val else defaults.get(c, [])
        return self._coerce_record(raw["person_id"], raw)

    def _load(self):
        """Hydrate the in-memory gallery + auxiliary tables from SQLite."""
        conn = self._conn

        meta = {r["key"]: json.loads(r["value"])
                for r in conn.execute("SELECT key, value FROM meta")}
        if meta.get("embedding_dim"):
            self._embedding_dim = int(meta["embedding_dim"])
        if meta.get("embedding_backend"):
            self._embedding_backend = meta["embedding_backend"]
        if meta.get("embedding_metric"):
            self._metric = meta["embedding_metric"]
        if meta.get("voice_dim"):
            self._voice_dim = int(meta["voice_dim"])
        if meta.get("voice_backend"):
            self._voice_backend = meta["voice_backend"]
        if meta.get("voice_metric"):
            self._voice_metric = meta["voice_metric"]

        # Auxiliary dict tables. Each row is a JSON-encoded dict keyed by its id.
        def _load_table(name: str) -> Dict[str, Dict[str, Any]]:
            out: Dict[str, Dict[str, Any]] = {}
            for r in conn.execute(f"SELECT id, data FROM {name}"):
                try:
                    val = json.loads(r["data"])
                except (TypeError, json.JSONDecodeError):
                    continue
                if isinstance(val, dict):
                    out[r["id"]] = val
            return out

        self._products = _load_table("products")
        self._leads = _load_table("leads")
        self._access_codes = _load_table("access_codes")
        self._sms_requests = _load_table("sms_requests")

        for r in conn.execute("SELECT day, person_id, data FROM attendance"):
            try:
                entry = json.loads(r["data"])
            except (TypeError, json.JSONDecodeError):
                continue
            if isinstance(entry, dict):
                self._attendance.setdefault(r["day"], {})[r["person_id"]] = entry

        # Per-record isolation: one bad row cannot abort the whole load.
        loaded = 0
        for r in conn.execute(f"SELECT {', '.join(_RECORD_COLUMNS)} FROM records"):
            rec = self._row_to_record(r)
            if rec is not None:
                self._records[rec.person_id] = rec
                loaded += 1
        logger.info("Loaded %d record(s) from %s", loaded, self._db_path)

    def _save(self):
        """Persist the full in-memory state to SQLite in one transaction. Callers
        hold self._lock. Supersedes any pending debounced flush, so the dirty flag
        and timer are cleared first. The gallery is small, so each save rewrites
        every table inside one atomic transaction."""
        # Invalidate the vectorized matcher caches so the next recognize() rebuilds.
        self._gallery_gen += 1
        self._dirty = False
        if self._flush_timer is not None:
            self._flush_timer.cancel()
            self._flush_timer = None

        conn = self._conn
        meta_rows = [
            ("schema_version", SCHEMA_VERSION),
            ("embedding_backend", self._embedding_backend),
            ("embedding_dim", self._embedding_dim),
            ("embedding_metric", self._metric),
            ("voice_backend", self._voice_backend),
            ("voice_dim", self._voice_dim),
            ("voice_metric", self._voice_metric),
            ("updated_at", time.time()),
        ]
        placeholders = ", ".join("?" * len(_RECORD_COLUMNS))
        try:
            cur = conn.cursor()
            cur.execute("DELETE FROM meta")
            cur.executemany("INSERT INTO meta (key, value) VALUES (?, ?)",
                            [(k, json.dumps(v)) for k, v in meta_rows])

            cur.execute("DELETE FROM records")
            cur.executemany(
                f"INSERT INTO records ({', '.join(_RECORD_COLUMNS)}) "
                f"VALUES ({placeholders})",
                [self._record_to_row(r) for r in self._records.values()],
            )

            for name, table in (("products", self._products),
                                ("leads", self._leads),
                                ("access_codes", self._access_codes),
                                ("sms_requests", self._sms_requests)):
                cur.execute(f"DELETE FROM {name}")
                cur.executemany(
                    f"INSERT INTO {name} (id, data) VALUES (?, ?)",
                    [(k, json.dumps(v, ensure_ascii=False)) for k, v in table.items()],
                )

            cur.execute("DELETE FROM attendance")
            cur.executemany(
                "INSERT INTO attendance (day, person_id, data) VALUES (?, ?, ?)",
                [(day, pid, json.dumps(entry, ensure_ascii=False))
                 for day, daymap in self._attendance.items()
                 for pid, entry in daymap.items()],
            )
            conn.commit()
        except sqlite3.Error as exc:
            logger.warning("Could not persist identity DB: %s", exc)
            try:
                conn.rollback()
            except sqlite3.Error:
                pass

    def _save_soon(self):
        """Schedule a debounced disk write for high-frequency updates (last_seen /
        attendance); many sightings coalesce into one rewrite every
        _save_debounce_s. The first dirtying schedules the timer and later ones
        ride along, so on-disk staleness is bounded even under a continuous stream.
        Callers hold self._lock."""
        self._dirty = True
        if self._closed or self._flush_timer is not None:
            return
        if self._save_debounce_s <= 0:
            self._save()                      # debounce disabled → write now
            return
        t = threading.Timer(self._save_debounce_s, self._flush_due)
        t.daemon = True
        self._flush_timer = t
        t.start()

    def _flush_due(self):
        """Debounce timer callback: persist if there is still a pending change."""
        with self._lock:
            self._flush_timer = None
            if self._dirty and not self._closed:
                self._save()

    def save(self):
        """Public synchronous flush (maintenance scripts / the recognition
        service / clean shutdown). Writes immediately, regardless of debounce."""
        with self._lock:
            self._save()

    def close(self):
        """Flush any pending debounced write and stop the timer. Call on shutdown
        so the last few seconds of sightings are not lost on a clean exit."""
        with self._lock:
            self._closed = True
            if self._flush_timer is not None:
                self._flush_timer.cancel()
                self._flush_timer = None
            if self._dirty:
                self._save()
            try:
                self._conn.close()
            except sqlite3.Error:
                pass

    def _expire_provisionals(self):
        ttl = self.cfg.provisional_retention_hours * 3600.0
        now = time.time()
        dropped = []
        for pid, r in list(self._records.items()):
            if r.tier == "provisional" and r.status == "active":
                if now - r.last_seen > ttl and now - r.created_at > ttl:
                    dropped.append(pid)
        for pid in dropped:
            self._purge(pid)
        if dropped:
            logger.info("Expired %d stale provisional record(s)", len(dropped))
            self._save()

    # reads
    def get(self, person_id: Optional[str]) -> Optional[PersonRecord]:
        if not person_id:
            return None
        with self._lock:
            r = self._records.get(person_id)
            return r if r and r.status == "active" else None

    def all_active(self) -> List[PersonRecord]:
        with self._lock:
            return [r for r in self._records.values() if r.status == "active"]

    # the deterministic biometric matcher
    def _similarity(self, a: List[float], b: List[float]) -> float:
        """Return a 'higher = more similar' score regardless of metric, so the
        accept/margin logic is uniform. Euclidean distance is negated."""
        if self._metric == "euclidean":
            return -_euclidean(a, b)
        return _cosine(a, b)

    def _accept_sim(self) -> float:
        return -self._accept_threshold if self._metric == "euclidean" else self._accept_threshold

    # vectorized matcher (numpy fast path; same math as the *_py fallbacks)
    @staticmethod
    def _np():
        """Return numpy if importable, else None (so the store works without it)."""
        try:
            import numpy as np
            return np
        except Exception:
            return None

    def _get_index(self, which: str, np, dim: int, metric: str) -> Dict[str, Any]:
        """Build (or return cached) a stacked, pre-normalized embedding matrix for
        fast matching. `which` is "face" or "voice"; caller holds self._lock. The
        cache is keyed on (gallery generation, dim, metric). owner_idx maps each row
        to its person's index in pids, so one np.maximum.at gives the best score per
        person."""
        cache = self._face_index if which == "face" else self._voice_index
        if (cache is not None and cache["gen"] == self._gallery_gen
                and cache["dim"] == dim and cache["metric"] == metric):
            return cache

        vec_attr = "embeddings" if which == "face" else "voice_vectors"
        pids: List[str] = []
        tiers: List[str] = []
        rows: List[List[float]] = []
        owners: List[int] = []
        for r in self._records.values():
            if r.status != "active":
                continue
            person_rows = [v for v in getattr(r, vec_attr)() if len(v) == dim]
            if not person_rows:
                continue
            oi = len(pids)
            pids.append(r.person_id)
            tiers.append(r.tier)
            for v in person_rows:
                rows.append(v)
                owners.append(oi)

        if rows:
            matrix = np.asarray(rows, dtype=np.float64)
            if metric == "cosine":
                norms = np.linalg.norm(matrix, axis=1, keepdims=True)
                norms[norms == 0] = 1.0
                matrix = matrix / norms
            owner_idx = np.asarray(owners, dtype=np.int64)
        else:
            matrix = None
            owner_idx = None

        cache = {
            "gen": self._gallery_gen, "dim": dim, "metric": metric,
            "matrix": matrix, "owner_idx": owner_idx, "pids": pids, "tiers": tiers,
        }
        if which == "face":
            self._face_index = cache
        else:
            self._voice_index = cache
        return cache

    def _vector_match(
        self, which: str, probe: List[float], metric: str,
        accept_thr: float, margin: float, default_tiers: Tuple[str, ...],
        exclude: Optional[str], restrict_tiers: Optional[Tuple[str, ...]],
        reasons: Dict[str, str],
    ) -> Optional[RecognitionResult]:
        """numpy-vectorized best-per-person match. Returns None without numpy
        (caller falls back to the pure-python matcher); same verdict as the *_py
        implementations."""
        np = self._np()
        if np is None:
            return None
        dim = len(probe)
        with self._lock:
            idx = self._get_index(which, np, dim, metric)
            matrix = idx["matrix"]
            if matrix is None:
                return RecognitionResult(reason=reasons["empty"])
            p = np.asarray(probe, dtype=np.float64)
            if metric == "cosine":
                n = float(np.linalg.norm(p)) or 1.0
                sims = matrix @ (p / n)
            else:  # euclidean → negated distance so "higher = more similar"
                diff = matrix - p
                sims = -np.sqrt(np.einsum("ij,ij->i", diff, diff))

            n_people = len(idx["pids"])
            best = np.full(n_people, -np.inf, dtype=np.float64)
            np.maximum.at(best, idx["owner_idx"], sims)

            tiers = restrict_tiers or default_tiers
            for i, (pid, tier) in enumerate(zip(idx["pids"], idx["tiers"])):
                if tier not in tiers or pid == exclude:
                    best[i] = -np.inf

            if not np.isfinite(best).any():
                return RecognitionResult(reason=reasons["empty"])

            order = np.argsort(best)[::-1]
            top_i = int(order[0])
            top_sim = float(best[top_i])
            top_id = idx["pids"][top_i]
            run_id: Optional[str] = None
            run_sim = float("-inf")
            if n_people > 1:
                j = int(order[1])
                if np.isfinite(best[j]):
                    run_id = idx["pids"][j]
                    run_sim = float(best[j])

        accept = -accept_thr if metric == "euclidean" else accept_thr
        margin_ok = (top_sim - run_sim) >= margin
        passed = top_sim >= accept
        res = RecognitionResult(
            person_id=top_id if passed else None,
            similarity=round(top_sim, 4),
            runner_up_id=run_id,
            runner_up_similarity=round(run_sim, 4) if run_id else 0.0,
        )
        if passed and margin_ok:
            res.confident = True
            res.reason = reasons["match"]
        elif passed:
            res.tentative = True
            res.person_id = top_id
            res.reason = reasons["ambiguous"]
        else:
            res.reason = reasons["below"]
        return res

    def recognize(
        self, probe: Optional[List[float]], exclude: Optional[str] = None,
        restrict_tiers: Optional[Tuple[str, ...]] = None,
    ) -> RecognitionResult:
        """Match a probe face embedding against the gallery. See _recognize_py for
        the full contract."""
        if not probe:
            return RecognitionResult(reason="no_probe")
        res = self._vector_match(
            "face", [float(x) for x in probe], self._metric,
            self._accept_threshold, self._ambiguity_margin,
            ("employee", "known", "provisional"), exclude, restrict_tiers,
            {"empty": "no_gallery_embeddings", "match": "match",
             "ambiguous": "ambiguous_margin", "below": "below_threshold"},
        )
        return res if res is not None else self._recognize_py(probe, exclude, restrict_tiers)

    def recognize_voice(
        self, probe: Optional[List[float]], exclude: Optional[str] = None,
        restrict_tiers: Optional[Tuple[str, ...]] = None,
    ) -> RecognitionResult:
        """Match a probe speaker embedding against the gallery. See
        _recognize_voice_py for the contract."""
        if not probe:
            return RecognitionResult(reason="no_probe")
        res = self._vector_match(
            "voice", [float(x) for x in probe], self._voice_metric,
            self._voice_accept_threshold, self._voice_ambiguity_margin,
            ("employee", "known", "provisional", "target_visitor"),
            exclude, restrict_tiers,
            {"empty": "no_voice_gallery", "match": "voice_match",
             "ambiguous": "voice_ambiguous_margin", "below": "voice_below_threshold"},
        )
        return res if res is not None else self._recognize_voice_py(probe, exclude, restrict_tiers)

    def _recognize_py(
        self, probe: Optional[List[float]], exclude: Optional[str] = None,
        restrict_tiers: Optional[Tuple[str, ...]] = None,
    ) -> RecognitionResult:
        """Pure-python face matcher (fallback when numpy is unavailable).

        Returns the best person plus a verdict:
          - confident: top score clears the accept threshold and beats the
            runner-up by the ambiguity margin → safe to bind silently.
          - tentative: matched but the margin is thin → bind softly / let the LLM
            confirm by name, never mint a duplicate.
        Deterministic: same gallery + same probe ⇒ same answer.
        """
        if not probe:
            return RecognitionResult(reason="no_probe")
        probe = _l2_normalize([float(x) for x in probe]) if self._metric == "cosine" else [float(x) for x in probe]
        dim = len(probe)
        tiers = restrict_tiers or ("employee", "known", "provisional")

        best_per_person: List[Tuple[float, str]] = []
        with self._lock:
            for r in self._records.values():
                if r.status != "active" or r.tier not in tiers or r.person_id == exclude:
                    continue
                person_best = None
                for emb in r.embeddings():
                    if len(emb) != dim:
                        continue  # skip vectors from a different backend
                    e = _l2_normalize(emb) if self._metric == "cosine" else emb
                    s = self._similarity(probe, e)
                    if person_best is None or s > person_best:
                        person_best = s
                if person_best is not None:
                    best_per_person.append((person_best, r.person_id))

        if not best_per_person:
            return RecognitionResult(reason="no_gallery_embeddings")

        best_per_person.sort(key=lambda t: t[0], reverse=True)
        top_sim, top_id = best_per_person[0]
        run_sim, run_id = (best_per_person[1] if len(best_per_person) > 1 else (float("-inf"), None))

        accept = self._accept_sim()
        # Margin in native units; for euclidean (negated) the same arithmetic holds.
        margin_ok = (top_sim - run_sim) >= self._ambiguity_margin
        passed = top_sim >= accept

        res = RecognitionResult(
            person_id=top_id if passed else None,
            similarity=round(float(top_sim), 4),
            runner_up_id=run_id,
            runner_up_similarity=round(float(run_sim), 4) if run_id else 0.0,
        )
        if passed and margin_ok:
            res.confident = True
            res.reason = "match"
        elif passed and not margin_ok:
            res.tentative = True
            res.person_id = top_id     # still bind to the best, but softly
            res.reason = "ambiguous_margin"
        else:
            res.reason = "below_threshold"
        return res

    # the voice matcher (audio-side, vision-independent)
    def _recognize_voice_py(
        self, probe: Optional[List[float]], exclude: Optional[str] = None,
        restrict_tiers: Optional[Tuple[str, ...]] = None,
    ) -> RecognitionResult:
        """Pure-python voice matcher (fallback when numpy is unavailable). Same
        contract as recognize(), but over voice_embeddings and the dedicated voice
        matcher params, so it's independent of the face matcher."""
        if not probe:
            return RecognitionResult(reason="no_probe")
        metric = self._voice_metric
        probe = (_l2_normalize([float(x) for x in probe])
                 if metric == "cosine" else [float(x) for x in probe])
        dim = len(probe)
        tiers = restrict_tiers or ("employee", "known", "provisional", "target_visitor")
        accept = (-self._voice_accept_threshold if metric == "euclidean"
                  else self._voice_accept_threshold)

        def sim(a, b):
            return -_euclidean(a, b) if metric == "euclidean" else _cosine(a, b)

        best_per_person: List[Tuple[float, str]] = []
        with self._lock:
            for r in self._records.values():
                if r.status != "active" or r.tier not in tiers or r.person_id == exclude:
                    continue
                person_best = None
                for vec in r.voice_vectors():
                    if len(vec) != dim:
                        continue
                    e = _l2_normalize(vec) if metric == "cosine" else vec
                    s = sim(probe, e)
                    if person_best is None or s > person_best:
                        person_best = s
                if person_best is not None:
                    best_per_person.append((person_best, r.person_id))

        if not best_per_person:
            return RecognitionResult(reason="no_voice_gallery")

        best_per_person.sort(key=lambda t: t[0], reverse=True)
        top_sim, top_id = best_per_person[0]
        run_sim, run_id = (best_per_person[1] if len(best_per_person) > 1 else (float("-inf"), None))

        margin_ok = (top_sim - run_sim) >= self._voice_ambiguity_margin
        passed = top_sim >= accept
        res = RecognitionResult(
            person_id=top_id if passed else None,
            similarity=round(float(top_sim), 4),
            runner_up_id=run_id,
            runner_up_similarity=round(float(run_sim), 4) if run_id else 0.0,
        )
        if passed and margin_ok:
            res.confident = True
            res.reason = "voice_match"
        elif passed and not margin_ok:
            res.tentative = True
            res.person_id = top_id
            res.reason = "voice_ambiguous_margin"
        else:
            res.reason = "voice_below_threshold"
        return res

    def voice_similarity_to(self, person_id: str, probe: Optional[List[float]]) -> Optional[float]:
        """Best 'higher = more similar' voice score between probe and one person's
        stored voiceprints, or None when not comparable. Answers 'is this still the
        same speaker?'."""
        if not probe or not person_id:
            return None
        metric = self._voice_metric
        p = (_l2_normalize([float(x) for x in probe])
             if metric == "cosine" else [float(x) for x in probe])
        dim = len(p)
        with self._lock:
            rec = self._records.get(person_id)
            if not rec or rec.status != "active":
                return None
            best = None
            for vec in rec.voice_vectors():
                if len(vec) != dim:
                    continue
                e = _l2_normalize(vec) if metric == "cosine" else vec
                s = -_euclidean(p, e) if metric == "euclidean" else _cosine(p, e)
                if best is None or s > best:
                    best = s
        return best

    def voice_accept_score(self) -> float:
        """The accept line in 'higher = more similar' units, for callers comparing
        against voice_similarity_to()."""
        return (-self._voice_accept_threshold if self._voice_metric == "euclidean"
                else self._voice_accept_threshold)

    def add_voice_embedding(self, person_id: str, vector: List[float],
                            quality: float = 0.6) -> bool:
        """Attach a fresh voiceprint to a person, capping the per-person count and
        rotating out the weakest."""
        if not vector:
            return False
        with self._lock:
            rec = self._records.get(person_id)
            if not rec or rec.status != "active":
                return False
            rec.voice_embeddings.append({
                "vector": [float(x) for x in vector],
                "quality": float(quality),
                "captured_at": time.time(),
            })
            cap = max(1, self._max_voice_embeddings)
            if len(rec.voice_embeddings) > cap:
                rec.voice_embeddings.sort(
                    key=lambda v: (v.get("quality", 0.0), v.get("captured_at", 0.0)),
                    reverse=True)
                rec.voice_embeddings = rec.voice_embeddings[:cap]
            rec.updated_at = time.time()
            self._save()
        return True

    def gate_enrollment(self, probe: Optional[List[float]]) -> Tuple[bool, RecognitionResult]:
        """Decide whether a face should be enrolled as new. Returns
        (should_enroll, recognition); refuses to enroll when the matcher already has
        any plausible match (confident or tentative), which prevents duplicates."""
        res = self.recognize(probe)
        if res.person_id is not None:          # confident or tentative
            return False, res
        return True, res

    # shortlist (kept for the optional LLM arbitration montage)
    def shortlist(
        self, attributes: Optional[Dict[str, Any]] = None,
        exclude: Optional[str] = None,
    ) -> List[PersonRecord]:
        """Up to shortlist_size candidates ranked by soft-biometric overlap then
        recency/tier. Only used to give the LLM a visual second opinion on
        tentative matches; recognize() is the primary decision."""
        attributes = attributes or {}
        with self._lock:
            pool = [
                r for r in self._records.values()
                if r.status == "active"
                and r.tier in ("employee", "known", "provisional")
                and r.person_id != exclude
                and r.reference_images
            ]
        tier_prior = {"employee": 0.6, "known": 0.5, "provisional": 0.15}
        scored: List[Tuple[float, PersonRecord]] = []
        for r in pool:
            score = self._attr_overlap(attributes, r.attributes)
            score += min(r.interaction_count, 10) * 0.02
            score += tier_prior.get(r.tier, 0.0)
            scored.append((score, r))
        scored.sort(key=lambda t: t[0], reverse=True)
        return [r for _, r in scored[: self.cfg.shortlist_size]]

    @staticmethod
    def _attr_overlap(a: Dict[str, Any], b: Dict[str, Any]) -> float:
        if not a or not b:
            return 0.0
        keys = set(a) & set(b)
        if not keys:
            return 0.0
        match = sum(1 for k in keys if str(a[k]).lower() == str(b[k]).lower())
        return match / len(keys)

    # image helpers (lazy cv2)
    def reference_image_b64(self, person_id: str) -> Optional[str]:
        r = self.get(person_id)
        if not r or not r.reference_images:
            return None
        best = max(r.reference_images, key=_quality_score)
        return self._read_b64(best.get("path", ""))

    def reference_montage_b64(
        self, candidates: List[PersonRecord]
    ) -> Tuple[Optional[str], Dict[str, str]]:
        """Pack one labeled reference face per candidate into a contact sheet,
        handed to the LLM only to arbitrate a tentative match."""
        if not candidates:
            return None, {}
        try:
            import cv2
            import numpy as np
        except Exception:
            return None, {}

        tile = self.cfg.reference_montage_tile_px
        labels = "ABCDEFGHIJ"
        imgs, label_map = [], {}
        for i, r in enumerate(candidates):
            b64 = self.reference_image_b64(r.person_id)
            if not b64:
                continue
            arr = self._decode(b64, cv2, np, tile)
            if arr is None:
                continue
            label = labels[i]
            label_map[label] = r.person_id
            cv2.rectangle(arr, (0, 0), (tile - 1, 26), (20, 20, 20), -1)
            cv2.putText(arr, f"{label}: {r.name or r.person_id[:6]}",
                        (6, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                        (255, 255, 255), 1, cv2.LINE_AA)
            imgs.append(arr)
        if not imgs:
            return None, {}
        cols = min(len(imgs), 4)
        rows = (len(imgs) + cols - 1) // cols
        canvas = np.zeros((rows * tile, cols * tile, 3), dtype=np.uint8)
        for idx, im in enumerate(imgs):
            rr, cc = divmod(idx, cols)
            canvas[rr * tile:(rr + 1) * tile, cc * tile:(cc + 1) * tile] = im
        ok, buf = cv2.imencode(".jpg", canvas)
        if not ok:
            return None, label_map
        return base64.b64encode(buf).decode("utf-8"), label_map

    @staticmethod
    def _decode(b64, cv2, np, tile):
        try:
            raw = np.frombuffer(base64.b64decode(b64), dtype=np.uint8)
            im = cv2.imdecode(raw, cv2.IMREAD_COLOR)
            return cv2.resize(im, (tile, tile)) if im is not None else None
        except Exception:
            return None

    def _read_b64(self, path: str) -> Optional[str]:
        if not path or not os.path.exists(path):
            return None
        try:
            with open(path, "rb") as fh:
                return base64.b64encode(fh.read()).decode("utf-8")
        except OSError:
            return None

    def _write_image(self, person_id: str, b64: str) -> Optional[str]:
            if "," in b64:
                b64 = b64.split(",", 1)[1]
            try:
                data = base64.b64decode(b64)
            except Exception as exc:
                logger.warning("Failed to decode base64 image: %s", exc)
                return None
            fname = f"{person_id}_{int(time.time()*1000)}.jpg"
            path = os.path.join(self._images_dir, fname)
            try:
                with open(path, "wb") as fh:
                    fh.write(data)
                return path
            except OSError as exc:
                logger.warning("Could not write reference image: %s", exc)
                return None

    # writes (all funnel through validated helpers)
    def enroll_provisional(
        self, crop_b64: Optional[str] = None,
        signature: str = "", attributes: Optional[Dict] = None,
        embedding: Optional[List[float]] = None,
        voice_embedding: Optional[List[float]] = None,
    ) -> Optional[str]:
        if not self.cfg.persist_unknowns:
            logger.info("persist_unknowns=False — skipping provisional enroll")
            return None
        pid = "p_" + uuid.uuid4().hex[:10]
        rec = PersonRecord(
            person_id=pid, tier="provisional",
            signature=signature, attributes=attributes or {},
            last_seen=time.time(),
        )
        with self._lock:
            self._records[pid] = rec
            if crop_b64:
                self._append_reference(rec, crop_b64, quality=0.4, embedding=embedding)
            if voice_embedding:
                rec.voice_embeddings.append({
                    "vector": [float(x) for x in voice_embedding],
                    "quality": 0.4, "captured_at": time.time(),
                })
            self._save()
        logger.info("Enrolled provisional %s (%s) emb=%s voice=%s",
                    pid, (signature or "")[:40], "yes" if embedding else "no",
                    "yes" if voice_embedding else "no")
        return pid

    def enroll_employee(
        self, name: str, images_b64: List[str],
        dossier: Optional[Dict] = None, signature: str = "",
        attributes: Optional[Dict] = None,
        embeddings: Optional[List[Optional[List[float]]]] = None,
    ) -> str:
        """Curated enrollment (Control Center). Consent implied by admin action."""
        pid = "e_" + uuid.uuid4().hex[:10]
        rec = PersonRecord(
            person_id=pid, tier="employee", name=name, consent=True,
            signature=signature, attributes=attributes or {},
            last_seen=time.time(),
        )
        for field_name, value in (dossier or {}).items():
            if field_name in ALLOWED_DOSSIER_FIELDS:
                setattr(rec, field_name, value)
        embeddings = embeddings or []
        with self._lock:
            self._records[pid] = rec
            for i, b64 in enumerate(images_b64):
                emb = embeddings[i] if i < len(embeddings) else None
                self._append_reference(rec, b64, quality=0.9, embedding=emb)
            self._save()
        logger.info("Enrolled employee %s as %s (%d ref images)", pid, name, len(images_b64))
        return pid

    def add_embedding(self, person_id: str, embedding: List[float], crop_b64: Optional[str] = None,
                      quality: float = 0.6) -> bool:
        """Online enrichment: attach a fresh, confidently-matched vector (and
        optionally its crop) to a known person so the gallery improves over time."""
        with self._lock:
            rec = self._records.get(person_id)
            if not rec or rec.status != "active":
                return False
            if crop_b64:
                self._append_reference(rec, crop_b64, quality=quality, embedding=embedding)
            else:
                # store an embedding-only pseudo-reference (no image on disk)
                rec.reference_images.append(asdict(ReferenceImage(
                    path="", quality=quality, embedding=embedding)))
                self._cap_references(rec)
            rec.updated_at = time.time()
            self._save()
        return True

    def _append_reference(self, rec: PersonRecord, b64: str, quality: float,
                          embedding: Optional[List[float]] = None):
        path = self._write_image(rec.person_id, b64)
        if not path:
            return
        rec.reference_images.append(
            asdict(ReferenceImage(path=path, quality=quality, embedding=embedding))
        )
        self._cap_references(rec)
        rec.updated_at = time.time()

    def _cap_references(self, rec: PersonRecord):
        """Rotate out the weakest references beyond the cap, but never discard
        the last embedding-bearing reference (matching must keep working)."""
        cap = self.cfg.max_reference_images
        if len(rec.reference_images) <= cap:
            return
        rec.reference_images.sort(key=_quality_score, reverse=True)
        keep, drop = rec.reference_images[:cap], rec.reference_images[cap:]
        # Guarantee at least one embedding survives.
        if not any(r.get("embedding") for r in keep):
            embd = next((r for r in drop if r.get("embedding")), None)
            if embd is not None:
                keep[-1], = (embd,)  # swap weakest kept for an embedding-bearing one
        for stale in drop:
            if stale in keep:
                continue
            p = stale.get("path", "")
            if p:
                try:
                    os.remove(p)
                except OSError:
                    pass
        rec.reference_images = keep

    def newest_image_age(self, person_id: str) -> Optional[float]:
        """Seconds since this person's most recent ON-DISK reference photo was
        captured. ``None`` when they have no stored image at all (treat as 'needs
        a photo'). Embedding-only pseudo-references (no path) are ignored."""
        with self._lock:
            rec = self._records.get(person_id)
            if not rec:
                return None
            stamps = [r.get("captured_at", 0.0)
                      for r in rec.reference_images if r.get("path")]
        if not stamps:
            return None
        return max(0.0, time.time() - max(stamps))

    def touch_seen(self, person_id: str):
        with self._lock:
            r = self._records.get(person_id)
            if r:
                r.last_seen = time.time()
                r.interaction_count += 1
                self._save_soon()   # per-sighting bump — debounced, not durable-now

    def _purge(self, person_id: str):
        rec = self._records.pop(person_id, None)
        if not rec:
            return
        for ref in rec.reference_images:
            p = ref.get("path", "")
            if p:
                try:
                    os.remove(p)
                except OSError:
                    pass

    # duplicate cleanup (repairs a gallery the old code polluted)
    def auto_merge_duplicates(self, sim_threshold: Optional[float] = None) -> List[Tuple[str, str]]:
        """Collapse provisional records whose faces match each other above a
        (slightly stricter) threshold. Curated employee/known records are never
        auto-merged. Returns the (src, dst) pairs merged."""
        thr = sim_threshold if sim_threshold is not None else (self._accept_threshold +
                                                               max(self._ambiguity_margin, 0.04))
        merges: List[Tuple[str, str]] = []
        with self._lock:
            provis = [r for r in self._records.values()
                      if r.status == "active" and r.tier == "provisional" and r.has_embeddings()]
            # Compare each provisional against curated + earlier provisionals.
            anchors = [r for r in self._records.values()
                       if r.status == "active" and r.tier in ("employee", "known") and r.has_embeddings()]
            provis.sort(key=lambda r: r.created_at)  # keep the oldest as the survivor
            survivors = list(anchors)
            for cand in provis:
                target = self._best_existing_match(cand, survivors, thr)
                if target is not None:
                    self._merge(cand.person_id, target.person_id)
                    merges.append((cand.person_id, target.person_id))
                else:
                    survivors.append(cand)
            if merges:
                self._save()
        return merges

    def _best_existing_match(self, cand: PersonRecord, pool: List[PersonRecord],
                             thr: float) -> Optional[PersonRecord]:
        cand_embs = [(_l2_normalize(e) if self._metric == "cosine" else e) for e in cand.embeddings()]
        accept = -thr if self._metric == "euclidean" else thr
        best, best_sim = None, float("-inf")
        for other in pool:
            if other.person_id == cand.person_id:
                continue
            for oe in other.embeddings():
                oe = _l2_normalize(oe) if self._metric == "cosine" else oe
                for ce in cand_embs:
                    if len(ce) != len(oe):
                        continue
                    s = self._similarity(ce, oe)
                    if s > best_sim:
                        best, best_sim = other, s
        return best if best is not None and best_sim >= accept else None

    # the validated action dispatcher (LLM -> store)
    def execute_actions(
        self, actions: List[Dict[str, Any]], context: Dict[str, Any]
    ) -> List[str]:
        """Execute a list of LLM-proposed actions, with strict whitelisting.

        ``context`` carries turn-scoped material the model can't safely pass
        itself: the resolved ``person_id`` (if any), a fresh face ``crop_b64``,
        the recognition ``confidence``, and the face ``embedding``.
        """
        applied: List[str] = []
        if not isinstance(actions, list):
            return applied

        person_id = context.get("person_id")
        crop_b64 = context.get("crop_b64")
        embedding = context.get("embedding")
        confidence = float(context.get("confidence", 0.0))

        with self._lock:
            for raw in actions:
                if not isinstance(raw, dict):
                    continue
                verb = raw.get("action")
                if verb not in ALLOWED_ACTIONS:
                    continue

                if verb == "enroll_provisional":
                    # Gate even an explicit model request behind the matcher so
                    # the LLM can't force a duplicate of an existing person.
                    should, res = self.gate_enrollment(embedding)
                    if not should and res.person_id:
                        applied.append(f"enroll_skipped_match:{res.person_id}")
                        continue
                    pid = self.enroll_provisional(
                        crop_b64=crop_b64,
                        signature=context.get("signature", ""),
                        attributes=context.get("attributes"),
                        embedding=embedding,
                    )
                    if pid:
                        applied.append(f"enroll_provisional:{pid}")

                elif verb == "attach_reference_image":
                    rec = self._records.get(person_id) if person_id else None
                    if rec and crop_b64 and confidence >= self.cfg.high_confidence:
                        # Quality drives which reference shows as the profile photo;
                        # a user-requested update passes a high ref_quality so the
                        # new shot becomes primary.
                        q = float(context.get("ref_quality", 0.6))
                        self._append_reference(rec, crop_b64, quality=q, embedding=embedding)
                        applied.append(f"attach_reference:{person_id}")

                elif verb == "promote_to_known":
                    rec = self._records.get(person_id) if person_id else None
                    if rec and rec.tier == "provisional":
                        if self.cfg.require_consent_to_promote and not raw.get("consent"):
                            applied.append("promote_blocked:needs_consent")
                        else:
                            rec.tier = "known"
                            rec.consent = True
                            rec.updated_at = time.time()
                            applied.append(f"promote:{person_id}")

                elif verb == "merge":
                    src, dst = raw.get("src"), raw.get("dst") or person_id
                    if src in self._records and dst in self._records and src != dst:
                        self._merge(src, dst)
                        applied.append(f"merge:{src}->{dst}")

                elif verb == "update_dossier":
                    rec = self._records.get(person_id) if person_id else None
                    fields = raw.get("fields") or {}
                    if rec and isinstance(fields, dict):
                        wrote = []
                        for k, v in fields.items():
                            if k in ALLOWED_DOSSIER_FIELDS and v not in (None, ""):
                                setattr(rec, k, v)
                                wrote.append(k)
                        if wrote:
                            rec.updated_at = time.time()
                            applied.append(f"update_dossier:{person_id}:{','.join(wrote)}")

                elif verb == "append_memory":
                    rec = self._records.get(person_id) if person_id else None
                    note = (raw.get("text") or context.get("memory_note") or "").strip()
                    if rec and note and confidence >= self.cfg.high_confidence:
                        rec.memory_notes.append(note)
                        rec.memory_notes = rec.memory_notes[-_MAX_MEMORY_NOTES:]
                        rec.updated_at = time.time()
                        applied.append(f"append_memory:{person_id}")

                elif verb == "forget":
                    target = raw.get("person_id") or person_id
                    if target in self._records:
                        self._records[target].status = "forgotten"
                        self._records[target].name = ""
                        self._records[target].memory_notes = []
                        self._purge(target)
                        applied.append(f"forget:{target}")

            if applied:
                self._save()
        if applied:
            logger.info("Identity actions applied: %s", applied)
        return applied

    def _merge(self, src: str, dst: str):
        s, d = self._records[src], self._records[dst]
        # Prefer keeping curated dossier on the destination; fill blanks from src.
        for f in ALLOWED_DOSSIER_FIELDS:
            if not getattr(d, f, "") and getattr(s, f, ""):
                setattr(d, f, getattr(s, f))
        d.memory_notes = (d.memory_notes + s.memory_notes)[-_MAX_MEMORY_NOTES:]
        d.reference_images.extend(s.reference_images)
        d.interaction_count += s.interaction_count
        d.last_seen = max(d.last_seen, s.last_seen)
        if s.consent:
            d.consent = True
        # employee/known tier wins over provisional.
        rank = {"employee": 3, "known": 2, "provisional": 1}
        if rank.get(s.tier, 0) > rank.get(d.tier, 0):
            d.tier = s.tier
        self._cap_references(d)
        d.updated_at = time.time()
        self._records.pop(src, None)

    # dashboard snapshot (secret-free)
    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            active = [r for r in self._records.values() if r.status == "active"]
            return {
                "total": len(self._records),
                "employees": sum(1 for r in self._records.values() if r.tier == "employee"),
                "known": sum(1 for r in self._records.values() if r.tier == "known"),
                "provisional": sum(1 for r in self._records.values() if r.tier == "provisional"),
                "with_embeddings": sum(1 for r in active if r.has_embeddings()),
                "with_voiceprints": sum(1 for r in active if r.has_voice()),
                "matcher": {"backend": self._embedding_backend, "metric": self._metric,
                            "threshold": self._accept_threshold, "dim": self._embedding_dim},
                "voice_matcher": {"backend": self._voice_backend, "metric": self._voice_metric,
                                  "threshold": self._voice_accept_threshold,
                                  "dim": self._voice_dim},
                "people": [
                    {
                        "person_id": r.person_id, "tier": r.tier, "name": r.name,
                        "role": r.role, "interactions": r.interaction_count,
                        "references": len(r.reference_images),
                        "embeddings": len(r.embeddings()),
                        "voiceprints": len(r.voice_vectors()),
                        "memory_notes": len(r.memory_notes),
                    }
                    for r in active
                ],
            }



    def people_for_dashboard(self, q: Optional[str] = None) -> List[Dict[str, Any]]:
        q = (q or "").strip().lower()
        out = []
        with self._lock:
            active = [r for r in self._records.values() if r.status == "active"]

        for r in active:
            if q:
                match = (
                    q in r.name.lower() or 
                    q in r.role.lower() or 
                    q in r.department.lower() or 
                    q in r.person_id.lower()
                )
                if not match:
                    continue

            out.append({
                "person_id": r.person_id,
                "tier": r.tier,
                "name": r.name,
                "role": r.role,
                "department": r.department,
                "pronouns": r.pronouns,
                "language_pref": r.language_pref,
                "relationship": r.relationship,
                "greeting": r.greeting,
                "dos_donts": r.dos_donts,
                "topics_of_interest": r.topics_of_interest,
                "signature": r.signature,
                "interaction_count": r.interaction_count,
                "last_seen": r.last_seen,
                "created_at": r.created_at,
                "updated_at": r.updated_at,
                "reference_count": len(r.reference_images),
                "has_embeddings": r.has_embeddings(),
                "profile_image": (f"{r.person_id}.jpg"
                                  if any(ref.get("path") for ref in r.reference_images)
                                  else ""),
            })
        out.sort(key=lambda x: x.get("last_seen", 0), reverse=True)
        return out

    def iter_profiles(self) -> List[Dict[str, Any]]:
        """Lightweight, secret-free snapshot of every active person, used by the
        analytics engine for mood aggregation. Returns independent copies of the
        mutable fields (``attributes`` / ``memory_notes``) so the caller cannot
        disturb the live gallery. Empty list when no one is enrolled yet."""
        out: List[Dict[str, Any]] = []
        with self._lock:
            for r in self._records.values():
                if r.status != "active":
                    continue
                out.append({
                    "person_id": r.person_id,
                    "tier": r.tier,
                    "name": r.name,
                    "role": r.role,
                    "department": r.department,
                    "last_seen": r.last_seen,
                    "interaction_count": r.interaction_count,
                    "attributes": dict(r.attributes or {}),
                    "memory_notes": list(r.memory_notes or []),
                })
        return out

    def best_reference_path(self, person_id: str) -> Optional[str]:
        """Absolute path to the highest-quality stored photo for a person (one
        that actually exists on disk), or None. Used by the dashboard image route.
        """
        with self._lock:
            rec = self._records.get(person_id)
            if not rec:
                return None
            refs = sorted((r for r in rec.reference_images if r.get("path")),
                          key=_quality_score, reverse=True)
        for r in refs:
            p = r.get("path", "")
            if p and os.path.exists(p):
                return p
        return None

    def add_person_manual(self, data: Dict[str, Any], embedding: Optional[List[float]] = None) -> Optional[str]:
        name = (data.get("name") or "").strip()
        if not name:
            return None

        tier = data.get("tier") or "employee"
        prefix = {"employee": "e_", "known": "k_",
                  "target_visitor": "t_"}.get(tier, "p_")
        pid = prefix + uuid.uuid4().hex[:10]

        rec = PersonRecord(
            person_id=pid,
            tier=tier,
            name=name,
            role=(data.get("role") or "").strip(),
            department=(data.get("department") or "").strip(),
            pronouns=(data.get("pronouns") or "").strip(),
            language_pref=data.get("language_pref") or "fa",
            relationship=(data.get("relationship") or "").strip(),
            greeting=(data.get("greeting") or "").strip(),
            dos_donts=(data.get("dos_donts") or "").strip(),
            topics_of_interest=data.get("topics_of_interest") or [],
            consent=True,
            last_seen=time.time()
        )

        with self._lock:
            self._records[pid] = rec
            img_b64 = data.get("image_base64") or ""
            if img_b64:
                if "," in img_b64:
                    img_b64 = img_b64.split(",", 1)[1]
                self._append_reference(rec, img_b64, quality=0.8, embedding=embedding)
            self._save()

        logger.info("Manually added person %s (%s) from dashboard", pid, name)
        return pid
    
    # product campaigns (CRUD + activation)
    def add_product(self, name: str, pitch_constraints: str,
                    form_fields: Optional[List[str]] = None,
                    sms_template: str = "", notify_number: str = "") -> str:
        """Register a new product/offering campaign. Inactive by default; activate
        it explicitly via :meth:`set_active_product`."""
        with self._lock:
            prod_id = "prod_" + uuid.uuid4().hex[:10]
            self._products[prod_id] = {
                "id": prod_id,
                "name": name,
                "pitch_constraints": pitch_constraints,
                # Fields the lead-capture form collects.
                "form_fields": list(form_fields) if form_fields else ["name", "phone"],
                # Confirmation SMS to the applicant; supports {name}/{campaign}.
                "sms_template": (sms_template or "").strip(),
                # Operator notified on a new lead; empty → sms.default_notify_number.
                "notify_number": (notify_number or "").strip(),
                "is_active": False,
                "created_at": time.time(),
            }
            self._save()
            logger.info("Added product campaign %s (%s)", prod_id, name)
            return prod_id

    def set_active_product(self, product_id: Optional[str]) -> bool:
        """Make exactly one campaign active (None deactivates all). Mutually
        exclusive, so the orchestrator only ever pitches one offering at a time."""
        with self._lock:
            for pid, prod in self._products.items():
                prod["is_active"] = (pid == product_id)
            self._save()
            logger.info("Active product set to %s", product_id or "(none)")
            return True

    def get_active_product(self) -> Optional[Dict[str, Any]]:
        """The currently active campaign, or ``None`` when none is active."""
        with self._lock:
            return next((dict(p) for p in self._products.values()
                         if p.get("is_active")), None)

    def list_products(self) -> List[Dict[str, Any]]:
        """All campaigns, newest first (independent copies)."""
        with self._lock:
            return sorted((dict(p) for p in self._products.values()),
                          key=lambda x: x.get("created_at", 0), reverse=True)

    def get_product(self, product_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            p = self._products.get(product_id)
            return dict(p) if p else None

    # lead capture
    def add_lead(self, contact_info: Dict[str, str], product_id: str,
                 person_id: Optional[str] = None) -> str:
        """Persist a captured lead. The intent score rises with how many contact
        fields are filled."""
        with self._lock:
            lead_id = "lead_" + uuid.uuid4().hex[:10]

            filled_fields = sum(1 for v in (contact_info or {}).values()
                                if str(v).strip())
            intent_score = min(40 + (filled_fields * 15), 100)
            status = ("hot" if intent_score >= 70
                      else "warm" if intent_score >= 50 else "cold")

            self._leads[lead_id] = {
                "lead_id": lead_id,
                "person_id": person_id or "",
                "contact_info": dict(contact_info or {}),
                "product_id": product_id,
                "intent_score": intent_score,
                "status": status,
                "timestamp": time.time(),
            }
            self._save()
            logger.info("Captured lead %s for product %s (%s, score=%d)",
                        lead_id, product_id, status, intent_score)
            return lead_id

    def list_leads(self) -> List[Dict[str, Any]]:
        """All captured leads, newest first (independent copies)."""
        with self._lock:
            return sorted((dict(l) for l in self._leads.values()),
                          key=lambda x: x.get("timestamp", 0), reverse=True)

    def person_has_lead(self, person_id: str, product_id: str) -> bool:
        """True if this person already captured a lead for this campaign, so the
        avatar stops re-pitching it."""
        if not person_id or not product_id:
            return False
        with self._lock:
            return any(l.get("person_id") == person_id and
                       l.get("product_id") == product_id
                       for l in self._leads.values())

    # daily attendance (defined users only)
    def mark_attendance(self, person_id: str, source: str = "camera") -> bool:
        """Record that a defined user was seen today. Idempotent per local day:
        later sightings bump last_seen/count and add the source tag. No-op for
        unknown/provisional/inactive records, so the caller can fire it broadly."""
        with self._lock:
            rec = self._records.get(person_id)
            if not rec or rec.status != "active" or rec.tier not in ATTENDANCE_TIERS:
                return False
            day = datetime.now().strftime("%Y-%m-%d")          # local calendar day
            now = time.time()
            daymap = self._attendance.setdefault(day, {})
            entry = daymap.get(person_id)
            if entry is None:
                entry = {"person_id": person_id, "first_seen": now,
                         "last_seen": now, "count": 0, "sources": []}
                daymap[person_id] = entry
            entry["last_seen"] = now
            entry["count"] += 1
            if source and source not in entry["sources"]:
                entry["sources"].append(source)
            self._save_soon()   # per-sighting attendance bump — debounced
            return True

    def attendance_roster(self, day: Optional[str] = None) -> Dict[str, Any]:
        """Today's (or a given day's) roster: every defined user plus a present
        flag and their sighting record. Present users sort first, then by name."""
        with self._lock:
            day = day or datetime.now().strftime("%Y-%m-%d")
            seen = dict(self._attendance.get(day, {}))
            defined = [r for r in self._records.values()
                       if r.status == "active" and r.tier in ATTENDANCE_TIERS]
            roster = []
            for r in defined:
                e = seen.get(r.person_id)
                roster.append({
                    "person_id": r.person_id, "name": r.name, "role": r.role,
                    "department": r.department, "tier": r.tier,
                    "present": bool(e),
                    "first_seen": (e or {}).get("first_seen", 0),
                    "last_seen": (e or {}).get("last_seen", 0),
                    "count": (e or {}).get("count", 0),
                    "sources": (e or {}).get("sources", []),
                    "profile_image": (f"{r.person_id}.jpg"
                                      if any(ref.get("path") for ref in r.reference_images)
                                      else ""),
                    "updated_at": r.updated_at,
                })
            roster.sort(key=lambda x: (not x["present"], x["name"] or x["person_id"]))
            return {"date": day, "present": sum(1 for x in roster if x["present"]),
                    "total": len(roster), "roster": roster}

    def attendance_history(self, days: int = 7) -> Dict[str, Any]:
        """A people × days matrix for the attendance log view. Newest day last."""
        with self._lock:
            day_keys = [(datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
                        for i in range(days - 1, -1, -1)]
            defined = [r for r in self._records.values()
                       if r.status == "active" and r.tier in ATTENDANCE_TIERS]
            people = []
            for r in defined:
                row = {"person_id": r.person_id, "name": r.name, "role": r.role,
                       "tier": r.tier, "days": {}}
                for d in day_keys:
                    e = self._attendance.get(d, {}).get(r.person_id)
                    row["days"][d] = {"present": bool(e),
                                      "first_seen": (e or {}).get("first_seen", 0)}
                people.append(row)
            people.sort(key=lambda x: x["name"] or x["person_id"])
            return {"days": day_keys, "people": people}

    # service-request access codes (tokens) + SMS request log
    # Editable fields for an access code; image_path is managed internally.
    _CODE_FIELDS = ("token", "title", "details", "notes", "notify_number")

    @staticmethod
    def _public_code(code: Dict[str, Any]) -> Dict[str, Any]:
        """Guest-facing projection of a code; never leaks notes / notify_number."""
        return {
            "code_id": code.get("code_id"),
            "token": code.get("token"),
            "title": code.get("title", ""),
            "details": code.get("details", ""),
            "has_image": bool(code.get("image_path")),
            "image": (f"{code.get('code_id')}.jpg" if code.get("image_path") else ""),
        }

    def _token_taken(self, token: str, exclude_id: Optional[str] = None) -> bool:
        t = (token or "").strip().lower()
        for cid, c in self._access_codes.items():
            if cid == exclude_id:
                continue
            if (c.get("token") or "").strip().lower() == t:
                return True
        return False

    def add_access_code(self, data: Dict[str, Any],
                        image_b64: Optional[str] = None) -> Optional[str]:
        """Create a new access code. Returns the code_id, or None when the token
        is empty or already in use (the caller maps None → a 400/409)."""
        token = (data.get("token") or "").strip()
        if not token:
            return None
        with self._lock:
            if self._token_taken(token):
                return None
            code_id = "code_" + uuid.uuid4().hex[:10]
            code = {
                "code_id": code_id,
                "token": token,
                "title": (data.get("title") or "").strip(),
                "details": (data.get("details") or "").strip(),
                "notes": (data.get("notes") or "").strip(),
                "notify_number": (data.get("notify_number") or "").strip(),
                "active": bool(data.get("active", True)),
                "image_path": "",
                "usage_count": 0,
                "last_used": 0.0,
                "created_at": time.time(),
                "updated_at": time.time(),
            }
            self._access_codes[code_id] = code
            if image_b64:
                path = self._write_image(code_id, image_b64)
                if path:
                    code["image_path"] = path
            self._save()
            logger.info("Added access code %s (token=%s)", code_id, token)
            return code_id

    def update_access_code(self, code_id: str, data: Dict[str, Any],
                           image_b64: Optional[str] = None) -> bool:
        """Patch a code's whitelisted fields (and optionally replace its image).
        Returns False if the code is missing or the new token collides."""
        with self._lock:
            code = self._access_codes.get(code_id)
            if not code:
                return False
            if "token" in data:
                new_token = (data.get("token") or "").strip()
                if not new_token or self._token_taken(new_token, exclude_id=code_id):
                    return False
            for f in self._CODE_FIELDS:
                if f in data and data[f] is not None:
                    code[f] = str(data[f]).strip() if isinstance(data[f], str) else data[f]
            if "active" in data:
                code["active"] = bool(data["active"])
            if image_b64:
                old = code.get("image_path") or ""
                path = self._write_image(code_id, image_b64)
                if path:
                    code["image_path"] = path
                    if old and old != path:
                        try:
                            os.remove(old)
                        except OSError:
                            pass
            code["updated_at"] = time.time()
            self._save()
            logger.info("Updated access code %s", code_id)
            return True

    def delete_access_code(self, code_id: str) -> bool:
        """Delete a code and unlink its image. Submitted requests are retained."""
        with self._lock:
            code = self._access_codes.pop(code_id, None)
            if not code:
                return False
            p = code.get("image_path") or ""
            if p:
                try:
                    os.remove(p)
                except OSError:
                    pass
            self._save()
            logger.info("Deleted access code %s", code_id)
            return True

    def list_access_codes(self) -> List[Dict[str, Any]]:
        """All codes for the admin console, newest first (independent copies)."""
        with self._lock:
            out = []
            for c in self._access_codes.values():
                d = dict(c)
                d["has_image"] = bool(c.get("image_path"))
                d.pop("image_path", None)        # path is internal; serve via route
                out.append(d)
        out.sort(key=lambda x: x.get("created_at", 0), reverse=True)
        return out

    def public_active_codes(self, limit: int = 12) -> List[Dict[str, Any]]:
        """Avatar-facing list of active codes (title/details only, newest first).
        Narrower than _public_code: omits the token (the avatar must never echo a
        guest's code) and the admin-only fields. Injected into the turn prompt."""
        with self._lock:
            active = [c for c in self._access_codes.values() if c.get("active", True)]
        active.sort(key=lambda c: c.get("created_at", 0), reverse=True)
        return [
            {
                "title": (c.get("title") or "").strip(),
                "details": (c.get("details") or "").strip(),
                "has_image": bool(c.get("image_path")),
            }
            for c in active[: max(0, int(limit))]
        ]

    def get_code_by_token(self, token: str) -> Optional[Dict[str, Any]]:
        """Public-safe lookup of an ACTIVE code by token (case-insensitive)."""
        t = (token or "").strip().lower()
        if not t:
            return None
        with self._lock:
            for c in self._access_codes.values():
                if (c.get("token") or "").strip().lower() == t and c.get("active", True):
                    return self._public_code(c)
        return None

    def _resolve_code(self, token: str) -> Optional[Dict[str, Any]]:
        """Internal full-record lookup of an active code (incl. notify_number)."""
        t = (token or "").strip().lower()
        with self._lock:
            for c in self._access_codes.values():
                if (c.get("token") or "").strip().lower() == t and c.get("active", True):
                    return dict(c)
        return None

    def best_code_image_path(self, code_id: str) -> Optional[str]:
        """Absolute path to a code's image (if present on disk) for the route."""
        with self._lock:
            code = self._access_codes.get(code_id)
            p = (code or {}).get("image_path") or ""
        return p if p and os.path.exists(p) else None

    def record_sms_request(self, token: str, code_id: str, message: str,
                           guest_mobile: str = "", status: str = "sent",
                           provider_result: Optional[Dict[str, Any]] = None) -> str:
        """Persist a submitted request and bump the code's usage counters. The
        provider result is sanitised (ids + error only)."""
        with self._lock:
            req_id = "req_" + uuid.uuid4().hex[:10]
            pr = provider_result or {}
            self._sms_requests[req_id] = {
                "request_id": req_id,
                "token": token,
                "code_id": code_id or "",
                "message": (message or "").strip(),
                "guest_mobile": (guest_mobile or "").strip(),
                "status": status,
                "provider_message_ids": pr.get("message_ids", []),
                "provider_error": pr.get("error"),
                "timestamp": time.time(),
            }
            code = self._access_codes.get(code_id) if code_id else None
            if code:
                code["usage_count"] = int(code.get("usage_count", 0)) + 1
                code["last_used"] = time.time()
            self._save()
            logger.info("Recorded SMS request %s (token=%s, status=%s)",
                        req_id, token, status)
            return req_id

    def list_sms_requests(self, limit: int = 200) -> List[Dict[str, Any]]:
        """Submitted requests, newest first, enriched with the code's title."""
        with self._lock:
            titles = {cid: c.get("title", "") for cid, c in self._access_codes.items()}
            rows = []
            for r in self._sms_requests.values():
                d = dict(r)
                d["code_title"] = titles.get(r.get("code_id"), "")
                rows.append(d)
        rows.sort(key=lambda x: x.get("timestamp", 0), reverse=True)
        return rows[: max(1, int(limit or 200))]

    # manual target visitors (pre-registered, no biometrics yet)
    def target_visitors(self) -> List[Dict[str, Any]]:
        """Active records pre-registered as expected VIP visitors that still lack a
        face embedding. Injected into the turn prompt as a watchlist so the avatar
        can bind a face when one introduces themselves."""
        with self._lock:
            return [
                {"person_id": r.person_id, "name": r.name, "role": r.role,
                 "relationship": r.relationship, "department": r.department}
                for r in self._records.values()
                if r.status == "active" and r.tier == "target_visitor"
                and not r.has_embeddings()
            ]

    def bind_face_to_existing_profile(self, person_id: str, crop_b64: str,
                                      embedding: List[float]) -> bool:
        """Elevate a manual text-only profile to a biometric one: append the
        captured crop + embedding and promote the record to a durable `known`."""
        with self._lock:
            rec = self._records.get(person_id)
            if not rec or rec.status != "active":
                return False
            self._append_reference(rec, crop_b64, quality=0.85, embedding=embedding)
            rec.tier = "known"          # transition from target_visitor → known
            rec.consent = True
            rec.updated_at = time.time()
            self._save()
            logger.info("Bound a face to pre-registered profile %s (%s) → known",
                        person_id, rec.name or "")
            return True

    def embedding_backfill_targets(self) -> List[Tuple[str, str]]:
        """(person_id, image_path) for every active record with a photo on disk
        but no usable embedding yet. Used at startup to repair records whose
        embedding wasn't generated at enroll time."""
        out: List[Tuple[str, str]] = []
        with self._lock:
            for pid, rec in self._records.items():
                if rec.status != "active" or rec.has_embeddings():
                    continue
                for ref in rec.reference_images:
                    p = ref.get("path", "")
                    if p and os.path.exists(p):
                        out.append((pid, p))
                        break
        return out