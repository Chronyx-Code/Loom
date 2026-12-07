"""Sample data and offline services for ``loom --demo``.

Demo mode never invokes Nix. It is useful for trying the interface, taking
screenshots, and working on the UI on machines that are not running NixOS.
"""

from __future__ import annotations

import asyncio

from .models import (
    Collection,
    InstalledPackage,
    NewPackage,
    Package,
    SearchResult,
)
from .services.catalog import CatalogResult
from .services.new_packages import NewScanReport
from .util import iso_now


def _pkg(
    attr: str,
    version: str,
    description: str,
    *,
    licenses: tuple[str, ...] = ("MIT",),
    popularity: int = 10,
    homepage: str = "",
    programs: tuple[str, ...] = (),
    platforms: tuple[str, ...] = ("x86_64-linux", "aarch64-linux"),
) -> Package:
    return Package(
        attr=attr,
        name=attr.rsplit(".", 1)[-1],
        version=version,
        description=description,
        licenses=licenses,
        popularity=popularity,
        homepage=(homepage,) if homepage else (),
        programs=programs or (attr.rsplit(".", 1)[-1],),
        platforms=platforms,
        channel="unstable",
        maintainers=("loom",),
    )


DEMO_PACKAGES: tuple[Package, ...] = (
    _pkg("firefox", "161.0", "Web browser built from Firefox source tree", licenses=("MPL-2.0",), popularity=149, homepage="https://www.mozilla.org/firefox/", programs=("firefox",)),
    _pkg("git", "2.56.1", "Distributed version control system", licenses=("GPL-2.0",), popularity=310, homepage="https://git-scm.com", programs=("git",)),
    _pkg("neovim", "0.12.6", "Vim-fork focused on extensibility and usability", licenses=("Apache-2.0",), popularity=200, homepage="https://neovim.io", programs=("nvim",)),
    _pkg("ripgrep", "16.0.0", "Fast line-oriented search tool that respects .gitignore", licenses=("MIT", "Unlicense"), popularity=180, homepage="https://github.com/BurntSushi/ripgrep", programs=("rg",)),
    _pkg("btop", "1.4.5", "Resource monitor with a colorful, responsive interface", popularity=120, homepage="https://github.com/aristocratos/btop", programs=("btop",)),
    _pkg("htop", "3.4.1", "Interactive process viewer", licenses=("GPL-2.0",), popularity=250, programs=("htop",)),
    _pkg("vscode", "1.148.0", "Visual Studio Code editor", licenses=("MIT", "Unfree"), popularity=170, homepage="https://code.visualstudio.com", programs=("code",)),
    _pkg("obsidian", "1.10.6", "Knowledge base that works on local Markdown files", licenses=("Unfree",), popularity=80, homepage="https://obsidian.md", programs=("obsidian",)),
    _pkg("steam", "1.0.0.82", "Digital distribution platform for games", licenses=("Unfree",), popularity=140, homepage="https://store.steampowered.com", programs=("steam",)),
    _pkg("blender", "4.5.2", "3D creation suite", licenses=("GPL-2.0",), popularity=160, homepage="https://www.blender.org", programs=("blender",)),
    _pkg("gimp", "3.0.4", "GNU Image Manipulation Program", licenses=("GPL-2.0",), popularity=220, homepage="https://www.gimp.org", programs=("gimp",)),
    _pkg("mpv", "0.40.0", "General-purpose media player", licenses=("GPL-2.0",), popularity=180, homepage="https://mpv.io", programs=("mpv",)),
    _pkg("obs-studio", "32.0.2", "Video recording and live streaming software", licenses=("GPL-2.0",), popularity=110, homepage="https://obsproject.com", programs=("obs",)),
    _pkg("discord", "1.0.118", "Chat for communities and friends", licenses=("Unfree",), popularity=100, homepage="https://discord.com", programs=("discord",)),
    _pkg("spotify", "1.2.68", "Music streaming service", licenses=("Unfree",), popularity=90, homepage="https://open.spotify.com", programs=("spotify",)),
    _pkg("python3", "3.14.10", "High-level dynamically-typed programming language", licenses=("PSF-2.0",), popularity=400, homepage="https://www.python.org", programs=("python3",)),
    _pkg("nodejs", "24.11.0", "Event-driven I/O framework for the V8 JavaScript engine", licenses=("MIT",), popularity=350, homepage="https://nodejs.org", programs=("node",)),
    _pkg("rustup", "1.28.2", "Rust toolchain installer", licenses=("MIT", "Apache-2.0"), popularity=140, homepage="https://rustup.rs", programs=("rustup",)),
    _pkg("go", "1.25.4", "Go programming language", licenses=("BSD-3-Clause",), popularity=300, homepage="https://go.dev", programs=("go",)),
    _pkg("docker", "28.5.1", "Container engine", licenses=("Apache-2.0",), popularity=210, homepage="https://www.docker.com", programs=("docker",)),
    _pkg("podman", "5.7.0", "Daemonless container engine", licenses=("Apache-2.0",), popularity=120, homepage="https://podman.io", programs=("podman",)),
    _pkg("kubectl", "1.34.2", "Kubernetes command-line tool", licenses=("Apache-2.0",), popularity=130, homepage="https://kubernetes.io", programs=("kubectl",)),
    _pkg("fastfetch", "2.55.0", "Fast system information tool", popularity=100, homepage="https://github.com/fastfetch-cli/fastfetch", programs=("fastfetch",)),
    _pkg("fzf", "0.67.0", "Fuzzy finder for the command line", licenses=("MIT",), popularity=190, programs=("fzf",)),
    _pkg("zoxide", "0.9.8", "Smarter cd command", licenses=("MIT",), popularity=130, programs=("zoxide",)),
    _pkg("bat", "0.26.1", "Cat clone with syntax highlighting", licenses=("MIT", "Apache-2.0"), popularity=160, programs=("bat",)),
    _pkg("fd", "10.3.0", "Simple, fast alternative to find", licenses=("MIT", "Apache-2.0"), popularity=150, programs=("fd",)),
    _pkg("eza", "0.23.4", "Modern replacement for ls", licenses=("MIT",), popularity=110, programs=("eza",)),
    _pkg("jq", "1.8.1", "Lightweight JSON processor", licenses=("MIT",), popularity=300, programs=("jq",)),
    _pkg("yq", "4.48.2", "YAML processor", licenses=("MIT",), popularity=90, programs=("yq",)),
    _pkg("curl", "8.17.0", "Command-line tool for transferring data", licenses=("curl",), popularity=350, programs=("curl",)),
    _pkg("wget", "1.25.0", "Network downloader", licenses=("GPL-3.0",), popularity=300, programs=("wget",)),
    _pkg("libreoffice", "26.2.0", "Comprehensive office suite", licenses=("MPL-2.0",), popularity=200, programs=("libreoffice",)),
    _pkg("onlyoffice-desktopeditors", "9.2.1", "Office suite compatible with Microsoft formats", licenses=("AGPL-3.0",), popularity=60, programs=("onlyoffice-desktopeditors",)),
    _pkg("thunderbird", "140.5.0", "Full-featured email client", licenses=("MPL-2.0",), popularity=150, programs=("thunderbird",)),
    _pkg("keepassxc", "2.7.10", "KeePass-compatible password manager", licenses=("GPL-2.0",), popularity=130, programs=("keepassxc",)),
    _pkg("bitwarden-desktop", "2026.11.0", "Password manager desktop app", licenses=("GPL-3.0",), popularity=80, programs=("bitwarden",)),
    _pkg("wireshark", "4.6.1", "Network protocol analyzer", licenses=("GPL-2.0",), popularity=120, programs=("wireshark",)),
    _pkg("nmap", "7.98", "Network exploration and security scanner", licenses=("GPL-2.0",), popularity=180, programs=("nmap",)),
    _pkg("yt-dlp", "2026.11.17", "Feature-rich command-line audio/video downloader", licenses=("Unlicense",), popularity=150, programs=("yt-dlp",)),
    _pkg("qbittorrent", "5.1.4", "BitTorrent client", licenses=("GPL-2.0",), popularity=140, programs=("qbittorrent",)),
    _pkg("syncthing", "2.0.13", "Continuous file synchronization", licenses=("MPL-2.0",), popularity=150, programs=("syncthing",)),
    _pkg("lutris", "0.5.19", "Open gaming platform", licenses=("GPL-3.0",), popularity=70, programs=("lutris",)),
    _pkg("heroic", "2.20.0", "Epic, GOG, and Amazon Games launcher", licenses=("GPL-3.0",), popularity=50, programs=("heroic",)),
    _pkg("mangohud", "0.8.3", "Vulkan/OpenGL overlay for monitoring FPS", licenses=("MIT",), popularity=80, programs=("mangohud",)),
    _pkg("wine", "11.0", "Compatibility layer for running Windows applications", licenses=("LGPL-2.1",), popularity=160, programs=("wine",)),
    _pkg("prismlauncher", "9.4.0", "Minecraft launcher", licenses=("GPL-3.0",), popularity=70, programs=("prismlauncher",)),
    _pkg("bottles", "61.0", "Run Windows software on Linux", licenses=("GPL-3.0",), popularity=50, programs=("bottles",)),
    _pkg("vscodium", "1.105.1", "Community-driven build of VS Code", licenses=("MIT",), popularity=90, programs=("codium",)),
    _pkg("helix", "25.07.1", "Post-modern modal text editor", licenses=("MPL-2.0",), popularity=100, programs=("hx",)),
    _pkg("zed-editor", "0.210.4", "High-performance collaborative editor", licenses=("GPL-3.0",), popularity=70, programs=("zed",)),
    _pkg("starship", "1.23.0", "Cross-shell prompt", licenses=("ISC",), popularity=120, programs=("starship",)),
    _pkg("tmux", "3.5a", "Terminal multiplexer", licenses=("ISC",), popularity=240, programs=("tmux",)),
    _pkg("zellij", "0.43.1", "Terminal workspace and multiplexer", licenses=("MIT",), popularity=80, programs=("zellij",)),
    _pkg("lazygit", "0.57.0", "Simple terminal UI for git", licenses=("MIT",), popularity=120, programs=("lazygit",)),
    _pkg("direnv", "2.37.1", "Environment switcher for the shell", licenses=("MIT",), popularity=140, programs=("direnv",)),
    _pkg("just", "1.43.0", "Command runner", licenses=("CC0-1.0",), popularity=100, programs=("just",)),
    _pkg("tree", "2.2.1", "Directory listing utility", licenses=("GPL-2.0",), popularity=200, programs=("tree",)),
    _pkg("unzip", "6.0", "Extraction utility for .zip archives", licenses=("Info-ZIP",), popularity=200, programs=("unzip",)),
    _pkg("file", "5.46", "File type identification utility", licenses=("BSD-2-Clause",), popularity=200, programs=("file",)),
)

DEMO_NEW: tuple[NewPackage, ...] = (
    NewPackage(
        attr="jagex-launcher",
        version="0.1.8",
        description="Official Jagex Launcher for RuneScape game clients",
        added_at="2026-12-01T02:16:18Z",
        commit="d3961a35fa11e8e40aee7eff1be9c8950a243f9cd4609529",
        url="https://github.com/NixOS/nixpkgs/commit/d3961a35fa11e8e40aee7eff1be9c8950a243f9cd4609529",
        homepage=("https://www.runescape.com/",),
        licenses=("unfree",),
        platforms=("x86_64-linux",),
    ),
    NewPackage(
        attr="toothspin",
        version="0.7.1",
        description="TUI for browsing and managing Bluetooth devices",
        added_at="2026-11-30T18:47:23Z",
        commit="6c4ad70fdcfa11e8e40aee7eff1be9c8950a243f9cd4609529",
        url="https://github.com/NixOS/nixpkgs/commit/6c4ad70fdcfa11e8e40aee7eff1be9c8950a243f9cd4609529",
        licenses=("MIT",),
        platforms=("x86_64-linux", "aarch64-linux"),
    ),
    NewPackage(
        attr="secilc",
        version="3.11",
        description="SELinux C policy compiler and tooling",
        added_at="2026-11-30T16:08:42Z",
        commit="808be94bc2fa11e8e40aee7eff1be9c8950a243f9cd4609529",
        url="https://github.com/NixOS/nixpkgs/commit/808be94bc2fa11e8e40aee7eff1be9c8950a243f9cd4609529",
        licenses=("BSD-2-Clause",),
        platforms=("x86_64-linux", "aarch64-linux"),
    ),
    NewPackage(
        attr="kora",
        version="1.2.0",
        description="Tiny terminal kanban board with local-first storage",
        added_at="2026-11-29T21:11:09Z",
        commit="0000000000000000000000000000000000000000",
        url="https://github.com/NixOS/nixpkgs",
        licenses=("MIT",),
        platforms=("x86_64-linux",),
    ),
    NewPackage(
        attr="radiowave",
        version="0.4.3",
        description="Internet radio player for the command line",
        added_at="2026-11-28T17:43:55Z",
        commit="0000000000000000000000000000000000000001",
        url="https://github.com/NixOS/nixpkgs",
        licenses=("GPL-3.0",),
        platforms=("x86_64-linux", "aarch64-linux"),
    ),
    NewPackage(
        attr="pebble",
        version="2.1.0",
        description="Minimal static site generator written in Zig",
        added_at="2026-11-27T09:12:00Z",
        commit="0000000000000000000000000000000000000002",
        url="https://github.com/NixOS/nixpkgs",
        licenses=("MIT",),
        platforms=("x86_64-linux", "aarch64-linux", "aarch64-darwin"),
    ),
)

_DEMO_BY_ATTR = {pkg.attr: pkg for pkg in DEMO_PACKAGES}


class DemoSearch:
    """In-memory search provider with the same surface as SearchClient."""

    channel = "unstable"
    online: bool | None = True
    last_error = ""

    async def search(self, query: str, *, limit: int = 50, sort: str = "relevance") -> SearchResult:
        query = " ".join((query or "").lower().split())
        await asyncio.sleep(0.06)
        if query:
            matches = [
                pkg
                for pkg in DEMO_PACKAGES
                if query in pkg.attr.lower()
                or query in pkg.name.lower()
                or query in pkg.description.lower()
            ]
            if not matches:
                # Give the demo a few believable near-misses.
                matches = [
                    pkg
                    for pkg in DEMO_PACKAGES
                    if any(token and token in pkg.attr.lower() for token in query.split())
                ]
        else:
            matches = list(DEMO_PACKAGES)
        if sort == "name":
            matches.sort(key=lambda pkg: pkg.attr.lower())
        else:
            matches.sort(key=lambda pkg: (pkg.popularity, pkg.attr), reverse=True)
        return SearchResult(
            packages=matches[:limit],
            total=len(matches),
            channel="unstable",
            query=query,
            took_ms=7,
        )

    async def get_by_attrs(self, attrs) -> dict[str, Package]:
        await asyncio.sleep(0.02)
        return {attr: _DEMO_BY_ATTR[attr] for attr in attrs if attr in _DEMO_BY_ATTR}

    def set_channel(self, channel: str) -> None:
        self.channel = channel

    async def close(self) -> None:
        return None


class DemoCatalog:
    """Curated catalog backed by demo data."""

    def __init__(self, real_catalog) -> None:
        self.catalog = real_catalog
        self.curated = real_catalog.catalog
        self.collections = real_catalog.collections

    def collection(self, collection_id: str) -> Collection | None:
        return self.catalog.collection(collection_id)

    async def popular(self, *, force: bool = False) -> CatalogResult:
        attrs = [attr for attr in self.curated.popular_attrs if attr in _DEMO_BY_ATTR]
        packages = [self._package(attr) for attr in attrs]
        return CatalogResult(packages=packages, fetched_at=iso_now(), from_cache=False)

    async def collection_packages(self, collection: Collection, *, force: bool = False) -> CatalogResult:
        packages = [self._package(attr) for attr in collection.attrs if attr in _DEMO_BY_ATTR]
        return CatalogResult(packages=packages, fetched_at=iso_now(), from_cache=False)

    async def all_curated(self, *, force: bool = False) -> CatalogResult:
        packages = list(DEMO_PACKAGES)
        return CatalogResult(packages=packages, fetched_at=iso_now(), from_cache=False)

    def cache_age_text(self) -> str:
        return "demo data"

    @staticmethod
    def _package(attr: str) -> Package:
        package = _DEMO_BY_ATTR[attr]
        # Return a copy so UI mutations (installed flag) cannot leak.
        return Package.from_dict(package.to_dict())


class DemoNewPackages:
    """Seeded new-package feed with a simulated rescan."""

    def __init__(self) -> None:
        self._packages = [NewPackage.from_dict(item.to_dict()) for item in DEMO_NEW]
        for item in self._packages:
            item.seen = item.attr in {"secilc", "pebble"}
        self.last_search_at = iso_now()
        self.last_error = ""
        self.rate_reset = ""
        self.pending_count = 0
        self._search_remaining: int | None = 9
        self._core_remaining: int | None = 54

    @property
    def packages(self) -> list[NewPackage]:
        return sorted(self._packages, key=lambda item: item.added_at, reverse=True)

    @property
    def unseen_count(self) -> int:
        return sum(1 for item in self._packages if not item.seen)

    @property
    def search_remaining(self) -> int | None:
        return self._search_remaining

    @property
    def core_remaining(self) -> int | None:
        return self._core_remaining

    async def refresh(self, *, force: bool = False, inspect_limit: int | None = None) -> NewScanReport:
        await asyncio.sleep(0.5 if force else 0.15)
        if force and not any(item.attr == "loomctl" for item in self._packages):
            self._packages.append(
                NewPackage(
                    attr="loomctl",
                    version="0.1.0",
                    description="Weave reproducible dev environments from a single TOML file",
                    added_at=iso_now(),
                    commit="0000000000000000000000000000000000000003",
                    url="https://github.com/NixOS/nixpkgs",
                    licenses=("MIT",),
                    platforms=("x86_64-linux", "aarch64-linux"),
                )
            )
        self.last_search_at = iso_now()
        self._search_remaining = max(0, (self._search_remaining or 0) - 1)
        self._core_remaining = max(0, (self._core_remaining or 0) - (13 if force else 1))
        return NewScanReport(
            packages=self.packages,
            added=1 if force else 0,
            inspected=12 if not force else 13,
            pending=0,
            last_search_at=self.last_search_at,
            search_remaining=self._search_remaining,
            core_remaining=self._core_remaining,
        )

    def mark_seen(self, attrs: list[str] | None = None) -> int:
        wanted = set(attrs) if attrs is not None else None
        changed = 0
        for item in self._packages:
            if wanted is not None and item.attr not in wanted:
                continue
            if not item.seen:
                item.seen = True
                changed += 1
        return changed

    def mark_seen_one(self, attr: str) -> bool:
        for item in self._packages:
            if item.attr == attr and not item.seen:
                item.seen = True
                return True
        return False

    def mark_all_seen(self) -> int:
        return self.mark_seen(None)

    async def close(self) -> None:
        return None


def demo_installed() -> list[InstalledPackage]:
    sizes = {
        "git": 231_000_000,
        "neovim": 38_000_000,
        "firefox": 310_000_000,
        "ripgrep": 9_500_000,
        "btop": 4_100_000,
    }
    items = [
        InstalledPackage(
            element=attr,
            attr=attr,
            version=_DEMO_BY_ATTR[attr].version,
            store_paths=(f"/nix/store/0000000000000000000000000000000{index}-{attr}-{_DEMO_BY_ATTR[attr].version}",),
            size=sizes[attr],
            original_url="github:NixOS/nixpkgs/nixos-unstable",
            active=True,
            description=_DEMO_BY_ATTR[attr].description,
        )
        for index, attr in enumerate(("git", "neovim", "firefox", "ripgrep", "btop"))
    ]
    return items


def demo_package(attr: str) -> Package | None:
    return _DEMO_BY_ATTR.get(attr)
