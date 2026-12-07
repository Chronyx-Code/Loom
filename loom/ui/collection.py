"""Curated package collections, loaded live from the search index."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, OptionList, Static
from textual.widgets.option_list import Option

from ..models import Collection, Package
from ..services.search import SearchError
from . import widgets as w
from .help import ConfirmModal

if TYPE_CHECKING:
    from .app import LoomApp


class CollectionModal(ModalScreen[None]):
    """Browse a curated shelf and install from it."""

    BINDINGS = [
        ("escape", "close", "Close"),
        ("i", "install_selected", "Install"),
        ("w", "queue_all", "Queue all"),
        ("a", "install_all", "Install all"),
    ]

    def __init__(self, collection: Collection) -> None:
        super().__init__()
        self.collection = collection
        self._packages: list[Package] = []

    @property
    def loom(self) -> LoomApp:
        return cast("LoomApp", self.app)

    def compose(self) -> ComposeResult:
        collection = self.collection
        with Vertical(classes="modal modal-wide", id="collection-modal"):
            with Vertical(classes="modal-head"):
                yield Static("COLLECTION", classes="eyebrow")
                yield Static(
                    Text.assemble(
                        (f"{collection.icon} ", collection.accent),
                        (collection.title, f"bold {w.BRIGHT}"),
                    ),
                    classes="modal-title",
                )
                yield Static(collection.tagline, classes="modal-subtitle")
            yield Static(id="collection-status")
            yield OptionList(id="collection-list", classes="package-list")
            with Horizontal(classes="modal-actions"):
                yield Button("Install selected", id="collection-install", variant="primary")
                yield Button("Queue all", id="collection-queue")
                yield Button("Install all", id="collection-install-all")
                yield Button("Close", id="collection-close")

    def on_mount(self) -> None:
        self._apply_compact()
        self.query_one("#collection-status", Static).update(
            Text(f"Loading {self.collection.size} curated packages…", style=w.MUTED)
        )
        self.query_one("#collection-list", OptionList).focus()
        self.load()

    def on_resize(self) -> None:
        self._apply_compact()

    def _apply_compact(self) -> None:
        compact = self.app.size.height < 28 or self.app.size.width < 90
        self.query_one("#collection-modal").set_class(compact, "compact")

    @work(exclusive=True, group="collection-load")
    async def load(self) -> None:
        try:
            result = await self.loom.catalog_service.collection_packages(self.collection)
        except SearchError as error:
            self._show_error(error.friendly)
            return
        self._packages = list(result.packages)
        option_list = self.query_one("#collection-list", OptionList)
        if not self._packages:
            option_list.set_options(
                [Option(w.empty_message("This collection could not be loaded."), disabled=True)]
            )
            self._show_error(result.error or "No packages found for this collection.")
            return
        option_list.set_options(
            [
                Option(
                    w.package_row(
                        package,
                        installed=self.loom.is_installed(package),
                        note="queued" if package.attr in self.loom.wishlist else "",
                    )
                )
                for package in self._packages
            ]
        )
        option_list.highlighted = 0
        status = Text()
        status.append(f"{len(self._packages)} packages", style=f"bold {w.ICE}")
        status.append(f"  ·  {self.collection.tagline}", style=w.MUTED)
        self.query_one("#collection-status", Static).update(status)

    def refresh_data(self) -> None:
        """Re-render installed/queued markers without refetching the shelf."""

        if not self._packages:
            return
        option_list = self.query_one("#collection-list", OptionList)
        previous = option_list.highlighted
        option_list.set_options(
            [
                Option(
                    w.package_row(
                        package,
                        installed=self.loom.is_installed(package),
                        note="queued" if package.attr in self.loom.wishlist else "",
                    )
                )
                for package in self._packages
            ]
        )
        if previous is not None:
            option_list.highlighted = min(previous, len(self._packages) - 1)

    def _show_error(self, message: str) -> None:
        self.query_one("#collection-status", Static).update(Text(message, style=w.ROSE))
        self.loom.notify(message, severity="warning", timeout=6)

    def _selected(self) -> Package | None:
        index = self.query_one("#collection-list", OptionList).highlighted
        if index is not None and 0 <= index < len(self._packages):
            return self._packages[index]
        return None

    def action_close(self) -> None:
        self.dismiss(None)

    def action_install_selected(self) -> None:
        package = self._selected()
        if package is None:
            self.loom.notify("Highlight a package first.", severity="warning")
            return
        self.loom.install_packages([package])

    def action_queue_all(self) -> None:
        added = self.loom.queue_packages(self._packages)
        if added:
            self.loom.notify(f"Queued {added} packages for later.", timeout=4)
        else:
            self.loom.notify("Everything here is already queued.", timeout=3)

    def action_install_all(self) -> None:
        if not self._packages:
            self.loom.notify("This collection is still loading.", severity="warning")
            return
        count = len(self._packages)
        if count <= 5:
            self.loom.install_packages(self._packages)
            return

        def confirmed(ok: bool | None) -> None:
            if ok:
                self.loom.install_packages(self._packages)

        self.app.push_screen(
            ConfirmModal(
                f"Install {count} packages?",
                f"This runs {count} sequential installs into your user profile. "
                "You can cancel between packages, and nothing is added to the system configuration.",
                confirm_label=f"Install {count}",
            ),
            callback=confirmed,
        )

    @on(OptionList.OptionSelected, "#collection-list")
    def _selected_package(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        if 0 <= event.option_index < len(self._packages):
            self.loom.open_package(self._packages[event.option_index])

    @on(Button.Pressed, "#collection-install")
    def _install_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_install_selected()

    @on(Button.Pressed, "#collection-queue")
    def _queue_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_queue_all()

    @on(Button.Pressed, "#collection-install-all")
    def _install_all_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_install_all()

    @on(Button.Pressed, "#collection-close")
    def _close_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_close()
