"""Installed packages and the state of the running system."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from rich.text import Text
from textual import on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, OptionList, Static
from textual.widgets.option_list import Option

from ..models import InstalledPackage, InstalledSnapshot
from ..util import human_size
from . import widgets as w

if TYPE_CHECKING:
    from .app import LoomApp


class InstalledPage(Vertical):
    """A dashboard for profile elements and system facts."""

    BINDINGS = [
        ("x", "remove_selected", "Remove"),
        ("u", "upgrade_all", "Upgrade all"),
        ("e", "export", "Export"),
        ("p", "profile", "Loom profile"),
        ("r", "refresh", "Refresh"),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._packages: list[InstalledPackage] = []

    @property
    def loom(self) -> LoomApp:
        return cast("LoomApp", self.app)

    def compose(self):
        with Horizontal(id="system-cards"):
            for index in range(4):
                yield Static("", classes="stat-card", id=f"system-card-{index}")
        with Horizontal(id="installed-toolbar"):
            yield Static(id="installed-summary")
            yield Button("Upgrade all", id="installed-upgrade", variant="primary")
            yield Button("Export", id="installed-export")
            yield Button("Loom profile", id="installed-profile")
            yield Button("Refresh", id="installed-refresh")
        with Horizontal(id="installed-body"):
            yield OptionList(id="installed-list", classes="package-list")
            with VerticalScroll(classes="panel detail-panel", id="installed-detail"):
                yield Static(id="installed-detail-content")

    def on_mount(self) -> None:
        self._show_detail(None)
        self.query_one("#installed-summary", Static).update(
            Text("Reading your Nix profile…", style=w.FAINT)
        )
        snapshot = self.loom.installed_snapshot
        if snapshot is not None:
            self.render_snapshot(snapshot)
        self._apply_responsive()

    def on_resize(self) -> None:
        self._apply_responsive()

    def _apply_responsive(self) -> None:
        narrow = self.app.size.width < 108
        self.set_class(narrow, "narrow")
        self.set_class(self.app.size.height < 26, "short")
        self.query_one("#installed-detail", VerticalScroll).display = not narrow

    def activate(self) -> None:
        self._apply_responsive()
        snapshot = self.loom.installed_snapshot
        if snapshot is not None:
            self.render_snapshot(snapshot)
        self.loom.refresh_installed(force=False)
        self.query_one("#installed-list", OptionList).focus()

    # Rendering ---------------------------------------------------------------

    def render_snapshot(self, snapshot: InstalledSnapshot) -> None:
        if not self.is_mounted:
            return
        cards = w.system_cards(snapshot)
        for index, card in enumerate(cards[:4]):
            self.query_one(f"#system-card-{index}", Static).update(card)

        previous = self.query_one("#installed-list", OptionList).highlighted
        self._packages = list(snapshot.packages)
        option_list = self.query_one("#installed-list", OptionList)
        if self._packages:
            option_list.set_options(
                [Option(w.installed_row(package)) for package in self._packages]
            )
            option_list.highlighted = (
                min(previous, len(self._packages) - 1) if previous is not None else 0
            )
            self._show_detail(self._packages[option_list.highlighted or 0])
        else:
            option_list.set_options(
                [
                    Option(
                        w.empty_message(
                            snapshot.error
                            or "Your profile is empty. Install something from Home or Search."
                        ),
                        disabled=True,
                    )
                ]
            )
            self._show_detail(None)

        summary = Text()
        summary.append(f"{len(self._packages)} packages", style=f"bold {w.VIOLET}")
        summary.append(f"  ·  {human_size(snapshot.total_size)}", style=w.MUTED)
        if self.app.size.width >= 108 and snapshot.system.profile_generation:
            summary.append(f"  ·  profile gen {snapshot.system.profile_generation}", style=w.FAINT)
        summary.append(f"  ·  {self.loom.installed_service.snapshot_age_text()}", style=w.FAINT)
        self.query_one("#installed-summary", Static).update(summary)

        error = snapshot.error
        if error:
            self.query_one("#installed-detail-content", Static).update(
                Text(error, style=w.ROSE)
            )

    def _show_detail(self, package: InstalledPackage | None) -> None:
        target = self.query_one("#installed-detail-content", Static)
        if package is None:
            text = Text()
            text.append("Your profile is quiet\n", style=f"bold {w.BRIGHT}")
            text.append(
                "Install a package from Home or Search and it will appear here "
                "with its version, size, and source.",
                style=w.FAINT,
            )
            text.append("\n\n")
            text.append("x", style=f"bold {w.ROSE}")
            text.append(" · remove a package\n", style=w.MUTED)
            text.append("u", style=f"bold {w.ICE}")
            text.append(" · upgrade everything\n", style=w.MUTED)
            text.append("e", style=f"bold {w.ICE}")
            text.append(" · export the package list\n", style=w.MUTED)
            text.append("p", style=f"bold {w.ICE}")
            text.append(" · download or build a loom profile", style=w.MUTED)
            target.update(text)
            return
        target.update(w.installed_details(package))

    # Events ------------------------------------------------------------------

    @on(Button.Pressed, "#installed-refresh")
    def _refresh_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.loom.refresh_installed(force=True)

    @on(Button.Pressed, "#installed-upgrade")
    def _upgrade_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.loom.upgrade_all()

    @on(Button.Pressed, "#installed-export")
    def _export_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.loom.open_export()

    @on(Button.Pressed, "#installed-profile")
    def _profile_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.loom.open_profile()

    @on(OptionList.OptionHighlighted, "#installed-list")
    def _highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if 0 <= event.option_index < len(self._packages):
            self._show_detail(self._packages[event.option_index])

    @on(OptionList.OptionSelected, "#installed-list")
    def _selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        if 0 <= event.option_index < len(self._packages):
            self.loom.open_installed(self._packages[event.option_index])

    def _selected_package(self) -> InstalledPackage | None:
        index = self.query_one("#installed-list", OptionList).highlighted
        if index is not None and 0 <= index < len(self._packages):
            return self._packages[index]
        return None

    def action_remove_selected(self) -> None:
        package = self._selected_package()
        if package is None:
            self.loom.notify("Highlight an installed package first.", severity="warning")
            return
        self.loom.request_remove(package)

    def action_upgrade_all(self) -> None:
        self.loom.upgrade_all()

    def action_export(self) -> None:
        self.loom.open_export()

    def action_profile(self) -> None:
        self.loom.open_profile()

    def action_refresh(self) -> None:
        self.loom.refresh_installed(force=True)

    def refresh_data(self) -> None:
        snapshot = self.loom.installed_snapshot
        if snapshot is not None:
            self.render_snapshot(snapshot)
