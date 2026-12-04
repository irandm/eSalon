"""
Runtime configuration store.

Bridges the in-browser "Control Center" dashboard to the live ``RasaConfig``
object. Three responsibilities:

  1.  Serialise the live config into a plain JSON-safe dict the dashboard can
      read (``config_to_dict``) — with secrets stripped out.
  2.  Apply a partial, nested ``{section: {key: value}}`` update onto the live
      config with strict whitelisting and type coercion (``apply_updates``).
  3.  Persist accepted updates to a small SQLite database (a single key-value
      row) and re-apply them on the next launch (``save_overrides`` /
      ``merge_and_apply_persisted``), so no-code settings survive a restart.

Nothing here knows about WebSockets — ``avatar_bridge`` calls into it, and the
orchestrator calls ``merge_and_apply_persisted`` once at start-up.
"""

from __future__ import annotations

import os
import json
import sqlite3
import logging
from dataclasses import fields, is_dataclass
from typing import Any, Dict

from . import db

logger = logging.getLogger("rasa.config_store")

# Where accepted overrides are persisted: a small SQLite database (a single
# key-value row) next to the source files, replacing the old JSON override file.
RUNTIME_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "runtime_config.db")

# Field names that must never leave the process or be written to disk.
SENSITIVE_KEYS = {"api_keys", "google_api_keys"}


#  Serialisation  (live config  ->  JSON-safe dict)
def config_to_dict(config) -> Dict[str, Any]:
    """
    Convert an ``RasaConfig`` into a nested ``{section: {key: value}}`` dict
    of plain JSON-serialisable values. Sensitive keys (API keys) are omitted.
    """
    out: Dict[str, Any] = {}
    if not is_dataclass(config):
        return out

    for section in fields(config):
        sub = getattr(config, section.name)
        if not is_dataclass(sub):
            # top-level scalar (none expected today, but stay defensive)
            if section.name not in SENSITIVE_KEYS and _json_safe(sub):
                out[section.name] = sub
            continue

        section_dict: Dict[str, Any] = {}
        for f in fields(sub):
            if f.name in SENSITIVE_KEYS:
                continue
            value = getattr(sub, f.name)
            if _json_safe(value):
                section_dict[f.name] = value
        out[section.name] = section_dict

    return out


def _json_safe(value: Any) -> bool:
    return isinstance(value, (str, int, float, bool)) or value is None


#  Application  (partial dict  ->  live config)
def apply_updates(config, updates: Dict[str, Any]) -> Dict[str, Any]:
    """
    Apply a partial nested update onto the live ``config`` in place.

    ``updates`` looks like ``{"llm": {"temperature": 0.9}, ...}``. Only sections
    and keys that actually exist on the config dataclasses are honoured; unknown
    or sensitive keys are silently ignored. Each value is coerced to the type of
    the attribute it is replacing.

    Returns a flat ``{"section.key": coerced_value}`` dict of what was applied,
    suitable for logging or echoing back to clients.
    """
    applied: Dict[str, Any] = {}
    if not is_dataclass(config) or not isinstance(updates, dict):
        return applied

    valid_sections = {f.name for f in fields(config)}

    for section_name, section_updates in updates.items():
        if section_name not in valid_sections or not isinstance(section_updates, dict):
            continue
        sub = getattr(config, section_name)
        if not is_dataclass(sub):
            continue

        valid_keys = {f.name for f in fields(sub)}
        for key, raw in section_updates.items():
            if key not in valid_keys or key in SENSITIVE_KEYS:
                continue
            current = getattr(sub, key)
            coerced = _coerce(current, raw)
            if coerced is _UNSET:
                logger.warning("Skipping %s.%s — cannot coerce %r", section_name, key, raw)
                continue
            setattr(sub, key, coerced)
            applied[f"{section_name}.{key}"] = coerced

    if applied:
        logger.info("Applied runtime config: %s", applied)
    return applied


_UNSET = object()


def _coerce(current: Any, raw: Any) -> Any:
    """
    Coerce ``raw`` to the type of ``current``. Returns ``_UNSET`` on failure so
    the caller can skip the field rather than crash on bad input.
    """
    try:
        # bool first: bool is a subclass of int, so check it before int.
        if isinstance(current, bool):
            if isinstance(raw, bool):
                return raw
            if isinstance(raw, (int, float)):
                return bool(raw)
            if isinstance(raw, str):
                return raw.strip().lower() in ("1", "true", "yes", "on")
            return _UNSET
        if isinstance(current, int):
            return int(float(raw))
        if isinstance(current, float):
            return float(raw)
        if isinstance(current, str):
            return str(raw)
        if current is None:
            # type unknown; accept JSON-safe scalars as-is
            return raw if _json_safe(raw) else _UNSET
    except (TypeError, ValueError):
        return _UNSET
    return _UNSET


#  Persistence  (SQLite key-value row)
def _connect(path: str) -> sqlite3.Connection:
    """Open the overrides database, ensuring its key-value table exists."""
    conn = db.connect(path)
    conn.execute("CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT)")
    conn.commit()
    return conn


def load_overrides(path: str = RUNTIME_CONFIG_PATH) -> Dict[str, Any]:
    """Load the persisted override dict. Returns ``{}`` if missing/unreadable."""
    try:
        conn = _connect(path)
        try:
            row = conn.execute(
                "SELECT value FROM kv WHERE key = 'overrides'"
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return {}
        data = json.loads(row["value"])
        return data if isinstance(data, dict) else {}
    except (sqlite3.Error, TypeError, json.JSONDecodeError) as exc:
        logger.warning("Could not read runtime config %s: %s", path, exc)
        return {}


def save_overrides(updates: Dict[str, Any], path: str = RUNTIME_CONFIG_PATH) -> Dict[str, Any]:
    """
    Deep-merge ``updates`` into whatever is already persisted and write it back.
    Returns the full merged override dict. Secrets are never written.
    """
    merged = load_overrides(path)
    for section_name, section_updates in (updates or {}).items():
        if not isinstance(section_updates, dict):
            continue
        target = merged.setdefault(section_name, {})
        if not isinstance(target, dict):
            target = merged[section_name] = {}
        for key, value in section_updates.items():
            if key in SENSITIVE_KEYS:
                continue
            target[key] = value

    try:
        conn = _connect(path)
        try:
            conn.execute(
                "INSERT OR REPLACE INTO kv (key, value) VALUES ('overrides', ?)",
                (json.dumps(merged, ensure_ascii=False, sort_keys=True),),
            )
            conn.commit()
        finally:
            conn.close()
        logger.debug("Persisted runtime config to %s", path)
    except sqlite3.Error as exc:
        logger.warning("Could not write runtime config %s: %s", path, exc)

    return merged


def merge_and_apply_persisted(config, path: str = RUNTIME_CONFIG_PATH) -> Dict[str, Any]:
    """
    Load persisted overrides and apply them to ``config``. Call once at start-up
    so saved no-code settings take effect before any subsystem reads the config.
    """
    overrides = load_overrides(path)
    if not overrides:
        return {}
    applied = apply_updates(config, overrides)
    if applied:
        logger.info("Restored %d persisted setting(s) from %s", len(applied), path)
    return applied
