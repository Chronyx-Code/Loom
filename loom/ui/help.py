"""Help and confirmation dialogs."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from . import widgets as w

if TYPE_CHECKING:
    from .app import LoomApp


class ConfirmModal(ModalScreen[bool]):
    """A small yes/no dialog. Destructive actions focus the safe choice."""

    BINDINGS = [
        ("escape", "cancel", "Cancel"),
        ("n", "cancel", "No"),
        ("y", "confirm", "Yes"),
    ]

    def __init__(
        self,
        title: str,
        message: str,
        *,
        confirm_label: str = "Confirm",
        destructive: bool = False,
    ) -> None:
        super().__init__()
        self.dialog_title = title
        self.message = message
        self.confirm_label = confirm_label
        self.destructive = destructive

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal", id="confirm-modal"):
            with Vertical(classes="modal-head"):
                yield Static("CONFIRM", classes="eyebrow")
                yield Static(self.dialog_title, classes="modal-title")
            with Vertical(classes="modal-body"):
                yield Static(Text(self.message, style=w.TEXT))
            with Horizontal(classes="modal-actions"):
                yield Button("No", id="confirm-no")
                yield Button(
                    self.confirm_label,
                    id="confirm-yes",
                    variant="error" if self.destructive else "primary",
                )

    def on_mount(self) -> None:
        button = "#confirm-no" if self.destructive else "#confirm-yes"
        self.query_one(button, Button).focus()

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)

    @on(Button.Pressed, "#confirm-yes")
    def _yes(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(True)

    @on(Button.Pressed, "#confirm-no")
    def _no(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(False)


class HelpModal(ModalScreen[None]):
    """A field guide for keys, data sources, and escape hatches."""

    BINDINGS = [
        ("escape", "close", "Close"),
        ("question_mark", "close", "Close"),
    ]

    @property
    def loom(self) -> LoomApp:
        return cast("LoomApp", self.app)

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal modal-wide", id="help-modal"):
            with Vertical(classes="modal-head"):
                yield Static("FIELD GUIDE", classes="eyebrow")
                yield Static("Keys, channels, and where the data comes from", classes="modal-title")
                yield Static(
                    "loom is keyboard-first; every list also responds to the mouse. "
                    "Scroll the guide with ↑ ↓, page keys, or the mouse.",
                    classes="modal-subtitle",
                )
            with VerticalScroll(classes="modal-scroll", id="help-body"):
                yield Static(self._help_text(), classes="detail-body")
            with Horizontal(classes="modal-actions"):
                yield Static("↑↓ scroll  ·  esc close", classes="modal-hint")
                yield Button("Close", id="help-close", variant="primary")

    def on_mount(self) -> None:
        self._apply_compact()
        self.query_one("#help-close", Button).focus()

    def on_resize(self) -> None:
        self._apply_compact()

    def _apply_compact(self) -> None:
        compact = self.app.size.height < 28 or self.app.size.width < 90
        self.query_one("#help-modal").set_class(compact, "compact")

    def _help_text(self) -> Text:
        text = Text()
        sections = [
            (
                "MOVE",
                [
                    ("1 – 5", "Home · Search · New · Installed · Settings"),
                    ("tab / shift+tab", "cycle focus between lists and controls"),
                    ("↑ ↓ / page keys", "move through the highlighted list"),
                    ("enter", "open the full package card"),
                    ("escape", "close a dialog or card"),
                    ("q", "quit loom"),
                ],
            ),
            (
                "PACKAGES",
                [
                    ("/", "jump to search and focus the query field"),
                    ("i", "install the highlighted package"),
                    ("w", "queue / unqueue the highlighted package"),
                    ("Q", "open the queue from anywhere"),
                    ("c", "copy an attribute path from a package card"),
                    ("?", "open this guide"),
                ],
            ),
            (
                "NEW + INSTALLED",
                [
                    ("r", "rescan new packages (New) or refresh (Installed)"),
                    ("m", "mark every new package as seen (New)"),
                    ("x", "remove the highlighted profile package"),
                    ("u", "upgrade every unlocked profile package"),
                    ("e", "export an environment.systemPackages snippet"),
                    ("p", "download or build a portable loom profile"),
                ],
            ),
            (
                "LOOM PROFILE",
                [
                    ("p", "open the loom profile archive dialog from any page"),
                    ("settings", "Download my profile · Build from profile"),
                    ("browse", "choose a folder or archive without typing a path"),
                    ("download", "write a loom-only ZIP with a README and instructions"),
                    ("build", "verify packages, install missing apps, restore settings"),
                    ("then", "offer the system weave so a new machine can be rebuilt"),
                    ("safe", "machine paths stay local; demo copies the manifest only"),
                ],
            ),
            (
                "HOW IT WORKS",
                [
                    ("search", "the public Elasticsearch index behind search.nixos.org"),
                    ("new", "“init at …” commits that add pkgs/by-name/… files"),
                    ("install", "nix profile add github:NixOS/nixpkgs/<branch>#<attr>"),
                    ("system weave", "optional: sudo edit + nixos-rebuild switch after an install"),
                    ("upgrade", "works because install refs are intentionally unlocked"),
                    ("demo", "loom --demo never invokes Nix or sudo and edits no real files"),
                ],
            ),
            (
                "DATA + OVERRIDES",
                [
                    ("config", str(self.loom.paths.config_dir)),
                    ("cache", str(self.loom.paths.cache_dir)),
                    ("state", str(self.loom.paths.state_dir)),
                    ("LOOM_CHANNEL", "override the detected channel"),
                    ("LOOM_GITHUB_TOKEN", "raise GitHub API limits for new-package scans"),
                    ("profile path", "change the user profile under Settings"),
                ],
            ),
            (
                "GOOD TO KNOW",
                [
                    ("user profile", "installs are per-user and reversible by default"),
                    ("system weave", "only edits configuration.nix after you approve and authenticate"),
                    ("search lag", "new packages may not be indexed yet; install by attribute still works"),
                    ("rate limits", "new-package scans are incremental and resume on the next refresh"),
                    ("free software", "loom is not affiliated with NixOS; data belongs to its sources"),
                ],
            ),
        ]
        for title, rows in sections:
            text.append(title, style=f"bold {w.ICE}")
            text.append("\n")
            for key, description in rows:
                text.append(f"  {key:<22}", style=f"bold {w.MUTED}")
                text.append(description, style=w.TEXT)
                text.append("\n")
            text.append("\n")
        return text

    def action_close(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#help-close")
    def _close_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_close()
