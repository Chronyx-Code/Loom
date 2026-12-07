"""Portable loom profiles: apps, settings, and system packages in one archive.

A loom profile is a ZIP archive with a loom-only JSON manifest, a stylized
README, and plain-text instructions. It is deliberately not a Nix closure:
importing it re-resolves every package against the selected nixpkgs channel,
verifies it, installs what is missing, restores portable settings, and can then
weave the package set into the NixOS configuration.
"""

from __future__ import annotations

import contextlib
import io
import json
import platform
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import __version__
from ..config import CHANNELS, Settings
from ..models import InstalledPackage, Package, SystemInfo
from ..util import iso_now, valid_attr

FORMAT_NAME = "loom-profile"
FORMAT_VERSION = 1
DEFAULT_FILENAME = "loom-profile.zip"
BUNDLE_MEMBER = "loom-profile.json"
README_MEMBER = "README.md"
INSTRUCTIONS_MEMBER = "INSTRUCTIONS.txt"
MAX_BUNDLE_BYTES = 10 * 1024 * 1024


class ProfileError(ValueError):
    """A loom profile could not be read, validated, or understood."""


@dataclass(slots=True)
class ProfilePackage:
    """One app recorded in a loom profile."""

    attr: str
    name: str = ""
    version: str = ""

    def __post_init__(self) -> None:
        self.attr = self.attr.strip()
        if not self.name:
            self.name = self.attr.rsplit(".", 1)[-1]

    def to_package(self, channel: str = "") -> Package:
        return Package(
            attr=self.attr,
            name=self.name,
            version=self.version,
            channel=channel,
        )

    def to_dict(self) -> dict[str, str]:
        return {"attr": self.attr, "name": self.name, "version": self.version}

    @classmethod
    def from_value(cls, value: Any) -> ProfilePackage | None:
        """Accept either a plain attribute string or an exported object."""

        if isinstance(value, str):
            attr = value.strip()
            return cls(attr=attr) if valid_attr(attr) else None
        if isinstance(value, dict):
            attr = str(value.get("attr") or value.get("attribute") or "").strip()
            if not valid_attr(attr):
                return None
            return cls(
                attr=attr,
                name=str(value.get("name") or ""),
                version=str(value.get("version") or ""),
            )
        return None


def _from_nixpkgs(package: InstalledPackage) -> bool:
    """Whether a profile element can be re-resolved from nixpkgs.

    Elements installed from a local path, a private flake, or a pinned URL are
    intentionally left on their original machine. Older ``nix profile list``
    output omitted the source URL, so those entries are kept.
    """

    url = package.original_url.strip().lower()
    if not url:
        return True
    return "nixpkgs" in url or url.startswith(("channel:", "nixpkgs:"))


def _clean_attrs(values: Any, *, skip: set[str] | None = None) -> list[str]:
    if not isinstance(values, (list, tuple)):
        return []
    skip = skip or set()
    result: list[str] = []
    for value in values:
        attr = str(value or "").strip()
        if attr.startswith("pkgs."):
            attr = attr[len("pkgs.") :]
        if valid_attr(attr) and attr not in skip and attr not in result:
            result.append(attr)
    return result


def _one_line(value: Any, limit: int = 160) -> str:
    return " ".join(str(value or "").split())[:limit]


def _md_cell(value: Any, limit: int = 160) -> str:
    return _one_line(value, limit).replace("|", "\\|")


def _banner() -> list[str]:
    lines = ["  ◆  l o o m", "     weave your workspace into a new machine"]
    width = max(len(line) for line in lines) + 4
    return [
        "╭" + "─" * width + "╮",
        *(f"│ {line.ljust(width - 2)} │" for line in lines),
        "╰" + "─" * width + "╯",
    ]


@dataclass(slots=True)
class LoomProfile:
    """A portable description of one user's loom workspace."""

    channel: str = "unstable"
    packages: list[ProfilePackage] = field(default_factory=list)
    system_packages: list[str] = field(default_factory=list)
    wishlist: list[str] = field(default_factory=list)
    settings: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    loom_version: str = __version__
    source: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @classmethod
    def capture(
        cls,
        settings: Settings,
        installed: list[InstalledPackage],
        *,
        wishlist: list[str] | tuple[str, ...] = (),
        system_packages: list[str] | tuple[str, ...] = (),
        source: SystemInfo | None = None,
    ) -> LoomProfile:
        """Build a profile from live state without changing anything."""

        packages: list[ProfilePackage] = []
        seen: set[str] = set()
        skipped = 0
        foreign = 0
        for item in installed:
            attr = item.attr.strip()
            if not _from_nixpkgs(item) or (attr == "default" and item.element != "default"):
                foreign += 1
                continue
            if not valid_attr(attr) or attr in seen:
                if attr:
                    skipped += 1
                continue
            seen.add(attr)
            packages.append(
                ProfilePackage(attr=attr, name=item.name, version=item.version)
            )

        system = _clean_attrs(list(system_packages), skip=seen)
        queue = _clean_attrs(list(wishlist), skip=seen | set(system))

        warnings: list[str] = []
        if skipped:
            noun = "entry" if skipped == 1 else "entries"
            warnings.append(f"Skipped {skipped} invalid or duplicate profile {noun}.")
        if foreign:
            noun = "entry" if foreign == 1 else "entries"
            warnings.append(
                f"Skipped {foreign} profile {noun} not installed from nixpkgs; "
                "reinstall those on the target machine."
            )

        source_info: dict[str, Any] = {}
        if source is not None:
            source_info = {
                "hostname": platform.node(),
                "nixos_version": source.nixos_version,
                "kernel": source.kernel,
                "generation": source.generation,
                "profile_generation": source.profile_generation,
            }

        return cls(
            channel=settings.channel,
            packages=packages,
            system_packages=system,
            wishlist=queue,
            settings=settings.portable(),
            created_at=iso_now(),
            loom_version=__version__,
            source=source_info,
            warnings=warnings,
        )

    @property
    def attrs(self) -> list[str]:
        return [package.attr for package in self.packages]

    @property
    def all_attrs(self) -> list[str]:
        return _clean_attrs([*self.attrs, *self.system_packages])

    def to_packages(self, channel: str = "") -> list[Package]:
        """Apps that belong in the user profile."""

        return [package.to_package(channel) for package in self.packages]

    def system_package_models(self, channel: str = "") -> list[Package]:
        """System-level attributes that should be woven into the configuration."""

        return [Package(attr=attr, channel=channel) for attr in self.system_packages]

    def apply_to(self, settings: Settings) -> None:
        """Restore portable settings on a target machine."""

        settings.apply_portable(self.settings)
        settings.channel = self.channel

    def summary(self) -> str:
        app_label = "app" if len(self.packages) == 1 else "apps"
        system_label = "system package" if len(self.system_packages) == 1 else "system packages"
        parts = [
            f"{len(self.packages)} {app_label}",
            f"{len(self.system_packages)} {system_label}",
        ]
        if self.wishlist:
            parts.append(f"{len(self.wishlist)} queued")
        return " · ".join(parts)

    def render_readme(self) -> str:
        """A human-friendly overview included at the top of the archive."""

        created = self.created_at or iso_now()
        version = self.loom_version or __version__
        channel = CHANNELS.get(self.channel)
        channel_label = (
            f"{channel.label} ({channel.status})" if channel else self.channel
        )
        host = _md_cell(self.source.get("hostname"), 80)
        nixos = _md_cell(self.source.get("nixos_version"), 120)
        lines = [
            "<!-- Generated by loom. This file is for you; loom reads "
            f"{BUNDLE_MEMBER}. -->",
            "",
            "```",
            *_banner(),
            "```",
            "",
            "# Your loom profile",
            "",
            f"**Generated** {_one_line(created)} · **loom** {_one_line(version)}",
            "",
            "This ZIP is a **portable loom profile**. It carries the apps, system",
            "packages, queue, and settings from another machine so loom can rebuild",
            "that workspace on this one.",
            "",
            "> **Only loom can rebuild it.** The archive is not a NixOS configuration",
            "> and is not meant to be copied into `/etc/nixos` by hand. Keep the ZIP",
            "> intact and build it with loom.",
            "",
            "## At a glance",
            "",
            "| Field | Value |",
            "| --- | --- |",
            f"| Format | `{FORMAT_NAME}` v{FORMAT_VERSION} |",
            f"| Channel | {channel_label} |",
            f"| Apps | {len(self.packages)} |",
            f"| System packages | {len(self.system_packages)} |",
            f"| Queue | {len(self.wishlist)} |",
            f"| Created | {_md_cell(created)} |",
        ]
        source_bits = " · ".join(bit for bit in (host, nixos) if bit)
        if source_bits:
            lines.append(f"| Source | {source_bits} |")
        lines += [
            "",
            "## What is inside",
            "",
            "| File | Purpose |",
            "| --- | --- |",
            f"| `{BUNDLE_MEMBER}` | machine-readable loom profile |",
            f"| `{README_MEMBER}` | this overview |",
            f"| `{INSTRUCTIONS_MEMBER}` | step-by-step build instructions |",
            "",
            "## What Build will do",
            "",
            "1. Read and validate the archive and its nixpkgs channel.",
            "2. Verify every package against nixpkgs before downloading anything.",
            "3. Install apps that are missing from the new user profile.",
            "4. Restore portable settings and merge the saved queue.",
            "5. Offer the system weave so the package set can be added to",
            "   `/etc/nixos/configuration.nix` and rebuilt.",
            "",
            "## Safety",
            "",
            "- Invalid package attributes are skipped and reported.",
            "- Machine-specific profile and configuration paths stay on each machine.",
            "- Entries installed from local paths or private flakes are not included.",
            "- Nothing in `/etc/nixos` changes until you approve the weave.",
            "",
        ]
        if self.warnings:
            lines += ["## Notes from the source machine", ""]
            lines += [f"- {_one_line(warning, 240)}" for warning in self.warnings]
            lines.append("")
        lines += [
            "## Next step",
            "",
            f"Open `{INSTRUCTIONS_MEMBER}` for the build walkthrough, or run:",
            "",
            "```console",
            f"loom profile import {DEFAULT_FILENAME}",
            "```",
            "",
            "---",
            "",
            "<sub>◆ loom · a quiet workbench for nixpkgs</sub>",
            "",
        ]
        return "\n".join(lines)

    def render_instructions(self) -> str:
        """Plain-text instructions for building the archive elsewhere."""

        channel = CHANNELS.get(self.channel)
        channel_label = (
            f"{channel.label} ({channel.status})" if channel else self.channel
        )
        rule = "  " + "═" * 58
        lines = [
            "",
            "  ◆ LOOM PROFILE",
            rule,
            "  INSTRUCTIONS FOR A NEW MACHINE",
            "",
            f"  Channel: {channel_label}",
            f"  Apps: {len(self.packages)} · system packages: "
            f"{len(self.system_packages)} · queued: {len(self.wishlist)}",
            "",
            "  This ZIP is a loom profile. It carries the apps, system packages,",
            "  queue, and settings from another machine.",
            "",
            "  Only loom can rebuild it. Do not copy the files inside this archive",
            "  into /etc/nixos by hand.",
            "",
            "  WHAT YOU NEED",
            "  ─────────────",
            "  • NixOS with Nix flakes enabled",
            "  • loom installed on this machine",
            "  • sudo access (only for the optional system weave)",
            "",
            "  BUILD IT",
            "  ────────",
            f"  1. Keep this archive somewhere easy to find: {DEFAULT_FILENAME}",
            "  2. Run:",
            f"       loom profile import {DEFAULT_FILENAME}",
            "  3. Review the summary. Nothing changes until you confirm.",
            "  4. loom verifies every package against nixpkgs, then installs",
            "     the apps that are missing from your user profile.",
            "  5. Settings and the saved queue are restored.",
            "  6. When prompted, choose \"Weave + rebuild\" to add the package set",
            "     to /etc/nixos/configuration.nix and run nixos-rebuild switch.",
            "",
            "  FROM THE TUI",
            "  ────────────",
            "  Run `loom`, open Settings (5), and choose Build from profile.",
            "  Choose archive… opens a file browser. The same dialog opens with",
            "  `p` from any page.",
            "",
            "  AUTOMATION",
            "  ──────────",
            f"    loom profile import {DEFAULT_FILENAME} --yes",
            f"    loom profile import {DEFAULT_FILENAME} --yes --weave",
            "",
            "  SAFETY",
            "  ──────",
            "  • Invalid packages are skipped and reported.",
            "  • Machine-specific paths stay on each machine.",
            "  • Local-path and private-flake entries are not included.",
            "  • The system configuration is never edited without approval.",
            "",
            "  IF SOMETHING DOES NOT WORK",
            "  ──────────────────────────",
            "  • Run `loom status` to check the channel and paths.",
            "  • Re-run the build; already-installed apps are skipped.",
            f"  • Read {README_MEMBER} for the profile summary and source notes.",
            "",
            "  ◆ loom · a quiet workbench for nixpkgs",
            "",
        ]
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": FORMAT_NAME,
            "version": FORMAT_VERSION,
            "created_at": self.created_at or iso_now(),
            "loom_version": self.loom_version or __version__,
            "channel": self.channel,
            "source": dict(self.source),
            "settings": dict(self.settings),
            "packages": [package.to_dict() for package in self.packages],
            "system_packages": list(self.system_packages),
            "wishlist": list(self.wishlist),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n"

    def to_archive_bytes(self) -> bytes:
        """Build the ZIP archive loom hands to the user."""

        buffer = io.BytesIO()
        timestamp = time.localtime()[:6]
        members = (
            (README_MEMBER, self.render_readme()),
            (INSTRUCTIONS_MEMBER, self.render_instructions()),
            (BUNDLE_MEMBER, self.to_json()),
        )
        with zipfile.ZipFile(
            buffer,
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=9,
        ) as archive:
            for name, text in members:
                info = zipfile.ZipInfo(name, date_time=timestamp)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                archive.writestr(info, text)
        return buffer.getvalue()

    def save(self, path: Path | str) -> Path:
        """Write the ZIP archive atomically and return the resolved path."""

        target = Path(path).expanduser()
        if target.is_dir():
            target = target / DEFAULT_FILENAME
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        try:
            tmp.write_bytes(self.to_archive_bytes())
            tmp.replace(target)
        except OSError:
            with contextlib.suppress(OSError):
                tmp.unlink()
            raise
        return target

    @classmethod
    def load(cls, path: Path | str) -> LoomProfile:
        target = Path(path).expanduser()
        if zipfile.is_zipfile(target):
            return cls._from_archive(target)
        try:
            with target.open("rb") as handle:
                raw = handle.read(MAX_BUNDLE_BYTES + 1)
        except FileNotFoundError:
            raise ProfileError(f"{target} does not exist.") from None
        except OSError as error:
            raise ProfileError(f"Could not read {target}: {error}") from None
        if len(raw) > MAX_BUNDLE_BYTES:
            raise cls._too_large(target.name)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ProfileError(f"{target.name} is not valid UTF-8: {error}") from None
        try:
            data = json.loads(text)
        except ValueError as error:
            raise ProfileError(f"{target.name} is not valid JSON: {error}") from None
        if not isinstance(data, dict):
            raise ProfileError(f"{target.name} is not a loom profile.")
        return cls.from_dict(data)

    @classmethod
    def _from_archive(cls, target: Path) -> LoomProfile:
        try:
            with zipfile.ZipFile(target) as archive:
                try:
                    member = archive.getinfo(BUNDLE_MEMBER)
                except KeyError:
                    raise ProfileError(
                        f"{target.name} is a ZIP archive, but it does not contain "
                        f"{BUNDLE_MEMBER}; it is not a loom profile."
                    ) from None
                if member.file_size > MAX_BUNDLE_BYTES:
                    raise cls._too_large(target.name)
                with archive.open(member) as handle:
                    raw = handle.read(MAX_BUNDLE_BYTES + 1)
        except zipfile.BadZipFile as error:
            raise ProfileError(
                f"{target.name} is not a valid ZIP archive: {error}"
            ) from None
        except (OSError, RuntimeError) as error:
            raise ProfileError(f"Could not read {target}: {error}") from None
        if len(raw) > MAX_BUNDLE_BYTES:
            raise cls._too_large(target.name)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ProfileError(
                f"{BUNDLE_MEMBER} inside {target.name} is not valid UTF-8: {error}"
            ) from None
        try:
            data = json.loads(text)
        except ValueError as error:
            raise ProfileError(
                f"{BUNDLE_MEMBER} inside {target.name} is not valid JSON: {error}"
            ) from None
        if not isinstance(data, dict):
            raise ProfileError(f"{target.name} does not contain a loom profile.")
        return cls.from_dict(data)

    @staticmethod
    def _too_large(name: str) -> ProfileError:
        limit = MAX_BUNDLE_BYTES // (1024 * 1024)
        return ProfileError(
            f"The loom profile in {name} is larger than {limit} MB. "
            "This is probably not a loom profile."
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LoomProfile:
        if str(data.get("format") or "") != FORMAT_NAME:
            raise ProfileError(
                "This file is not a loom profile (the format marker is missing)."
            )
        try:
            version = int(data.get("version") or 0)
        except (TypeError, ValueError):
            version = 0
        if version < 1:
            raise ProfileError("The loom profile does not declare a valid format version.")
        if version > FORMAT_VERSION:
            raise ProfileError(
                f"This profile uses format {version}, but this loom understands "
                f"format {FORMAT_VERSION}. Update loom first."
            )

        channel = str(data.get("channel") or "").strip()
        if channel not in CHANNELS:
            raise ProfileError(
                f"The profile uses an unknown nixpkgs channel: {channel or 'none'}. "
                "Supported channels are unstable, 26.11, and 26.05."
            )

        warnings: list[str] = []
        packages: list[ProfilePackage] = []
        seen: set[str] = set()
        raw_packages = data.get("packages")
        if raw_packages is not None and not isinstance(raw_packages, list):
            raise ProfileError("The profile's package list is malformed.")
        for value in raw_packages or []:
            package = ProfilePackage.from_value(value)
            if package is None:
                warnings.append("Skipped an invalid package entry.")
                continue
            if package.attr in seen:
                continue
            seen.add(package.attr)
            packages.append(package)

        system = _clean_attrs(data.get("system_packages"), skip=seen)
        raw_system = data.get("system_packages")
        if raw_system is not None and not isinstance(raw_system, list):
            raise ProfileError("The profile's system package list is malformed.")
        queue = _clean_attrs(data.get("wishlist"), skip=seen | set(system))

        settings = data.get("settings")
        if settings is not None and not isinstance(settings, dict):
            warnings.append("Ignored malformed settings in the profile.")
            settings = {}
        source = data.get("source")
        if not isinstance(source, dict):
            source = {}

        return cls(
            channel=channel,
            packages=packages,
            system_packages=system,
            wishlist=queue,
            settings=dict(settings or {}),
            created_at=str(data.get("created_at") or ""),
            loom_version=str(data.get("loom_version") or ""),
            source=dict(source),
            warnings=warnings,
        )


__all__ = [
    "BUNDLE_MEMBER",
    "DEFAULT_FILENAME",
    "FORMAT_NAME",
    "FORMAT_VERSION",
    "INSTRUCTIONS_MEMBER",
    "LoomProfile",
    "MAX_BUNDLE_BYTES",
    "ProfileError",
    "ProfilePackage",
    "README_MEMBER",
]
