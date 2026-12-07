"""Read and manage the user's Nix profile and NixOS system metadata."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
from pathlib import Path

from ..config import Settings
from ..models import InstalledPackage, InstalledSnapshot, SystemInfo
from ..util import clean_attr, human_size, iso_now, parse_iso, relative_time
from . import nix
from .search import SearchClient, SearchError


class InstalledService:
    """Lists profile elements, sizes, and NixOS system information."""

    def __init__(
        self,
        settings: Settings,
        *,
        search: SearchClient | None = None,
        profile: str | None = None,
        demo: bool = False,
        demo_packages: list[InstalledPackage] | None = None,
    ) -> None:
        self.settings = settings
        self.search = search
        self.profile = profile if profile is not None else settings.profile
        self.demo = demo
        self._demo_packages = demo_packages or []
        self._snapshot: InstalledSnapshot | None = None
        self._snapshot_at: str = ""
        self._lock = asyncio.Lock()

    @property
    def profile_path(self) -> Path:
        if self.profile:
            return Path(self.profile).expanduser()
        return nix.default_profile_path()

    @property
    def profile_display(self) -> str:
        return str(self.profile_path)

    async def snapshot(self, *, force: bool = False) -> InstalledSnapshot:
        async with self._lock:
            if not force and self._snapshot is not None and self._fresh():
                return self._snapshot
            if self.demo:
                self._snapshot = InstalledSnapshot(
                    packages=list(self._demo_packages),
                    system=self._demo_system(),
                    profile_exists=True,
                    error="",
                )
                self._snapshot_at = iso_now()
                return self._snapshot

            packages, list_error = await self._list_packages()
            system = await self._system_info()
            self._snapshot = InstalledSnapshot(
                packages=packages,
                system=system,
                error=list_error,
                profile_exists=bool(packages) or self.profile_path.exists(),
            )
            self._snapshot_at = iso_now()
            return self._snapshot

    def invalidate(self) -> None:
        self._snapshot = None
        self._snapshot_at = ""

    def _fresh(self) -> bool:
        parsed = parse_iso(self._snapshot_at)
        if parsed is None:
            return False
        from ..util import utcnow

        return (utcnow() - parsed).total_seconds() < 30

    async def _list_packages(self) -> tuple[list[InstalledPackage], str]:
        if not nix.nix_available():
            return [], "Nix is not installed or not on PATH."
        argv = nix.nix_argv("profile", "list", "--json")
        if self.profile:
            argv.extend(["--profile", str(Path(self.profile).expanduser())])
        result = await nix.run(argv, timeout=20)
        if not result.ok:
            # A brand new profile can legitimately be empty/missing.
            message = result.output or result.error
            if _looks_like_missing_profile(message):
                return [], ""
            return [], _friendly_nix_error(message)
        try:
            payload = json.loads(result.stdout)
        except ValueError:
            return [], "Could not read the output of `nix profile list`."
        elements = payload.get("elements")
        if not isinstance(elements, dict):
            return [], "Unexpected output from `nix profile list`."

        packages: list[InstalledPackage] = []
        all_paths: list[str] = []
        for key, value in elements.items():
            if not isinstance(value, dict):
                continue
            element = str(key)
            attr_path = str(value.get("attrPath") or element)
            attr = clean_attr(attr_path)
            paths = tuple(str(path) for path in value.get("storePaths") or [] if path)
            version = ""
            for path in paths:
                version = nix.version_from_store(path, attr) or nix.version_from_store(path, element)
                if version:
                    break
            if not version:
                version = str(value.get("version") or "")
            packages.append(
                InstalledPackage(
                    element=element,
                    attr=attr,
                    version=version,
                    store_paths=paths,
                    original_url=str(value.get("originalUrl") or value.get("url") or ""),
                    active=bool(value.get("active", True)),
                )
            )
            all_paths.extend(paths)

        sizes = await self._sizes(all_paths)
        for package in packages:
            package.size = sum(sizes.get(path, 0) for path in package.store_paths)
        packages.sort(key=lambda item: item.name.lower())
        await self._enrich(packages)
        return packages, ""

    async def _sizes(self, paths: list[str]) -> dict[str, int]:
        unique = [path for path in dict.fromkeys(paths) if path]
        if not unique:
            return {}
        # --json-format 2 exists in newer Nix; fall back to the older format.
        argv = nix.nix_argv(
            "path-info",
            "--json-format",
            "2",
            "--json",
            "--size",
            *unique,
        )
        result = await nix.run(argv, timeout=30)
        if not result.ok:
            argv = nix.nix_argv("path-info", "--json", "--size", *unique)
            result = await nix.run(argv, timeout=30)
        if not result.ok:
            return {}
        try:
            payload = json.loads(result.stdout)
        except ValueError:
            return {}
        raw_info = payload.get("info", payload) if isinstance(payload, dict) else {}
        if not isinstance(raw_info, dict):
            return {}
        sizes: dict[str, int] = {}
        for key, info in raw_info.items():
            if not isinstance(info, dict):
                continue
            try:
                size = int(info.get("narSize") or 0)
            except (TypeError, ValueError):
                size = 0
            full = key if str(key).startswith("/") else f"/nix/store/{key}"
            sizes[full] = size
        return sizes

    async def _enrich(self, packages: list[InstalledPackage]) -> None:
        if not packages or self.search is None:
            return
        attrs = [package.attr for package in packages if package.attr]
        try:
            found = await asyncio.wait_for(self.search.get_by_attrs(attrs), timeout=8)
        except (SearchError, TimeoutError):
            return
        for package in packages:
            metadata = found.get(package.attr)
            if metadata is None:
                continue
            if not package.description and metadata.description:
                package.description = metadata.description
            if not package.version and metadata.version:
                package.version = metadata.version

    async def _system_info(self) -> SystemInfo:
        info = SystemInfo(profile_path=str(self.profile_path))
        tasks = [
            self._nixos_version(),
            self._generations(),
            self._system_store_size(),
        ]
        nixos_version, generations, store_size = await asyncio.gather(*tasks)
        info.nixos_version = nixos_version
        if generations:
            current, total, kernel = generations
            info.generation = current
            info.generation_count = total
            info.kernel = kernel
        if not info.kernel:
            info.kernel = os.uname().release if hasattr(os, "uname") else ""
        info.store_size = store_size
        info.config_file = _config_file()
        info.profile_generation = _profile_generation(self.profile_path)
        try:
            usage = shutil.disk_usage("/nix/store")
            info.disk_total = usage.total
            info.disk_free = usage.free
        except OSError:
            try:
                usage = shutil.disk_usage("/")
                info.disk_total = usage.total
                info.disk_free = usage.free
            except OSError:
                pass
        return info

    async def _nixos_version(self) -> str:
        exe = shutil.which("nixos-version")
        if not exe:
            return ""
        result = await nix.run([exe], timeout=5)
        return result.stdout.strip() if result.ok else ""

    async def _generations(self) -> tuple[int, int, str] | None:
        exe = shutil.which("nixos-rebuild")
        if not exe:
            return None
        result = await nix.run([exe, "list-generations", "--json"], timeout=15)
        if not result.ok:
            return None
        try:
            generations = json.loads(result.stdout)
        except ValueError:
            return None
        if not isinstance(generations, list) or not generations:
            return None
        current = None
        for item in generations:
            if isinstance(item, dict) and item.get("current"):
                try:
                    current = int(item.get("generation"))
                except (TypeError, ValueError):
                    current = None
                break
        kernel = str(generations[0].get("kernelVersion") or "") if isinstance(generations[0], dict) else ""
        return current, len(generations), kernel

    async def _system_store_size(self) -> int | None:
        if not nix.nix_available():
            return None
        result = await nix.run(nix.nix_argv("path-info", "-Sh", "/run/current-system"), timeout=15)
        if not result.ok:
            return None
        return nix.parse_size_text(result.stdout)

    def _demo_system(self) -> SystemInfo:
        return SystemInfo(
            nixos_version="26.11 (demo)",
            kernel="6.18.65",
            generation=23,
            generation_count=23,
            store_size=9_800_000_000,
            disk_total=500_000_000_000,
            disk_free=312_000_000_000,
            config_file="/etc/nixos/configuration.nix",
            profile_generation=8,
            profile_path=str(self.profile_path),
        )

    def demo_add(self, package: InstalledPackage) -> None:
        if not any(item.attr == package.attr for item in self._demo_packages):
            self._demo_packages.append(package)
        self.invalidate()

    def demo_remove(self, element: str) -> None:
        self._demo_packages = [item for item in self._demo_packages if item.element != element]
        self.invalidate()

    def summary_line(self) -> str:
        if not self._snapshot:
            return "not loaded"
        return f"{len(self._snapshot.packages)} packages · {human_size(self._snapshot.total_size)}"

    def snapshot_age_text(self) -> str:
        return relative_time(self._snapshot_at) if self._snapshot_at else "never"


def _looks_like_missing_profile(message: str) -> bool:
    lowered = (message or "").lower()
    return any(
        phrase in lowered
        for phrase in (
            "does not exist",
            "no such file or directory",
            "profile is empty",
            "path does not exist",
        )
    )


def _friendly_nix_error(message: str) -> str:
    text = " ".join((message or "").split())
    if "experimental Nix feature" in text:
        return "Nix is too old or experimental features are unavailable."
    if "Permission denied" in text:
        return "Permission denied while reading the Nix profile."
    if not text:
        return "Could not read the Nix profile."
    return text[:300]


def _config_file() -> str:
    candidates = [
        "/etc/nixos/flake.nix",
        "/etc/nixos/configuration.nix",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return candidate
    return ""


def _profile_generation(profile_path: Path) -> int | None:
    try:
        target = os.readlink(profile_path)
    except OSError:
        return None
    match = re.search(r"profile-(\d+)-link", target)
    if match:
        return int(match.group(1))
    return None
