"""A tiny, atomic JSON cache with TTLs.

The cache is deliberately simple: one JSON file per key, safe to inspect and
easy to clear. It is used for package metadata, not for secrets.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .util import iso_now, parse_iso, utcnow

CACHE_SCHEMA = 2
SAFE_KEY_RE = re.compile(r"[^a-zA-Z0-9_.-]+")


@dataclass(slots=True)
class CacheEntry:
    key: str
    value: Any
    saved_at: str
    schema: int = CACHE_SCHEMA

    @property
    def age_seconds(self) -> float:
        saved = parse_iso(self.saved_at)
        if saved is None:
            return float("inf")
        return max(0.0, (utcnow() - saved).total_seconds())

    def is_fresh(self, ttl_seconds: float | None) -> bool:
        return ttl_seconds is None or self.age_seconds <= ttl_seconds


class JsonCache:
    """A small disk-backed JSON cache."""

    def __init__(self, directory: Path, schema: int = CACHE_SCHEMA) -> None:
        self.directory = directory
        self.schema = schema
        self._lock = threading.RLock()
        self.directory.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        safe = SAFE_KEY_RE.sub("_", key).strip("._") or "entry"
        return self.directory / f"{safe}.json"

    def read(self, key: str) -> CacheEntry | None:
        path = self._path(key)
        with self._lock:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
        if not isinstance(raw, dict):
            return None
        if raw.get("schema") != self.schema:
            return None
        return CacheEntry(
            key=key,
            value=raw.get("value"),
            saved_at=str(raw.get("saved_at") or ""),
            schema=self.schema,
        )

    def get(self, key: str, ttl_seconds: float | None = None) -> Any | None:
        entry = self.read(key)
        if entry is None or not entry.is_fresh(ttl_seconds):
            return None
        return entry.value

    def age(self, key: str) -> float | None:
        entry = self.read(key)
        return entry.age_seconds if entry is not None else None

    def write(self, key: str, value: Any) -> None:
        path = self._path(key)
        payload = {
            "schema": self.schema,
            "saved_at": iso_now(),
            "value": value,
        }
        tmp = path.with_suffix(".json.tmp")
        with self._lock:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, path)
            finally:
                with contextlib.suppress(OSError):
                    tmp.unlink()

    def delete(self, key: str) -> None:
        with self._lock, contextlib.suppress(OSError):
            self._path(key).unlink()

    def clear(self) -> int:
        removed = 0
        with self._lock:
            for entry in self.directory.glob("*.json"):
                try:
                    entry.unlink()
                    removed += 1
                except OSError:
                    pass
        return removed

    def stats(self) -> tuple[int, int]:
        """Return ``(entry_count, total_bytes)``."""

        count = 0
        size = 0
        for entry in self.directory.glob("*.json"):
            try:
                size += entry.stat().st_size
                count += 1
            except OSError:
                continue
        return count, size
