"""Configuration, channels, XDG paths, and persisted user settings."""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Mapping
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from . import __version__
from .util import iso_now

APP_SLUG = "loom"


@dataclass(frozen=True, slots=True)
class Channel:
    """A nixpkgs channel understood by search and install."""

    id: str
    label: str
    branch: str
    status: str
    index_suffix: str

    @property
    def install_ref(self) -> str:
        return f"github:NixOS/nixpkgs/{self.branch}"


CHANNELS: dict[str, Channel] = {
    "unstable": Channel(
        id="unstable",
        label="nixos-unstable",
        branch="nixos-unstable",
        status="rolling",
        index_suffix="nixos-unstable",
    ),
    "26.11": Channel(
        id="26.11",
        label="nixos-26.11",
        branch="nixos-26.11",
        status="beta",
        index_suffix="nixos-26.11",
    ),
    "26.05": Channel(
        id="26.05",
        label="nixos-26.05",
        branch="nixos-26.05",
        status="stable",
        index_suffix="nixos-26.05",
    ),
}

CHANNEL_ORDER = ("unstable", "26.11", "26.05")
DEFAULT_CHANNEL = "unstable"


def detect_channel() -> str:
    """Infer the closest channel from the running NixOS system.

    ``LOOM_CHANNEL`` wins when set to a known channel. The detection is
    deliberately forgiving: loom remains useful on non-NixOS systems.
    """

    env_channel = os.environ.get("LOOM_CHANNEL", "").strip()
    if env_channel in CHANNELS:
        return env_channel

    try:
        proc = subprocess.run(
            ["nixos-version"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        version = proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        version = ""

    if version:
        if "unstable" in version or "pre" in version:
            return "unstable"
        match = re.search(r"(\d{2})\.(\d{2})", version)
        if match:
            key = f"{match.group(1)}.{match.group(2)}"
            if key in CHANNELS:
                return key

    try:
        os_release = Path("/etc/os-release").read_text(encoding="utf-8")
    except OSError:
        os_release = ""
    match = re.search(r'^VERSION_ID="?([^"\n]+)"?', os_release, re.MULTILINE)
    if match:
        key_match = re.search(r"(\d{2})\.(\d{2})", match.group(1))
        if key_match:
            key = f"{key_match.group(1)}.{key_match.group(2)}"
            if key in CHANNELS:
                return key
    return DEFAULT_CHANNEL


def _base_dir(env_name: str, xdg_name: str, fallback: str) -> Path:
    explicit = os.environ.get(env_name)
    if explicit:
        return Path(explicit).expanduser()
    xdg = os.environ.get(xdg_name)
    if xdg:
        return Path(xdg).expanduser() / APP_SLUG
    return Path.home() / fallback / APP_SLUG


@dataclass(frozen=True, slots=True)
class AppPaths:
    """All on-disk locations used by loom."""

    config_dir: Path
    cache_dir: Path
    state_dir: Path
    home_dir: Path

    @classmethod
    def discover(cls) -> AppPaths:
        return cls(
            config_dir=_base_dir("LOOM_CONFIG_DIR", "XDG_CONFIG_HOME", ".config"),
            cache_dir=_base_dir("LOOM_CACHE_DIR", "XDG_CACHE_HOME", ".cache"),
            state_dir=_base_dir("LOOM_STATE_DIR", "XDG_STATE_HOME", ".local/state"),
            home_dir=Path.home(),
        )

    def ensure(self) -> None:
        for directory in (self.config_dir, self.cache_dir, self.state_dir):
            directory.mkdir(parents=True, exist_ok=True)

    @property
    def settings_file(self) -> Path:
        return self.config_dir / "config.json"

    @property
    def wishlist_file(self) -> Path:
        return self.config_dir / "wishlist.json"

    @property
    def activity_file(self) -> Path:
        return self.state_dir / "activity.jsonl"

    @property
    def export_file(self) -> Path:
        return self.config_dir / "loom-packages.nix"

    @property
    def profile_file(self) -> Path:
        return self.home_dir / "loom-profile.zip"

    @property
    def new_packages_file(self) -> Path:
        return self.cache_dir / "new-packages.json"


@dataclass
class Settings:
    """Persisted user preferences."""

    channel: str = ""
    cache_ttl_minutes: int = 360
    new_scan_hours: int = 6
    new_scan_budget: int = 12
    new_scan_days: int = 30
    max_search_results: int = 50
    reduce_motion: bool = False
    confirm_remove: bool = True
    ask_weave: bool = True
    first_run: bool = True
    profile: str = ""
    nixos_config: str = ""
    install_ref_template: str = "github:NixOS/nixpkgs/{branch}"
    updated_at: str = ""

    def __post_init__(self) -> None:
        if not self.channel:
            self.channel = detect_channel()
        elif self.channel not in CHANNELS:
            self.channel = DEFAULT_CHANNEL
        self.cache_ttl_minutes = _clamp_int(self.cache_ttl_minutes, 5, 10_080, 360)
        self.new_scan_hours = _clamp_int(self.new_scan_hours, 1, 168, 6)
        self.new_scan_budget = _clamp_int(self.new_scan_budget, 1, 50, 12)
        self.new_scan_days = _clamp_int(self.new_scan_days, 1, 90, 30)
        self.max_search_results = _clamp_int(self.max_search_results, 10, 100, 50)

    @property
    def channel_info(self) -> Channel:
        return CHANNELS[self.channel]

    def install_ref(self, channel: str | None = None) -> str:
        target = CHANNELS.get(channel or self.channel, CHANNELS[DEFAULT_CHANNEL])
        template = self.install_ref_template.strip() or "github:NixOS/nixpkgs/{branch}"
        try:
            ref = template.format(branch=target.branch, channel=target.id, label=target.label)
        except (KeyError, IndexError, ValueError):
            ref = target.install_ref
        return ref.rstrip("#")

    def portable(self) -> dict[str, Any]:
        """Settings worth carrying to another machine.

        Machine-specific values such as the profile and NixOS configuration
        paths stay local.
        """

        return {
            "channel": self.channel,
            "cache_ttl_minutes": self.cache_ttl_minutes,
            "new_scan_hours": self.new_scan_hours,
            "new_scan_budget": self.new_scan_budget,
            "new_scan_days": self.new_scan_days,
            "max_search_results": self.max_search_results,
            "reduce_motion": self.reduce_motion,
            "confirm_remove": self.confirm_remove,
            "ask_weave": self.ask_weave,
        }

    def apply_portable(self, values: Mapping[str, Any] | None) -> None:
        """Restore settings produced by :meth:`portable`, keeping local paths."""

        if not isinstance(values, Mapping):
            return
        channel = values.get("channel")
        if channel in CHANNELS:
            self.channel = str(channel)
        self.cache_ttl_minutes = _clamp_int(
            values.get("cache_ttl_minutes", self.cache_ttl_minutes),
            5,
            10_080,
            self.cache_ttl_minutes,
        )
        self.new_scan_hours = _clamp_int(
            values.get("new_scan_hours", self.new_scan_hours),
            1,
            168,
            self.new_scan_hours,
        )
        self.new_scan_budget = _clamp_int(
            values.get("new_scan_budget", self.new_scan_budget),
            1,
            50,
            self.new_scan_budget,
        )
        self.new_scan_days = _clamp_int(
            values.get("new_scan_days", self.new_scan_days),
            1,
            90,
            self.new_scan_days,
        )
        self.max_search_results = _clamp_int(
            values.get("max_search_results", self.max_search_results),
            10,
            100,
            self.max_search_results,
        )
        for key in ("reduce_motion", "confirm_remove", "ask_weave"):
            value = values.get(key)
            if isinstance(value, bool):
                setattr(self, key, value)

    @classmethod
    def load(cls, path: Path, channel_override: str | None = None) -> Settings:
        data: dict[str, Any] = {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data = raw
        except (OSError, ValueError):
            data = {}

        allowed = {field.name for field in fields(cls)}
        filtered = {key: value for key, value in data.items() if key in allowed}
        settings = cls(**filtered)
        if channel_override in CHANNELS:
            settings.channel = channel_override
        return settings

    def save(self, path: Path) -> None:
        self.updated_at = iso_now()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def about_text() -> str:
    return (
        f"loom {__version__}\n"
        "A keyboard-first companion for packages on NixOS.\n"
        "Search data: search.nixos.org. New package data: the NixOS/nixpkgs repository."
    )
