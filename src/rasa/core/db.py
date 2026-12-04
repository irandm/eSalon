"""
Shared SQLite connection helper.

Every persistent store in the backend (identity gallery, conversation archive,
analytics cache, runtime-config overrides) keeps its data in a small SQLite
database instead of hand-rolled JSON files. This module centralises how those
connections are opened so every store gets the same robust pragmas:

  * **WAL journal** — concurrent readers never block the single writer, which
    matters because the stores are touched from several threads at once (the
    turn loop, the debounced-flush timer, the dashboard HTTP handlers).
  * **busy_timeout** — a writer that finds the database momentarily locked waits
    instead of raising ``database is locked``.
  * **check_same_thread=False** — the store guards every access with its own
    ``RLock``, so the connection may safely be shared across threads.

Each store owns its OWN database file (one ``*.db`` per store, living in the
store's existing directory). Keeping them separate avoids cross-store write
contention and matches the modular, independently-constructed design of the
stores — there is no global database object to thread through every constructor.
"""

from __future__ import annotations

import os
import sqlite3


def connect(path: str) -> sqlite3.Connection:
    """Open (creating parent dirs + the file as needed) a SQLite database with
    the project's standard durability/concurrency pragmas applied.

    Returns a connection whose rows are :class:`sqlite3.Row` (dict-style access)
    and that is safe to share across threads provided the caller serialises
    access with its own lock.
    """
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn
