"""A local, append-only activity journal."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from ..models import ActivityEntry
from ..util import iso_now


class ActivityLog:
    def __init__(self, path: Path, *, demo: bool = False) -> None:
        self.path = path
        self.demo = demo
        self._entries: list[ActivityEntry] = []

    def record(
        self,
        action: str,
        title: str,
        *,
        success: bool = True,
        detail: str = "",
    ) -> ActivityEntry:
        entry = ActivityEntry(
            timestamp=iso_now(),
            action=action,
            title=title,
            success=success,
            detail=detail[:500],
        )
        if self.demo:
            self._entries.append(entry)
            return entry
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")
        return entry

    def recent(self, limit: int = 8) -> list[ActivityEntry]:
        if limit <= 0:
            return []
        if self.demo:
            return list(reversed(self._entries[-limit:]))
        if not self.path.exists():
            return []
        lines: list[str] = []
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                lines = handle.readlines()[-limit:]
        except OSError:
            return []
        entries: list[ActivityEntry] = []
        for line in reversed(lines):
            try:
                raw = json.loads(line)
            except ValueError:
                continue
            if not isinstance(raw, dict):
                continue
            entries.append(
                ActivityEntry(
                    timestamp=str(raw.get("timestamp") or ""),
                    action=str(raw.get("action") or ""),
                    title=str(raw.get("title") or ""),
                    success=bool(raw.get("success", True)),
                    detail=str(raw.get("detail") or ""),
                )
            )
        return entries
