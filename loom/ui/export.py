"""Export installed packages as NixOS configuration."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from ..config import Settings
from ..services.snippets import shell_script, system_packages_snippet
from . import widgets as w

if TYPE_CHECKING:
    from .app import LoomApp


class ExportModal(ModalScreen[None]):
    """Copy-pasteable module and shell installer."""

    BINDINGS = [
        ("escape", "close", "Close"),
        ("m", "copy_module", "Copy module"),
        ("s", "copy_script", "Copy script"),
    ]

    def __init__(
        self,
        attrs: list[str],
        settings: Settings,
        *,
        source: str = "installed packages",
    ) -> None:
        super().__init__()
        self.attrs = list(dict.fromkeys(attrs))
        self.source = source
        self.module_text = system_packages_snippet(self.attrs)
        self.script_text = shell_script(settings, self.attrs)

    @property
    def loom(self) -> LoomApp:
        return cast("LoomApp", self.app)

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal modal-wide", id="export-modal"):
            with Vertical(classes="modal-head"):
                yield Static("EXPORT", classes="eyebrow")
                yield Static("Take these packages into configuration.nix", classes="modal-title")
                yield Static(
                    f"{len(self.attrs)} attributes from {self.source}",
                    classes="modal-subtitle",
                )
            with VerticalScroll(classes="modal-scroll"):
                yield Static(
                    Text(
                        "The module below can be merged into /etc/nixos/configuration.nix. "
                        "The shell script installs the same attributes into your user profile.",
                        style=w.MUTED,
                    )
                )
                yield Static(self._snippet_render("NIXOS MODULE", self.module_text))
                yield Static(self._snippet_render("USER PROFILE SCRIPT", self.script_text))
            with Horizontal(classes="modal-actions"):
                yield Static("m module  ·  s script  ·  esc close", classes="modal-hint")
                yield Button("Copy module", id="export-module", variant="primary")
                yield Button("Copy script", id="export-script")
                yield Button("Close", id="export-close")

    def on_mount(self) -> None:
        self._apply_compact()
        self.query_one("#export-module", Button).focus()

    def on_resize(self) -> None:
        self._apply_compact()

    def _apply_compact(self) -> None:
        compact = self.app.size.height < 28 or self.app.size.width < 90
        self.query_one("#export-modal").set_class(compact, "compact")

    def _snippet_render(self, title: str, content: str) -> Text:
        text = Text()
        text.append(f"\n{title}\n", style=f"bold {w.ICE}")
        for line in content.splitlines():
            text.append(f"  {line}\n", style="#b9c8e0")
        return text

    def action_close(self) -> None:
        self.dismiss(None)

    def action_copy_module(self) -> None:
        self.loom.copy_text(self.module_text, "NixOS module copied")

    def action_copy_script(self) -> None:
        self.loom.copy_text(self.script_text, "Shell installer copied")

    @on(Button.Pressed, "#export-module")
    def _module_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_copy_module()

    @on(Button.Pressed, "#export-script")
    def _script_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_copy_script()

    @on(Button.Pressed, "#export-close")
    def _close_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_close()
