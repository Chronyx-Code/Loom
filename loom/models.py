"""Typed models shared by loom's services and UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .util import (
    clean_attr,
    human_count,
    last_attr_part,
    platform_summary,
)


@dataclass(slots=True)
class Package:
    """A nixpkgs package, normalised from the search index."""

    attr: str
    name: str = ""
    version: str = ""
    description: str = ""
    homepage: tuple[str, ...] = ()
    licenses: tuple[str, ...] = ()
    platforms: tuple[str, ...] = ()
    maintainers: tuple[str, ...] = ()
    programs: tuple[str, ...] = ()
    position: str = ""
    popularity: int = 0
    dep_count: int = 0
    channel: str = ""
    installed: bool = False

    def __post_init__(self) -> None:
        self.attr = clean_attr(self.attr.strip())
        if not self.name:
            self.name = self.attr
        self.homepage = tuple(item for item in self.homepage if item)
        self.licenses = tuple(item for item in self.licenses if item)
        self.platforms = tuple(item for item in self.platforms if item)
        self.maintainers = tuple(item for item in self.maintainers if item)
        self.programs = tuple(item for item in self.programs if item)

    @property
    def display_name(self) -> str:
        return self.name or self.attr

    @property
    def version_label(self) -> str:
        return self.version or "unknown"

    @property
    def primary_homepage(self) -> str:
        return self.homepage[0] if self.homepage else ""

    @property
    def license_label(self) -> str:
        return ", ".join(self.licenses) if self.licenses else "Unknown"

    @property
    def platform_label(self) -> str:
        return platform_summary(self.platforms)

    @property
    def popularity_label(self) -> str:
        if self.popularity > 0:
            return f"Packaged by {human_count(self.popularity)} distributions"
        return "No popularity data"

    @property
    def is_library_like(self) -> bool:
        """Heuristic used by the "apps only" search filter."""

        if self.programs:
            return False
        attr = self.attr
        set_prefixes = (
            "python3Packages.",
            "python3.",
            "python3",
            "haskellPackages.",
            "perlPackages.",
            "nodePackages.",
            "ocamlPackages.",
            "rubyPackages.",
            "phpPackages.",
            "luaPackages.",
            "rPackages.",
            "emacsPackages.",
            "vimPlugins.",
            "linuxPackages.",
            "lib.",
        )
        if attr.startswith(set_prefixes):
            return True
        # libX11 and libpng are libraries; libreoffice and librewolf are apps.
        return bool(attr.startswith("lib") and len(attr) > 3 and attr[3].isupper())

    @classmethod
    def from_hit(cls, hit: dict[str, Any], channel: str = "") -> Package:
        source = hit.get("_source", hit)
        attr = str(source.get("package_attr_name") or source.get("attr") or "").strip()
        pname = str(source.get("package_pname") or "").strip()
        version = str(source.get("package_pversion") or source.get("version") or "").strip()
        description = str(source.get("package_description") or "").strip()

        labels: list[str] = []
        license_set = source.get("package_license_set")
        if isinstance(license_set, list):
            labels.extend(str(item) for item in license_set if item)
        if not labels:
            for item in source.get("package_license") or []:
                if isinstance(item, dict):
                    label = item.get("shortName") or item.get("spdxId") or item.get("fullName")
                else:
                    label = item
                if label:
                    labels.append(str(label))

        maintainers: list[str] = []
        for item in source.get("package_maintainers") or []:
            if isinstance(item, dict):
                name = item.get("github") or item.get("name")
                if name:
                    maintainers.append(str(name))
            elif item:
                maintainers.append(str(item))

        popularity = source.get("package_repology_repos") or 0
        try:
            popularity = int(popularity)
        except (TypeError, ValueError):
            popularity = 0

        dep_count = source.get("package_dep_count") or 0
        try:
            dep_count = int(dep_count)
        except (TypeError, ValueError):
            dep_count = 0

        return cls(
            attr=attr,
            name=pname or attr,
            version=version,
            description=description,
            homepage=tuple(str(item) for item in (source.get("package_homepage") or [])),
            licenses=tuple(labels),
            platforms=tuple(str(item) for item in (source.get("package_platforms") or [])),
            maintainers=tuple(maintainers),
            programs=tuple(str(item) for item in (source.get("package_programs") or [])),
            position=str(source.get("package_position") or ""),
            popularity=popularity,
            dep_count=dep_count,
            channel=channel,
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Package:
        return cls(
            attr=str(data.get("attr") or ""),
            name=str(data.get("name") or ""),
            version=str(data.get("version") or ""),
            description=str(data.get("description") or ""),
            homepage=tuple(data.get("homepage") or ()),
            licenses=tuple(data.get("licenses") or ()),
            platforms=tuple(data.get("platforms") or ()),
            maintainers=tuple(data.get("maintainers") or ()),
            programs=tuple(data.get("programs") or ()),
            position=str(data.get("position") or ""),
            popularity=int(data.get("popularity") or 0),
            dep_count=int(data.get("dep_count") or 0),
            channel=str(data.get("channel") or ""),
            installed=bool(data.get("installed", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "attr": self.attr,
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "homepage": list(self.homepage),
            "licenses": list(self.licenses),
            "platforms": list(self.platforms),
            "maintainers": list(self.maintainers),
            "programs": list(self.programs),
            "position": self.position,
            "popularity": self.popularity,
            "dep_count": self.dep_count,
            "channel": self.channel,
        }


@dataclass(slots=True)
class NewPackage:
    """A package discovered from a nixpkgs ``init`` commit."""

    attr: str
    version: str = ""
    description: str = ""
    added_at: str = ""
    commit: str = ""
    url: str = ""
    homepage: tuple[str, ...] = ()
    licenses: tuple[str, ...] = ()
    platforms: tuple[str, ...] = ()
    popularity: int = 0
    channel: str = "unstable"
    seen: bool = False
    source: str = "nixpkgs"

    def to_package(self, channel: str | None = None) -> Package:
        return Package(
            attr=self.attr,
            name=self.attr,
            version=self.version,
            description=self.description,
            homepage=self.homepage,
            licenses=self.licenses,
            platforms=self.platforms,
            popularity=self.popularity,
            channel=channel or self.channel,
        )

    @classmethod
    def from_package(cls, package: Package, added_at: str = "", commit: str = "", url: str = "") -> NewPackage:
        return cls(
            attr=package.attr,
            version=package.version,
            description=package.description,
            added_at=added_at,
            commit=commit,
            url=url,
            homepage=package.homepage,
            licenses=package.licenses,
            platforms=package.platforms,
            popularity=package.popularity,
            channel=package.channel,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "attr": self.attr,
            "version": self.version,
            "description": self.description,
            "added_at": self.added_at,
            "commit": self.commit,
            "url": self.url,
            "homepage": list(self.homepage),
            "licenses": list(self.licenses),
            "platforms": list(self.platforms),
            "popularity": self.popularity,
            "channel": self.channel,
            "seen": self.seen,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> NewPackage:
        return cls(
            attr=str(data.get("attr") or ""),
            version=str(data.get("version") or ""),
            description=str(data.get("description") or ""),
            added_at=str(data.get("added_at") or ""),
            commit=str(data.get("commit") or ""),
            url=str(data.get("url") or ""),
            homepage=tuple(data.get("homepage") or ()),
            licenses=tuple(data.get("licenses") or ()),
            platforms=tuple(data.get("platforms") or ()),
            popularity=int(data.get("popularity") or 0),
            channel=str(data.get("channel") or "unstable"),
            seen=bool(data.get("seen", False)),
            source=str(data.get("source") or "nixpkgs"),
        )


@dataclass(slots=True)
class InstalledPackage:
    """An element in a Nix profile."""

    element: str
    attr: str
    version: str = ""
    store_paths: tuple[str, ...] = ()
    size: int = 0
    original_url: str = ""
    active: bool = True
    description: str = ""

    @property
    def name(self) -> str:
        return last_attr_part(self.attr) or self.element

    @property
    def display_version(self) -> str:
        return self.version or "unknown"

    @property
    def primary_store_path(self) -> str:
        for path in self.store_paths:
            if not path.endswith(("-man", "-dev", "-doc")):
                return path
        return self.store_paths[0] if self.store_paths else ""

    def to_package(self, channel: str = "") -> Package:
        return Package(
            attr=self.attr,
            name=self.name,
            version=self.version,
            description=self.description,
            channel=channel,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "element": self.element,
            "attr": self.attr,
            "version": self.version,
            "store_paths": list(self.store_paths),
            "size": self.size,
            "original_url": self.original_url,
            "active": self.active,
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> InstalledPackage:
        return cls(
            element=str(data.get("element") or ""),
            attr=str(data.get("attr") or ""),
            version=str(data.get("version") or ""),
            store_paths=tuple(data.get("store_paths") or ()),
            size=int(data.get("size") or 0),
            original_url=str(data.get("original_url") or ""),
            active=bool(data.get("active", True)),
            description=str(data.get("description") or ""),
        )


@dataclass(slots=True)
class SystemInfo:
    nixos_version: str = ""
    kernel: str = ""
    generation: int | None = None
    generation_count: int = 0
    store_size: int | None = None
    disk_total: int | None = None
    disk_free: int | None = None
    config_file: str = ""
    profile_generation: int | None = None
    profile_path: str = ""
    error: str = ""

    @property
    def generation_label(self) -> str:
        if self.generation is None:
            return "—"
        return f"{self.generation} of {self.generation_count}"

    @property
    def disk_label(self) -> str:
        if self.disk_free is None:
            return "—"
        from .util import human_size

        return f"{human_size(self.disk_free)} free"


@dataclass(slots=True)
class InstalledSnapshot:
    packages: list[InstalledPackage] = field(default_factory=list)
    system: SystemInfo = field(default_factory=SystemInfo)
    error: str = ""
    profile_exists: bool = False

    @property
    def total_size(self) -> int:
        return sum(pkg.size for pkg in self.packages)

    @property
    def names(self) -> set[str]:
        values: set[str] = set()
        for pkg in self.packages:
            values.add(pkg.element)
            values.add(pkg.attr)
            values.add(pkg.name)
        return values


@dataclass(slots=True)
class SearchResult:
    packages: list[Package] = field(default_factory=list)
    total: int = 0
    channel: str = ""
    query: str = ""
    took_ms: int = 0

    @property
    def count(self) -> int:
        return len(self.packages)


@dataclass(slots=True)
class Collection:
    id: str
    title: str
    icon: str
    tagline: str
    attrs: tuple[str, ...]
    accent: str = "#7ebae4"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Collection:
        return cls(
            id=str(data.get("id") or ""),
            title=str(data.get("title") or ""),
            icon=str(data.get("icon") or "◇"),
            tagline=str(data.get("tagline") or ""),
            attrs=tuple(str(item) for item in data.get("attrs") or ()),
            accent=str(data.get("accent") or "#7ebae4"),
        )

    @property
    def size(self) -> int:
        return len(self.attrs)


@dataclass(slots=True)
class InstallJob:
    kind: str
    title: str
    argv: tuple[str, ...]
    package: Package | None = None
    element: str | None = None
    subtitle: str = ""
    demo_lines: tuple[str, ...] = ()


@dataclass(slots=True)
class OperationResult:
    jobs: int = 0
    succeeded: int = 0
    failed: int = 0
    cancelled: bool = False
    kind: str = ""
    packages: list[Package] = field(default_factory=list)
    elements: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)


@dataclass(slots=True)
class WeaveResult:
    """The outcome of writing to the NixOS system configuration."""

    added: list[str] = field(default_factory=list)
    path: str = ""
    backup: str = ""
    rebuilt: bool = False
    failed: bool = False
    cancelled: bool = False
    messages: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ActivityEntry:
    timestamp: str
    action: str
    title: str
    success: bool
    detail: str = ""
