"""Full package cards for nixpkgs and installed profile elements."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from ..models import InstalledPackage, Package
from . import widgets as w

if TYPE_CHECKING:
    from .app import LoomApp


class PackageDetail(ModalScreen[None]):
    """A full package card with the three useful verbs."""

    BINDINGS = [
        ("escape", "close", "Close"),
        ("i", "install", "Install"),
        ("w", "queue", "Queue"),
        ("c", "copy", "Copy attr"),
    ]

    def __init__(
        self,
        package: Package,
        *,
        installed: bool = False,
        source: str = "",
        added: str = "",
        commit: str = "",
    ) -> None:
        super().__init__()
        self.package = package
        self.installed = installed
        self.source = source
        self.added = added
        self.commit = commit
        self.queued = False

    @property
    def loom(self) -> LoomApp:
        return cast("LoomApp", self.app)

    def compose(self) -> ComposeResult:
        package = self.package
        self.queued = package.attr in self.loom.wishlist
        with Vertical(classes="modal", id="detail-modal"):
            with Vertical(classes="modal-head"):
                yield Static("PACKAGE CARD", classes="eyebrow")
                yield Static(package.display_name, classes="modal-title")
                yield Static(f"{package.attr}  ·  {package.version_label}", classes="modal-subtitle")
            with VerticalScroll(classes="modal-scroll"):
                yield Static(
                    w.package_details(
                        package,
                        installed=self.loom.is_installed(package),
                        source=self.source,
                        added=self.added,
                        commit=self.commit,
                    ),
                    classes="detail-body",
                )
            with Horizontal(classes="modal-actions"):
                install = Button(
                    "Installed" if self.loom.is_installed(package) else "Install",
                    id="card-install",
                    variant="primary",
                    disabled=self.loom.is_installed(package),
                )
                yield install
                yield Button("Queued ✓" if self.queued else "Queue", id="card-queue")
                yield Button("Copy attr", id="card-copy")
                yield Button("Close", id="card-close")

    def on_mount(self) -> None:
        self._apply_compact()
        install = self.query_one("#card-install", Button)
        if install.disabled:
            self.query_one("#card-close", Button).focus()
        else:
            install.focus()

    def on_resize(self) -> None:
        self._apply_compact()

    def _apply_compact(self) -> None:
        compact = self.app.size.height < 28 or self.app.size.width < 90
        self.query_one("#detail-modal").set_class(compact, "compact")

    def _sync_queue_button(self) -> None:
        self.query_one("#card-queue", Button).label = "Queued ✓" if self.queued else "Queue"

    def action_close(self) -> None:
        self.dismiss(None)

    def action_install(self) -> None:
        if self.loom.is_installed(self.package):
            self.loom.notify("That package is already in your profile.", timeout=3)
            return
        package = self.package
        self.dismiss(None)
        self.loom.call_later(lambda: self.loom.install_packages([package]))

    def action_queue(self) -> None:
        self.queued = self.loom.toggle_queue(self.package)
        self._sync_queue_button()

    def action_copy(self) -> None:
        self.loom.copy_text(self.package.attr, "Attribute copied")

    @on(Button.Pressed, "#card-install")
    def _install_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_install()

    @on(Button.Pressed, "#card-queue")
    def _queue_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_queue()

    @on(Button.Pressed, "#card-copy")
    def _copy_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_copy()

    @on(Button.Pressed, "#card-close")
    def _close_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_close()


class InstalledDetail(ModalScreen[None]):
    """Details for an element already in the user's Nix profile."""

    BINDINGS = [
        ("escape", "close", "Close"),
        ("x", "remove", "Remove"),
        ("c", "copy", "Copy attr"),
    ]

    def __init__(self, package: InstalledPackage) -> None:
        super().__init__()
        self.package = package

    @property
    def loom(self) -> LoomApp:
        return cast("LoomApp", self.app)

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal", id="installed-card"):
            with Vertical(classes="modal-head"):
                yield Static("INSTALLED PACKAGE", classes="eyebrow")
                yield Static(self.package.name, classes="modal-title")
                yield Static(
                    f"{self.package.attr}  ·  {self.package.display_version}",
                    classes="modal-subtitle",
                )
            with VerticalScroll(classes="modal-scroll"):
                yield Static(w.installed_details(self.package), classes="detail-body")
            with Horizontal(classes="modal-actions"):
                yield Button("Remove from profile", id="card-remove", variant="error")
                yield Button("Copy attr", id="card-copy-installed")
                yield Button("Close", id="card-close-installed")

    def on_mount(self) -> None:
        self._apply_compact()
        self.query_one("#card-close-installed", Button).focus()

    def on_resize(self) -> None:
        self._apply_compact()

    def _apply_compact(self) -> None:
        compact = self.app.size.height < 28 or self.app.size.width < 90
        self.query_one("#installed-card").set_class(compact, "compact")

    def action_close(self) -> None:
        self.dismiss(None)

    def action_remove(self) -> None:
        self.dismiss(None)
        self.loom.request_remove(self.package)

    def action_copy(self) -> None:
        self.loom.copy_text(self.package.attr, "Attribute copied")

    @on(Button.Pressed, "#card-remove")
    def _remove_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_remove()

    @on(Button.Pressed, "#card-copy-installed")
    def _copy_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_copy()

    @on(Button.Pressed, "#card-close-installed")
    def _close_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_close()
