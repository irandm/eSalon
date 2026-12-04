"""
Conversation archive store — durable, searchable chat transcripts.

The persistence layer behind the dashboard's Chat Archives page (GET
/api/conversations[/<id>]): a SQLite database (a conversations row + a child
messages table keyed by person/session id) plus a small in-memory index for fast
listing/search. Stdlib-only (sqlite3 + threading).

The returned shape matches what index.html consumes:

    conversation = {
        "conversation_id", "person_id", "person_name", "person_role",
        "started_at", "ended_at", "summary", "turn_count",
        "messages": [{"role": "user"|"assistant", "text": str, "ts": epoch}],
    }
"""

from __future__ import annotations

import os
import json
import time
import sqlite3
import logging
import threading
from typing import Any, Dict, List, Optional

from . import db

logger = logging.getLogger("rasa.archive")

_MAX_MESSAGES_PER_CONV = 500

# Scalar columns of the ``conversations`` table (``messages`` live in their own
# child table). ``session_ids`` is JSON-encoded into a single column.
_CONV_COLUMNS = [
    "conversation_id", "person_id", "person_name", "person_role",
    "started_at", "ended_at", "summary", "turn_count", "session_ids",
]


class ArchiveStore:
    """Thread-safe, SQLite-backed store of conversation transcripts."""

    def __init__(self, archive_dir: str):
        self._dir = archive_dir
        os.makedirs(self._dir, exist_ok=True)
        self._db_path = os.path.join(self._dir, "conversations.db")
        self._lock = threading.RLock()
        # conversation_id -> conversation dict (full, incl. messages). The whole
        # archive is held in memory (the dashboard keeps a live index); SQLite is
        # the durable backing store, with one row per conversation plus a child
        # ``messages`` table keyed/ordered by (conversation_id, seq).
        self._convs: Dict[str, Dict[str, Any]] = {}
        self._conn = db.connect(self._db_path)
        self._init_schema()
        self._load_all()
        logger.info("ArchiveStore ready: %d conversation(s) at %s",
                    len(self._convs), self._db_path)

    # schema
    def _init_schema(self):
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                conversation_id TEXT PRIMARY KEY,
                person_id TEXT, person_name TEXT, person_role TEXT,
                started_at REAL, ended_at REAL, summary TEXT,
                turn_count INTEGER, session_ids TEXT
            );
            CREATE TABLE IF NOT EXISTS messages (
                conversation_id TEXT NOT NULL,
                seq INTEGER NOT NULL,
                role TEXT, text TEXT, ts REAL,
                PRIMARY KEY (conversation_id, seq)
            );
            """
        )
        self._conn.commit()

    # load / save
    def _load_all(self):
        conn = self._conn
        for c in conn.execute(f"SELECT {', '.join(_CONV_COLUMNS)} FROM conversations"):
            cid = c["conversation_id"]
            try:
                sids = json.loads(c["session_ids"]) if c["session_ids"] else []
            except (TypeError, json.JSONDecodeError):
                sids = []
            msgs = [
                {"role": m["role"], "text": m["text"], "ts": m["ts"]}
                for m in conn.execute(
                    "SELECT role, text, ts FROM messages "
                    "WHERE conversation_id = ? ORDER BY seq", (cid,)
                )
            ]
            self._convs[cid] = {
                "conversation_id": cid,
                "person_id": c["person_id"] or "",
                "person_name": c["person_name"] or "",
                "person_role": c["person_role"] or "",
                "started_at": c["started_at"] or 0,
                "ended_at": c["ended_at"] or 0,
                "summary": c["summary"] or "",
                "turn_count": c["turn_count"] or 0,
                "messages": msgs,
                "session_ids": sids if isinstance(sids, list) else [],
            }

    def _save(self, cv: Dict[str, Any]):
        """Upsert one conversation and replace its message rows (one transaction)."""
        cid = cv["conversation_id"]
        conn = self._conn
        try:
            with self._lock:
                cur = conn.cursor()
                cur.execute(
                    f"INSERT OR REPLACE INTO conversations "
                    f"({', '.join(_CONV_COLUMNS)}) "
                    f"VALUES ({', '.join('?' * len(_CONV_COLUMNS))})",
                    (
                        cid, cv.get("person_id", ""), cv.get("person_name", ""),
                        cv.get("person_role", ""), cv.get("started_at", 0),
                        cv.get("ended_at", 0), cv.get("summary", ""),
                        cv.get("turn_count", 0),
                        json.dumps(cv.get("session_ids", []), ensure_ascii=False),
                    ),
                )
                cur.execute("DELETE FROM messages WHERE conversation_id = ?", (cid,))
                cur.executemany(
                    "INSERT INTO messages (conversation_id, seq, role, text, ts) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [(cid, i, m.get("role"), m.get("text"), m.get("ts"))
                     for i, m in enumerate(cv.get("messages", []))],
                )
                conn.commit()
        except sqlite3.Error as exc:
            logger.warning("Could not persist conversation %s: %s", cid, exc)
            try:
                conn.rollback()
            except sqlite3.Error:
                pass

    def _delete(self, conversation_id: str):
        """Remove a conversation and its messages from the database."""
        conn = self._conn
        try:
            with self._lock:
                conn.execute("DELETE FROM messages WHERE conversation_id = ?",
                             (conversation_id,))
                conn.execute("DELETE FROM conversations WHERE conversation_id = ?",
                             (conversation_id,))
                conn.commit()
        except sqlite3.Error as exc:
            logger.warning("Could not delete conversation %s: %s",
                           conversation_id, exc)

    @staticmethod
    def _key(person_id: Optional[str], session_id: str) -> str:
        """The conversation is consolidated under the durable ``person_id`` when
        we know it, so every session with the same person appends to a SINGLE
        archive. Unknown/anonymous speakers fall back to a per-session key until
        they are identified, at which point their transcript is migrated over."""
        pid = (person_id or "").strip()
        return pid if pid else f"anon_{session_id}"

    def _migrate_anon_to_person(self, session_id: str, person_id: str) -> None:
        """A stranger we were logging under ``anon_<session>`` just got a real
        ``person_id`` — fold that session's messages into the person's durable
        conversation and delete the anonymous stub. Idempotent (no-op once done)."""
        anon_id = f"anon_{session_id}"
        if not person_id or anon_id == person_id:
            return
        anon = self._convs.get(anon_id)
        if not anon:
            return
        person = self._convs.get(person_id)
        if person is None:
            # No durable record yet → simply re-key the anon conversation.
            anon["conversation_id"] = person_id
            anon["person_id"] = person_id
            self._convs[person_id] = anon
        else:
            person["messages"].extend(anon.get("messages", []))
            person["messages"].sort(key=lambda m: m.get("ts", 0))
            if len(person["messages"]) > _MAX_MESSAGES_PER_CONV:
                person["messages"] = person["messages"][-_MAX_MESSAGES_PER_CONV:]
            person["started_at"] = min(person.get("started_at", anon.get("started_at", 0)),
                                       anon.get("started_at", person.get("started_at", 0)))
            person["ended_at"] = max(person.get("ended_at", 0), anon.get("ended_at", 0))
            person["turn_count"] = sum(1 for m in person["messages"] if m["role"] == "user")
            for sid in anon.get("session_ids", []):
                if sid not in person.setdefault("session_ids", []):
                    person["session_ids"].append(sid)
        # Drop the anonymous record + its rows.
        self._convs.pop(anon_id, None)
        self._delete(anon_id)
        self._save(self._convs[person_id])

    def _ensure(self, cid: str, person_id: Optional[str], person_name: str,
                person_role: str, session_id: str = "") -> Dict[str, Any]:
        cv = self._convs.get(cid)
        now = time.time()
        if cv is None:
            cv = {
                "conversation_id": cid,
                "person_id": person_id or "",
                "person_name": person_name or "",
                "person_role": person_role or "",
                "started_at": now,
                "ended_at": now,
                "summary": "",
                "turn_count": 0,
                "messages": [],
                "session_ids": [],
            }
            self._convs[cid] = cv
        else:
            # Backfill identity once we learn it mid-conversation.
            if person_id and not cv.get("person_id"):
                cv["person_id"] = person_id
            if person_name and not cv.get("person_name"):
                cv["person_name"] = person_name
            if person_role and not cv.get("person_role"):
                cv["person_role"] = person_role
        if session_id:
            cv.setdefault("session_ids", [])
            if session_id not in cv["session_ids"]:
                cv["session_ids"].append(session_id)
        return cv

    def append_message(self, session_id: str, role: str, text: str,
                       *, person_id: Optional[str] = None, person_name: str = "",
                       person_role: str = "", ts: Optional[float] = None) -> None:
        """Append one message to the speaker's CONSOLIDATED conversation, keyed by
        ``person_id`` when known (one archive per person across all sessions)."""
        if not session_id or not (text or "").strip():
            return
        ts = ts if ts is not None else time.time()
        with self._lock:
            # If this session just became identified, migrate its anon log first.
            self._migrate_anon_to_person(session_id, (person_id or "").strip())
            cid = self._key(person_id, session_id)
            cv = self._ensure(cid, person_id, person_name, person_role, session_id)
            cv["messages"].append({"role": role, "text": text, "ts": ts})
            if len(cv["messages"]) > _MAX_MESSAGES_PER_CONV:
                cv["messages"] = cv["messages"][-_MAX_MESSAGES_PER_CONV:]
            cv["ended_at"] = ts
            cv["turn_count"] = sum(1 for m in cv["messages"] if m["role"] == "user")
            self._save(cv)

    def record_turn(self, session_id: str, *, user_text: str, assistant_text: str,
                    person_id: Optional[str] = None, person_name: str = "",
                    person_role: str = "") -> None:
        """Convenience: log a user message then the assistant reply for one turn."""
        now = time.time()
        if user_text and user_text.strip():
            self.append_message(session_id, "user", user_text, person_id=person_id,
                                 person_name=person_name, person_role=person_role, ts=now)
        if assistant_text and assistant_text.strip():
            self.append_message(session_id, "assistant", assistant_text, person_id=person_id,
                                 person_name=person_name, person_role=person_role, ts=now + 0.001)

    def set_summary(self, session_id: str, summary: str) -> None:
        if not summary:
            return
        with self._lock:
            cv = self._convs.get(session_id)
            if cv is not None:
                cv["summary"] = summary
                self._save(cv)

    def update_identity(self, session_id: str, *, person_id: str = "",
                        person_name: str = "", person_role: str = "") -> None:
        """Attach/refresh who a conversation was with — used when a provisional
        stranger is named or a face is recognised mid-session. Consolidation- and
        legacy-tolerant: finds the record under the durable person key, the
        anon-session key, or a raw session key; re-keys it to person_id when newly
        learned; and OVERWRITES name/role so later corrections propagate."""
        pid = (person_id or "").strip()
        with self._lock:
            cv = None
            for key in (pid, f"anon_{session_id}", session_id):
                if key and key in self._convs:
                    cv = self._convs[key]
                    break
            if cv is None:
                return
            old_key = cv["conversation_id"]
            # Newly identified → consolidate this transcript under the person id.
            if pid and old_key != pid:
                existing = self._convs.get(pid)
                if existing is not None and existing is not cv:
                    existing["messages"].extend(cv.get("messages", []))
                    existing["messages"].sort(key=lambda m: m.get("ts", 0))
                    existing["started_at"] = min(existing.get("started_at", cv.get("started_at", 0)),
                                                 cv.get("started_at", existing.get("started_at", 0)))
                    existing["ended_at"] = max(existing.get("ended_at", 0), cv.get("ended_at", 0))
                    existing["turn_count"] = sum(1 for m in existing["messages"] if m["role"] == "user")
                    cv = existing
                else:
                    cv["conversation_id"] = pid
                    self._convs[pid] = cv
                self._convs.pop(old_key, None)
                self._delete(old_key)
            if pid:
                cv["person_id"] = pid
            if person_name:
                cv["person_name"] = person_name
            if person_role:
                cv["person_role"] = person_role
            self._save(cv)

    # reads (called from the dashboard HTTP API)
    def list_conversations(self, q: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
        """Newest-first summaries. ``q`` searches name/role/summary/message text."""
        q = (q or "").strip().lower()
        with self._lock:
            items = list(self._convs.values())
        if q:
            def hit(cv: Dict[str, Any]) -> bool:
                if q in (cv.get("person_name", "") or "").lower():
                    return True
                if q in (cv.get("person_role", "") or "").lower():
                    return True
                if q in (cv.get("summary", "") or "").lower():
                    return True
                return any(q in (m.get("text", "") or "").lower()
                           for m in cv.get("messages", []))
            items = [cv for cv in items if hit(cv)]
        items.sort(key=lambda cv: cv.get("started_at", 0), reverse=True)
        out = []
        for cv in items[:limit]:
            out.append({
                "conversation_id": cv["conversation_id"],
                "person_id": cv.get("person_id", ""),
                "person_name": cv.get("person_name", ""),
                "person_role": cv.get("person_role", ""),
                "started_at": cv.get("started_at", 0),
                "ended_at": cv.get("ended_at", 0),
                "summary": cv.get("summary", ""),
                "turn_count": cv.get("turn_count", 0),
                "message_count": len(cv.get("messages", [])),
            })
        return out

    def get_conversation(self, conversation_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            cv = self._convs.get(conversation_id)
            if cv is None:
                return None
            # Return a copy so callers can't mutate the live record.
            return json.loads(json.dumps(cv))

    def iter_conversations(self) -> List[Dict[str, Any]]:
        """Return a deep copy of every stored conversation (full, with messages).

        Lightweight scan helper for the analytics engine: it iterates all
        in-memory transcripts in one pass and hands back independent copies so
        the caller can read/mine them freely without touching the live records.
        Returns an empty list when nothing has been archived yet.
        """
        with self._lock:
            # One json round-trip snapshots the whole set atomically under lock.
            return list(json.loads(json.dumps(list(self._convs.values()))))

    def count_conversations(self) -> int:
        """Number of stored conversations (cheap; no copy)."""
        with self._lock:
            return len(self._convs)

    def delete_conversation(self, conversation_id: str) -> bool:
        with self._lock:
            if conversation_id not in self._convs:
                return False
            self._convs.pop(conversation_id, None)
            self._delete(conversation_id)
        return True
