"""Small, dependency-free helpers shared across loom."""

from __future__ import annotations

import math
import os
import re
from datetime import UTC, datetime
from pathlib import Path

ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
ATTR_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.+-]*$")
STORE_HASH_RE = re.compile(r"^[a-z0-9]{32}-(.+)$")


def utcnow() -> datetime:
    """Return an aware UTC datetime."""
    return datetime.now(UTC)


def iso_now() -> str:
    """Return the current UTC time as an ISO 8601 string."""
    return utcnow().isoformat(timespec="seconds")


def parse_iso(value: str | None) -> datetime | None:
    """Parse an ISO timestamp, tolerating a trailing ``Z``.

    Returns ``None`` for empty or malformed values rather than raising.
    """

    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def relative_time(value: str | datetime | None) -> str:
    """Render a compact relative timestamp such as ``4m ago``."""

    if value is None:
        return "never"
    if isinstance(value, str):
        parsed = parse_iso(value)
        if parsed is None:
            return "unknown"
    else:
        parsed = value
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
    seconds = max(0, int((utcnow() - parsed).total_seconds()))
    if seconds < 45:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    days = seconds // 86400
    if days < 30:
        return f"{days}d ago"
    if days < 365:
        return f"{days // 30}mo ago"
    return f"{days // 365}y ago"


def human_size(num_bytes: int | float | None) -> str:
    """Format a byte count in a compact, human-readable way."""

    if num_bytes is None:
        return "—"
    size = float(num_bytes)
    if size < 0:
        size = 0
    if size < 1000:
        return f"{int(size)} B"
    units = ["KiB", "MiB", "GiB", "TiB", "PiB"]
    exponent = min(int(math.log(size, 1024)), len(units) - 1)
    value = size / (1024**exponent)
    if value >= 100:
        return f"{value:.0f} {units[exponent - 1]}"
    if value >= 10:
        return f"{value:.1f} {units[exponent - 1]}"
    return f"{value:.2f} {units[exponent - 1]}"


def human_count(value: int | float | None) -> str:
    if value is None:
        return "—"
    return f"{int(value):,}"


def shorten(text: str, width: int, ellipsis: str = "…") -> str:
    """Trim text to at most ``width`` characters."""

    if width <= 0:
        return ""
    clean = " ".join((text or "").split())
    if len(clean) <= width:
        return clean
    if width <= len(ellipsis):
        return clean[:width]
    return clean[: width - len(ellipsis)].rstrip() + ellipsis


def shorten_middle(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    if width < 5:
        return text[:width]
    head = (width - 1) // 2
    tail = width - 1 - head
    return f"{text[:head]}…{text[-tail:]}"


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def valid_attr(attr: str) -> bool:
    """Whether an attribute is safe to pass as a single nix installable."""

    return bool(attr) and bool(ATTR_RE.match(attr)) and not attr.startswith("-")


def attr_parts(attr: str) -> list[str]:
    return [part for part in attr.split(".") if part]


def last_attr_part(attr: str) -> str:
    parts = attr_parts(attr)
    return parts[-1] if parts else attr


def clean_attr(attr: str) -> str:
    """Strip legacy package-set prefixes from an installable path."""

    prefixes = ("legacyPackages.", "packages.")
    for prefix in prefixes:
        if attr.startswith(prefix):
            rest = attr[len(prefix) :]
            pieces = rest.split(".", 1)
            if len(pieces) == 2:
                return pieces[1]
            return rest
    return attr


def store_basename(path: str) -> str:
    """Return the friendly basename of a /nix/store path."""

    base = os.path.basename(path.rstrip("/"))
    match = STORE_HASH_RE.match(base)
    return match.group(1) if match else base


def dir_size(path: Path) -> int:
    """Best-effort recursive directory size, ignoring unreadable entries."""

    total = 0
    try:
        for entry in path.rglob("*"):
            try:
                if entry.is_file():
                    total += entry.stat().st_size
            except OSError:
                continue
    except OSError:
        pass
    return total


def platform_summary(platforms: tuple[str, ...] | list[str]) -> str:
    values = set(platforms)
    if not values:
        return "—"
    has_linux = any("linux" in item for item in values)
    has_darwin = any("darwin" in item for item in values)
    if has_linux and has_darwin:
        return "Linux + macOS"
    if has_linux:
        return "Linux"
    if has_darwin:
        return "macOS"
    return f"{len(values)} platforms"


def title_case_badge(text: str) -> str:
    return (text or "").replace("-", " ").strip()
