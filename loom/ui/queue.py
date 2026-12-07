"""The queue: packages staged for a later installation."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, OptionList, Static
from textual.widgets.option_list import Option

from ..models import Package
from . import widgets as w

if TYPE_CHECKING:
    from .app import LoomApp


class QueueModal(ModalScreen[None]):
    """A staging area that survives restarts."""

    BINDINGS = [
        ("escape", "close", "Close"),
        ("i", "install_selected", "Install"),
        ("a", "install_all", "Install all"),
        ("x", "remove_selected", "Remove"),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._packages: list[Package] = []

    @property
    def loom(self) -> LoomApp:
        return cast("LoomApp", self.app)

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal", id="queue-modal"):
            with Vertical(classes="modal-head"):
                yield Static("LOOM QUEUE", classes="eyebrow")
                yield Static("Packages waiting to be installed", classes="modal-title")
                yield Static(id="queue-status", classes="modal-subtitle")
            yield OptionList(id="queue-list", classes="package-list")
            with Horizontal(classes="modal-actions"):
                yield Button("Install selected", id="queue-install", variant="primary")
                yield Button("Install all", id="queue-install-all")
                yield Button("Remove", id="queue-remove")
                yield Button("Close", id="queue-close")

    def on_mount(self) -> None:
        self._apply_compact()
        self.render_queue()
        self.query_one("#queue-list", OptionList).focus()

    def on_resize(self) -> None:
        self._apply_compact()

    def _apply_compact(self) -> None:
        compact = self.app.size.height < 28 or self.app.size.width < 90
        self.query_one("#queue-modal").set_class(compact, "compact")

    def render_queue(self) -> None:
        packages = list(self.loom.wishlist.packages)
        self._packages = packages
        option_list = self.query_one("#queue-list", OptionList)
        previous = option_list.highlighted
        if not packages:
            option_list.set_options(
                [Option(w.empty_message("The queue is empty. Press w on a package to save it here."), disabled=True)]
            )
        else:
            option_list.set_options([Option(w.queue_row(package)) for package in packages])
            if previous is not None:
                option_list.highlighted = min(previous, len(packages) - 1)
            else:
                option_list.highlighted = 0
        status = Text()
        status.append(f"{len(packages)} queued", style=f"bold {w.GOLD}")
        status.append("  ·  saved on disk, install when ready", style=w.MUTED)
        self.query_one("#queue-status", Static).update(status)

    def refresh_data(self) -> None:
        self.render_queue()

    def _selected(self) -> Package | None:
        index = self.query_one("#queue-list", OptionList).highlighted
        if index is not None and 0 <= index < len(self._packages):
            return self._packages[index]
        return None

    def action_close(self) -> None:
        self.dismiss(None)

    def action_install_selected(self) -> None:
        package = self._selected()
        if package is None:
            self.loom.notify("The queue is empty.", severity="warning")
            return
        self.loom.install_packages([package])

    def action_install_all(self) -> None:
        if not self._packages:
            self.loom.notify("The queue is empty.", severity="warning")
            return
        self.loom.install_packages(list(self._packages))

    def action_remove_selected(self) -> None:
        package = self._selected()
        if package is None:
            return
        self.loom.wishlist.remove(package.attr, save=not self.loom.demo)
        self.loom.update_queue_counts()
        self.render_queue()
        self.loom.notify(f"Removed {package.display_name} from the queue.", timeout=3)

    @on(OptionList.OptionSelected, "#queue-list")
    def _selected_event(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        if 0 <= event.option_index < len(self._packages):
            self.loom.open_package(self._packages[event.option_index])

    @on(Button.Pressed, "#queue-install")
    def _install_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_install_selected()

    @on(Button.Pressed, "#queue-install-all")
    def _install_all_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_install_all()

    @on(Button.Pressed, "#queue-remove")
    def _remove_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_remove_selected()

    @on(Button.Pressed, "#queue-close")
    def _close_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_close()
