"""Settings: channel, profile, motion, and local data."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from rich.text import Text
from textual import on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, Select, Static, Switch

from .. import __version__
from ..config import CHANNEL_ORDER, CHANNELS
from ..util import human_size
from . import widgets as w

if TYPE_CHECKING:
    from .app import LoomApp


class SettingsPage(VerticalScroll):
    BINDINGS = [("ctrl+s", "save", "Save settings")]

    @property
    def loom(self) -> LoomApp:
        return cast("LoomApp", self.app)

    def compose(self):
        with Vertical(classes="settings-panel panel"):
            yield Static("LOOM PROFILE", classes="eyebrow")
            yield Static(
                Text(
                    "Carry this workspace to another machine. Download opens a "
                    "folder browser, then writes a ZIP with a README and "
                    "instructions; Build restores this machine from a profile "
                    "ZIP you already have."
                ),
                classes="setting-help",
            )
            with Horizontal(classes="setting-row setting-actions"):
                yield Button(
                    "Download my profile",
                    id="settings-profile-download",
                    variant="primary",
                )
                yield Button(
                    "Build from profile",
                    id="settings-profile-build",
                )
            yield Static(
                f"Default download: {self.loom.paths.profile_file}. Build verifies "
                "every package, installs what is missing, restores settings, and "
                "offers the system weave.",
                classes="setting-help",
            )

        with Vertical(classes="settings-panel panel"):
            yield Static("NIXPKGS CHANNEL", classes="eyebrow")
            with Horizontal(classes="setting-row"):
                yield Static("Channel used for search and installs", classes="setting-label")
                yield Select(
                    [
                        (
                            f"{CHANNELS[key].label}  ·  {CHANNELS[key].status}",
                            key,
                        )
                        for key in CHANNEL_ORDER
                    ],
                    value=self.loom.settings.channel,
                    allow_blank=False,
                    id="channel-select",
                    classes="setting-control",
                )
            yield Static(
                "New-package discovery always follows nixos-unstable. "
                "Search, curated shelves, and install refs follow this channel.",
                classes="setting-help",
            )

        with Vertical(classes="settings-panel panel"):
            yield Static("BEHAVIOUR", classes="eyebrow")
            with Horizontal(classes="setting-row setting-toggle"):
                yield Static("Reduce motion", classes="setting-label")
                yield Static(
                    "on" if self.loom.settings.reduce_motion else "off",
                    id="reduce-motion-state",
                    classes="switch-state",
                )
                yield Switch(value=self.loom.settings.reduce_motion, id="reduce-motion")
            with Horizontal(classes="setting-row setting-toggle"):
                yield Static("Confirm before removing packages", classes="setting-label")
                yield Static(
                    "on" if self.loom.settings.confirm_remove else "off",
                    id="confirm-remove-state",
                    classes="switch-state",
                )
                yield Switch(value=self.loom.settings.confirm_remove, id="confirm-remove")
            with Horizontal(classes="setting-row setting-toggle"):
                yield Static("Offer a NixOS system weave after installs", classes="setting-label")
                yield Static(
                    "on" if self.loom.settings.ask_weave else "off",
                    id="ask-weave-state",
                    classes="switch-state",
                )
                yield Switch(value=self.loom.settings.ask_weave, id="ask-weave")
            yield Static(
                "Motion controls the progress-bar animation. Confirmation protects "
                "your profile from accidental removals. A system weave always asks "
                "for approval and your sudo password separately.",
                classes="setting-help",
            )

        with Vertical(classes="settings-panel panel"):
            yield Static("PROFILE & SYSTEM", classes="eyebrow")
            with Horizontal(classes="setting-row"):
                yield Static("Profile path", classes="setting-label")
                yield Input(
                    value=self.loom.settings.profile,
                    placeholder=str(self.loom.installed_service.profile_path),
                    id="profile-input",
                    classes="setting-control",
                )
            with Horizontal(classes="setting-row"):
                yield Static("NixOS configuration", classes="setting-label")
                yield Input(
                    value=self.loom.settings.nixos_config,
                    placeholder="/etc/nixos/configuration.nix",
                    id="nixos-config-input",
                    classes="setting-control",
                )
            yield Static(
                "Profile installs use nix profile add and stay per-user. The NixOS "
                "configuration is only touched when you choose “Weave + rebuild” after "
                "an install; loom backs it up and runs sudo nixos-rebuild switch. "
                "Leave the config empty for /etc/nixos/configuration.nix.",
                classes="setting-help",
            )

        with Vertical(classes="settings-panel panel"):
            yield Static("LOCAL DATA", classes="eyebrow")
            yield Static(id="settings-data")
            with Horizontal(classes="setting-row setting-actions"):
                yield Button("Clear metadata cache", id="settings-clear")
                yield Button("Save changes", id="settings-save", variant="primary")
            yield Static(id="settings-status", classes="setting-help")

        with Vertical(classes="settings-panel panel"):
            yield Static("ABOUT", classes="eyebrow")
            yield Static(
                Text.from_markup(
                    f"[bold {w.BRIGHT}]loom[/] [dim]v{__version__}[/]\n\n"
                    "A keyboard-first companion for packages on NixOS. "
                    "Search the same index as search.nixos.org, discover freshly "
                    "merged packages from the NixOS/nixpkgs commit stream, install "
                    "into your user profile, and keep a record of what changed.\n\n"
                    f"[dim]Package search[/]  search.nixos.org\n"
                    f"[dim]New packages[/]    github.com/NixOS/nixpkgs\n"
                    f"[dim]Installs[/]        nix profile add · optional system weave\n"
                    f"[dim]License[/]         MIT"
                )
            )

    def on_mount(self) -> None:
        self._apply_layout()
        self.refresh_data()

    def on_resize(self) -> None:
        self._apply_layout()

    def _apply_layout(self) -> None:
        self.set_class(self.size.width < 76, "narrow")

    def activate(self) -> None:
        self._apply_layout()
        self.sync_from_settings()
        self.refresh_data()
        self.focus_primary()

    def focus_primary(self) -> None:
        self.query_one("#channel-select", Select).focus()

    def sync_from_settings(self) -> None:
        settings = self.loom.settings
        self.query_one("#channel-select", Select).value = settings.channel
        self.query_one("#reduce-motion", Switch).value = settings.reduce_motion
        self.query_one("#confirm-remove", Switch).value = settings.confirm_remove
        self.query_one("#ask-weave", Switch).value = settings.ask_weave
        self.query_one("#profile-input", Input).value = settings.profile
        self.query_one("#nixos-config-input", Input).value = settings.nixos_config
        self._sync_switch_labels()

    def _sync_switch_labels(self) -> None:
        self.query_one("#reduce-motion-state", Static).update(
            "on" if self.query_one("#reduce-motion", Switch).value else "off"
        )
        self.query_one("#confirm-remove-state", Static).update(
            "on" if self.query_one("#confirm-remove", Switch).value else "off"
        )
        self.query_one("#ask-weave-state", Static).update(
            "on" if self.query_one("#ask-weave", Switch).value else "off"
        )

    def refresh_data(self) -> None:
        settings = self.loom.settings
        count, size = self.loom.cache.stats()
        paths = self.loom.paths
        text = Text()
        text.append("Metadata cache  ", style=w.FAINT)
        text.append(f"{count} entries · {human_size(size)}", style=w.MUTED)
        text.append("\n")
        text.append("Config  ", style=w.FAINT)
        text.append(str(paths.config_dir), style=w.MUTED)
        text.append("\n")
        text.append("Cache   ", style=w.FAINT)
        text.append(str(paths.cache_dir), style=w.MUTED)
        text.append("\n")
        text.append("Queue   ", style=w.FAINT)
        text.append(f"{len(self.loom.wishlist)} packages in {paths.wishlist_file.name}", style=w.MUTED)
        text.append("\n")
        text.append("NixOS config  ", style=w.FAINT)
        text.append(str(self.loom.system_service.path), style=w.MUTED)
        text.append("\n")
        text.append("Scan budget  ", style=w.FAINT)
        text.append(
            f"{settings.new_scan_budget} commit checks per refresh · {settings.new_scan_days}-day window",
            style=w.MUTED,
        )
        self.query_one("#settings-data", Static).update(text)

    # Events ------------------------------------------------------------------

    @on(Switch.Changed)
    def _switch_changed(self, event: Switch.Changed) -> None:
        event.stop()
        self._sync_switch_labels()

    @on(Button.Pressed, "#settings-save")
    def _save_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_save()

    @on(Button.Pressed, "#settings-clear")
    def _clear_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        removed = self.loom.cache.clear()
        self.refresh_data()
        self.query_one("#settings-status", Static).update(
            Text(f"Cleared {removed} cached metadata files.", style=w.MINT)
        )
        self.loom.notify(f"Cleared {removed} cached entries.", timeout=3)

    @on(Button.Pressed, "#settings-profile-download")
    def _profile_download_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.loom.open_profile("export")

    @on(Button.Pressed, "#settings-profile-build")
    def _profile_build_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.loom.open_profile("import")

    def action_save(self) -> None:
        channel = str(self.query_one("#channel-select", Select).value)
        profile = self.query_one("#profile-input", Input).value.strip()
        nixos_config = self.query_one("#nixos-config-input", Input).value.strip()
        reduce_motion = self.query_one("#reduce-motion", Switch).value
        confirm_remove = self.query_one("#confirm-remove", Switch).value
        ask_weave = self.query_one("#ask-weave", Switch).value
        if channel not in CHANNELS:
            self.loom.notify("Choose a valid channel first.", severity="error")
            return
        self.loom.apply_settings(
            channel=channel,
            profile=profile,
            nixos_config=nixos_config,
            reduce_motion=reduce_motion,
            confirm_remove=confirm_remove,
            ask_weave=ask_weave,
        )
        self.refresh_data()
        demo = self.loom.demo
        self.query_one("#settings-status", Static).update(
            Text(
                "Settings applied · demo only." if demo else "Settings saved.",
                style=w.GOLD if demo else w.MINT,
            )
        )
