"""Shared visual building blocks for loom's interface.

Everything here renders to Rich ``Text`` so package strings can never be
interpreted as console markup. Colours come from the Nocturne palette so the
widgets and the stylesheet always agree.
"""

from __future__ import annotations

from datetime import datetime

from rich.text import Text
from textual.widgets import Static

from ..models import (
    ActivityEntry,
    Collection,
    InstalledPackage,
    InstalledSnapshot,
    NewPackage,
    Package,
    SystemInfo,
)
from ..util import human_count, human_size, relative_time, shorten, shorten_middle
from .palette import PALETTE, blend

P = PALETTE

# Palette -------------------------------------------------------------------

INK = P.bg
SURFACE = P.surface
SURFACE_LIGHT = P.surface_alt
BORDER = P.border
ICE = P.accent
ICE_BRIGHT = P.accent_bright
VIOLET = P.secondary
VIOLET_BRIGHT = P.secondary_bright
MINT = P.success
GOLD = P.warning
ROSE = P.error
AMBER = P.warning
TEXT = P.text
BRIGHT = P.bright
MUTED = P.muted
FAINT = P.faint
GHOST = P.ghost
TRACK = P.track

INSTALLED_STYLE = f"bold {MINT}"
ACCENT = ICE
SELECTION = P.selection
SELECTION_FOCUS = P.selection_focus

DESCRIPTION_WIDTH = 62


def thread_gradient(position: float) -> str:
    """Accent → secondary → success, the loom's thread palette."""

    if position < 0.55:
        return blend(ICE, VIOLET, position / 0.55)
    return blend(VIOLET, MINT, (position - 0.55) / 0.45)


def pill(label: str, background: str, foreground: str = "") -> Text:
    text = Text()
    text.append(f" {label} ", style=f"bold {foreground or BRIGHT} on {background}")
    return text


# Hero ----------------------------------------------------------------------


def wordmark() -> Text:
    text = Text()
    text.append("◆ ", style=f"bold {ACCENT}")
    text.append("loom", style=f"bold {BRIGHT}")
    return text


def hero_text(
    *,
    channel: str,
    nixos_version: str,
    installed: int,
    queued: int,
    new_count: int,
    demo: bool,
    compact: bool = False,
) -> Text:
    text = wordmark()
    if compact:
        text.append("  ")
    else:
        text.append("   ")
        text.append("weave packages into your NixOS system", style=MUTED)
        text.append("\n")
        text.append("a quiet workbench for nixpkgs", style=FAINT)
        text.append("\n")

    text.append_text(pill(channel, blend(SURFACE, ACCENT, 0.16), ICE_BRIGHT))
    text.append(" ")
    system = nixos_version or ("demo system" if demo else "NixOS not detected")
    if not compact:
        text.append_text(
            pill(system, blend(SURFACE, VIOLET, 0.18), VIOLET_BRIGHT)
        )
        text.append(" ")
    text.append_text(pill(f"{installed} installed", blend(SURFACE, MINT, 0.16), MINT))
    text.append(" ")
    text.append_text(pill(f"{queued} queued", blend(SURFACE, GOLD, 0.16), GOLD))
    if new_count:
        text.append(" ")
        text.append_text(pill(f"{new_count} new", blend(SURFACE, ROSE, 0.16), ROSE))
    return text


# List rows -----------------------------------------------------------------


def package_row(
    package: Package,
    *,
    installed: bool = False,
    rank: int | None = None,
    note: str = "",
    compact: bool = False,
    description_width: int = DESCRIPTION_WIDTH,
) -> Text:
    text = Text()
    if rank is not None:
        text.append(f"{rank:02d}", style=f"bold {FAINT}")
        text.append("  ", style=FAINT)
    else:
        text.append("◇ ", style=GHOST)
    text.append(package.display_name, style=f"bold {BRIGHT}")
    text.append(f" · {package.version_label}", style=MUTED)
    if package.popularity:
        text.append("   ★ ", style=GOLD)
        text.append(human_count(package.popularity), style=GOLD)
    if installed:
        text.append("   ✓ installed", style=INSTALLED_STYLE)
    if note:
        text.append(f"   {note}", style=FAINT)
    if not compact:
        text.append("\n   ")
        description = package.description or "No description in the nixpkgs index."
        text.append(shorten(description, description_width), style=MUTED)
    return text


def new_package_row(
    package: NewPackage,
    *,
    seen: bool = False,
    compact: bool = False,
    description_width: int = DESCRIPTION_WIDTH,
) -> Text:
    text = Text()
    text.append("● " if not seen else "○ ", style=GOLD if not seen else GHOST)
    text.append(package.attr, style=f"bold {BRIGHT}")
    text.append(f" · {package.version or 'new'}", style=MUTED)
    text.append(f"   {relative_time(package.added_at)}", style=FAINT)
    if package.licenses and not compact:
        text.append(f"   {', '.join(package.licenses[:2])}", style=FAINT)
    text.append("\n   ")
    description = package.description or "Newly added to nixpkgs."
    text.append(shorten(description, description_width), style=MUTED)
    return text


def installed_row(package: InstalledPackage, *, note: str = "") -> Text:
    text = Text()
    text.append("▣ ", style=VIOLET)
    text.append(package.name, style=f"bold {BRIGHT}")
    text.append(f" · {package.display_version}", style=MUTED)
    if package.size:
        text.append(f"   {human_size(package.size)}", style=GOLD)
    if note:
        text.append(f"   {note}", style=FAINT)
    text.append("\n   ")
    text.append(shorten(package.description or package.attr, DESCRIPTION_WIDTH), style=MUTED)
    return text


def collection_row(collection: Collection) -> Text:
    text = Text()
    text.append(f"{collection.icon} ", style=collection.accent)
    text.append(collection.title, style=f"bold {BRIGHT}")
    text.append(f" · {collection.size} packages", style=FAINT)
    return text


def queue_row(package: Package) -> Text:
    text = Text()
    text.append("◇ ", style=GOLD)
    text.append(package.display_name, style=f"bold {BRIGHT}")
    text.append(f" · {package.version_label}", style=MUTED)
    text.append("\n   ")
    text.append(shorten(package.description or package.attr, 60), style=MUTED)
    return text


def sidebar_activity(entries: list[ActivityEntry]) -> Text:
    if not entries:
        return Text("No activity yet.", style=FAINT)
    text = Text()
    for index, entry in enumerate(entries[:2]):
        glyph = "✓" if entry.success else "✕"
        color = MINT if entry.success else ROSE
        text.append(f"{glyph} ", style=color)
        text.append(shorten(entry.title, 18), style=MUTED)
        text.append(f"\n  {relative_time(entry.timestamp)}", style=FAINT)
        if index == 0 and len(entries) > 1:
            text.append("\n")
    return text


def activity_lines(entries: list[ActivityEntry]) -> Text:
    if not entries:
        return Text(
            "No activity yet. Install a package and it will be noted here.",
            style=FAINT,
        )
    text = Text()
    for entry in entries[:4]:
        glyph = "✓" if entry.success else "✕"
        color = MINT if entry.success else ROSE
        text.append(f"{glyph} ", style=f"bold {color}")
        text.append(entry.title, style=TEXT)
        text.append(f"   {relative_time(entry.timestamp)}", style=FAINT)
        if entry.detail:
            text.append(f"\n   {shorten(entry.detail, 96)}", style=FAINT)
        text.append("\n")
    return text


# Detail bodies -------------------------------------------------------------


def _row(text: Text, label: str, value: str, style: str = TEXT, *, inline_limit: int = 24) -> None:
    """Write a label/value pair, dropping long values onto their own line.

    The side panels are narrower than the package-card modal, so values that
    would wrap mid-word are indented below the label instead.
    """

    if len(value) <= inline_limit:
        text.append(f"{label:<12}", style=FAINT)
        text.append(value, style=style)
        text.append("\n")
    else:
        text.append(f"{label}\n", style=FAINT)
        text.append(f"  {value}\n", style=style)


def package_details(
    package: Package,
    *,
    installed: bool = False,
    source: str = "",
    extra_note: str = "",
    added: str = "",
    commit: str = "",
) -> Text:
    text = Text()
    text.append(package.display_name, style=f"bold {BRIGHT}")
    text.append(f" · {package.version_label}", style=MUTED)
    text.append("\n")
    text.append(package.attr, style=ICE)
    if installed:
        text.append("   ✓ installed", style=INSTALLED_STYLE)
    text.append("\n")

    if source:
        text.append(f"\n{source}\n", style=VIOLET)
    if package.description:
        text.append("\n")
        text.append(package.description, style=TEXT)
        text.append("\n")

    text.append("\n")
    _row(text, "License", package.license_label)
    _row(text, "Platforms", package.platform_label)
    if package.popularity:
        _row(text, "Popularity", f"★ packaged by {human_count(package.popularity)} distributions", GOLD)
    else:
        _row(text, "Popularity", "not tracked by Repology")
    if package.maintainers:
        shown = ", ".join(package.maintainers[:3])
        more = f" +{len(package.maintainers) - 3}" if len(package.maintainers) > 3 else ""
        _row(text, "Maintainers", shown + more)
    if package.homepage:
        _row(text, "Homepage", shorten_middle(package.primary_homepage, 30), ICE)
    if package.programs:
        _row(text, "Programs", shorten(", ".join(package.programs), 34))
    if package.position:
        _row(text, "In nixpkgs", shorten_middle(package.position, 32), FAINT)
    if added:
        _row(text, "Added", f"{relative_time(added)}  ({added[:10]})", GOLD)
    if commit:
        _row(text, "Commit", commit[:12], FAINT)
    if extra_note:
        text.append("\n")
        text.append(extra_note, style=f"italic {FAINT}")
        text.append("\n")
    return text


def new_package_details(package: NewPackage, *, installed: bool = False) -> Text:
    base = package.to_package()
    note = (
        "New packages can appear here before search.nixos.org indexes them. "
        "Installing by attribute still evaluates against the channel."
    )
    return package_details(
        base,
        installed=installed,
        source="✦ newly introduced to nixpkgs",
        extra_note=note,
        added=package.added_at,
        commit=package.commit,
    )


def installed_details(package: InstalledPackage) -> Text:
    text = Text()
    text.append(package.name, style=f"bold {BRIGHT}")
    text.append(f" · {package.display_version}\n", style=MUTED)
    text.append(package.attr, style=ICE)
    text.append("\n")
    if package.description:
        text.append("\n")
        text.append(package.description, style=TEXT)
        text.append("\n")

    text.append("\n")
    _row(text, "Element", shorten_middle(package.element, 40))
    _row(text, "Size", human_size(package.size), GOLD)
    _row(text, "Status", "active" if package.active else "inactive", MINT if package.active else FAINT)
    if package.original_url:
        _row(text, "Source", shorten_middle(package.original_url, 30), ICE)
    if package.store_paths:
        text.append("\n")
        text.append("Store paths\n", style=f"bold {FAINT}")
        for path in package.store_paths[:4]:
            text.append(f"  {shorten_middle(path, 32)}\n", style=FAINT)
    text.append("\n")
    text.append("Press ", style=FAINT)
    text.append("x", style=f"bold {ROSE}")
    text.append(" to remove this package from your profile.", style=FAINT)
    return text


# System cards --------------------------------------------------------------


def system_cards(snapshot: InstalledSnapshot) -> list[Text]:
    system: SystemInfo = snapshot.system
    version = system.nixos_version or "not detected"
    cards = [
        (
            "NIXOS",
            version,
            f"{system.kernel or 'unknown kernel'}",
            f"generation {system.generation_label}",
            ICE,
        ),
        (
            "PROFILE",
            f"{len(snapshot.packages)} packages",
            human_size(snapshot.total_size),
            "user profile",
            VIOLET,
        ),
        (
            "NIX STORE",
            human_size(system.store_size),
            system.disk_label,
            "current system closure",
            MINT,
        ),
        (
            "CONFIG",
            shorten_middle(system.config_file, 24) if system.config_file else "not found",
            f"profile gen {system.profile_generation or '—'}",
            "nixos-rebuild ready",
            GOLD,
        ),
    ]
    rendered: list[Text] = []
    for label, value, sub, sub2, color in cards:
        text = Text()
        text.append(f"{label}\n", style=f"bold {FAINT}")
        text.append(f"{shorten(value, 24)}\n", style=f"bold {color}")
        text.append(f"{shorten(sub, 26)}\n", style=MUTED)
        text.append(shorten(sub2, 26), style=FAINT)
        rendered.append(text)
    return rendered


# Progress / install --------------------------------------------------------


class LoomMeter(Static):
    """A simple, readable progress bar with a thread gradient."""

    def __init__(self, **kwargs) -> None:
        super().__init__("", **kwargs)
        self.set_progress(0.0, "preparing")

    def set_progress(self, fraction: float, label: str = "", *, failed: bool = False) -> None:
        fraction = max(0.0, min(1.0, fraction))
        width = 44
        filled = round(width * fraction)
        text = Text()
        text.append("▐", style=GHOST)
        for index in range(width):
            if index < filled:
                color = blend(ROSE, GOLD, fraction) if failed else thread_gradient(index / (width - 1))
                text.append("━", style=color)
            else:
                text.append("─", style=TRACK)
        text.append("▌ ", style=GHOST)
        text.append(f"{fraction * 100:3.0f}%", style=f"bold {ROSE if failed else ICE}")
        if label:
            text.append("  ")
            text.append(label, style=MUTED)
        self.update(text)


# Misc ----------------------------------------------------------------------


def hint_line(items: list[tuple[str, str]]) -> Text:
    text = Text()
    key_background = blend(SURFACE, ACCENT, 0.16)
    for index, (key, description) in enumerate(items):
        text.append(f" {key} ", style=f"bold {ICE_BRIGHT} on {key_background}")
        text.append(f" {description}", style=MUTED)
        if index < len(items) - 1:
            text.append("   ", style=FAINT)
    return text


def empty_message(message: str) -> Text:
    text = Text()
    text.append("◇ ", style=GHOST)
    text.append(message, style=FAINT)
    return text


def count_line(count: int, noun: str, detail: str = "") -> Text:
    text = Text()
    text.append(f"{human_count(count)} ", style=f"bold {ICE}")
    text.append(f"{noun}", style=TEXT)
    if detail:
        text.append(f"  ·  {detail}", style=FAINT)
    return text


def date_label(value: str | datetime | None) -> str:
    return relative_time(value)
