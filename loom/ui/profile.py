"""Download and build portable loom profiles."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Static

from . import widgets as w
from .path_picker import PathPickerModal


@dataclass(frozen=True, slots=True)
class ProfileAction:
    """What the profile dialog wants the app to do."""

    kind: str  # "export" | "import"
    path: Path


class ProfileModal(ModalScreen[ProfileAction | None]):
    """One file field shared by the download and build actions."""

    BINDINGS = [("escape", "close", "Close")]

    def __init__(
        self,
        default_path: Path,
        *,
        app_count: int = 0,
        system_count: int = 0,
        demo: bool = False,
        mode: str | None = None,
        home_dir: Path | None = None,
    ) -> None:
        super().__init__()
        if mode not in {None, "export", "import"}:
            raise ValueError(f"Unknown profile dialog mode: {mode}")
        self.default_path = default_path
        self.app_count = app_count
        self.system_count = system_count
        self.demo = demo
        self.mode = mode
        self.home_dir = (
            Path(home_dir).expanduser() if home_dir is not None else Path.home()
        )

    @property
    def shows_download(self) -> bool:
        return self.mode != "import"

    @property
    def shows_build(self) -> bool:
        return self.mode != "export"

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal", id="profile-modal"):
            with Vertical(classes="modal-head"):
                yield Static(self._eyebrow(), classes="eyebrow")
                yield Static(self._title(), classes="modal-title")
                yield Static(
                    f"{self.app_count} apps · {self.system_count} system packages · settings",
                    classes="modal-subtitle",
                )
            with VerticalScroll(classes="modal-scroll", id="profile-scroll"):
                yield Static(self._intro(), classes="detail-body")
                yield Static(self._field_label(), classes="eyebrow")
                with Horizontal(classes="profile-path-row"):
                    yield Input(
                        value=str(self.default_path),
                        placeholder=str(self.default_path),
                        id="profile-path",
                    )
                    yield Button(self._browse_label(), id="profile-browse")
                yield Static(self._help_text(), classes="setting-help")
            with Horizontal(classes="modal-actions"):
                yield Static("tab · esc", classes="modal-hint")
                if self.shows_download:
                    yield Button(
                        "Download profile",
                        id="profile-download",
                        variant="primary",
                    )
                if self.shows_build:
                    yield Button(
                        "Build profile",
                        id="profile-import",
                        variant="primary" if self.mode == "import" else "default",
                    )
                yield Button("Close", id="profile-close")

    def on_mount(self) -> None:
        self._apply_compact()
        self.call_after_refresh(self._focus_primary)

    def _focus_primary(self) -> None:
        target = "#profile-import" if self.mode == "import" else "#profile-download"
        if self.query(target):
            self.query_one(target, Button).focus()

    def _eyebrow(self) -> str:
        if self.mode == "export":
            return "LOOM PROFILE · DOWNLOAD"
        if self.mode == "import":
            return "LOOM PROFILE · BUILD"
        return "LOOM PROFILE"

    def _title(self) -> str:
        if self.mode == "export":
            return "Download my profile"
        if self.mode == "import":
            return "Build from a loom profile"
        return "Carry your workspace to another machine"

    def _field_label(self) -> str:
        return "SAVE AS" if self.mode == "export" else "PROFILE ARCHIVE"

    def _browse_label(self) -> str:
        if self.mode == "export":
            return "Choose folder…"
        if self.mode == "import":
            return "Choose archive…"
        return "Browse…"

    def on_resize(self) -> None:
        self._apply_compact()

    def _apply_compact(self) -> None:
        compact = self.app.size.height < 30 or self.app.size.width < 90
        self.query_one("#profile-modal").set_class(compact, "compact")

    def _intro(self) -> Text:
        compact = self.app.size.height < 30 or self.app.size.width < 90
        text = Text()
        if self.mode == "export":
            text.append(
                "Save this machine as a loom profile ZIP with a README and "
                "instructions."
                if compact
                else "Save this machine's apps, system packages, queue, and "
                "settings as a loom profile ZIP, with a README and instructions "
                "for the new machine.",
                style=w.TEXT,
            )
        elif self.mode == "import":
            text.append(
                "Choose a loom profile ZIP. Build verifies packages, installs "
                "what is missing, restores settings, and offers the system weave."
                if compact
                else "Choose the loom profile ZIP you downloaded on the other "
                "machine. Build verifies every package, installs what is missing, "
                "restores settings and the queue, then offers the system weave.",
                style=w.TEXT,
            )
        elif compact:
            text.append(
                "A ZIP built for loom: a private manifest, a README, and "
                "instructions. It carries apps, system packages, queue, and "
                "settings. Build verifies packages, installs what is missing, "
                "restores settings, and offers the system weave.",
                style=w.TEXT,
            )
        else:
            text.append(
                "A loom profile is a ZIP archive that only loom can rebuild: it "
                "holds a machine-readable manifest, a stylized README, and "
                "step-by-step instructions. It carries your installed apps, the "
                "packages already in your NixOS configuration, your queue, and "
                "your portable settings. Building verifies every package, installs "
                "what is missing, restores settings, and then offers the system "
                "weave.",
                style=w.TEXT,
            )
        if self.demo:
            text.append("\n\n")
            if self.mode == "export":
                demo = (
                    "Demo: Download copies the manifest to the clipboard; no file "
                    "is written."
                )
            elif self.mode == "import":
                demo = (
                    "Demo: Build simulates this machine's demo profile. No Nix, "
                    "sudo, or files are touched."
                )
            else:
                demo = (
                    "Demo: Download copies the manifest to the clipboard, and Build "
                    "simulates this machine's demo profile. No Nix, sudo, or files "
                    "are touched."
                )
            text.append(demo, style=w.GOLD)
        return text

    def _help_text(self) -> Text:
        compact = self.app.size.height < 30 or self.app.size.width < 90
        text = Text()
        if self.mode == "export":
            text.append("download", style=f"bold {w.ICE}")
            text.append(
                " writes the ZIP here.  " if compact
                else " writes the ZIP archive to this path.  ",
                style=w.MUTED,
            )
            text.append("choose folder", style=f"bold {w.ICE}")
            text.append(
                " browses for a destination." if compact
                else " opens a file browser so you can pick the destination.",
                style=w.MUTED,
            )
            return text
        if self.mode == "import":
            text.append("build", style=f"bold {w.ICE}")
            text.append(
                " reads it and asks first.  " if compact
                else " reads an archive from this path, then asks before changing "
                "anything.  ",
                style=w.MUTED,
            )
            text.append("choose archive", style=f"bold {w.ICE}")
            text.append(
                " browses for a ZIP." if compact
                else " opens a file browser.",
                style=w.MUTED,
            )
            return text
        text.append("download", style=f"bold {w.ICE}")
        text.append(
            " writes the ZIP.  " if compact else " writes the ZIP archive to this path.  ",
            style=w.MUTED,
        )
        text.append("build", style=f"bold {w.ICE}")
        text.append(
            " reads it and asks first.  " if compact
            else " reads an archive from it, then asks before changing anything.  ",
            style=w.MUTED,
        )
        text.append("browse", style=f"bold {w.ICE}")
        text.append(
            " opens a file browser." if compact
            else " opens a file browser so you can pick a folder or archive.",
            style=w.MUTED,
        )
        return text

    def _path(self) -> Path | None:
        raw = self.query_one("#profile-path", Input).value.strip()
        if not raw:
            self.notify(
                "Choose a profile archive first.",
                severity="warning",
                timeout=4,
            )
            return None
        return Path(raw).expanduser()

    def _submit(self, kind: str) -> None:
        path = self._path()
        if path is not None:
            self.dismiss(ProfileAction(kind, path))

    def _open_picker(self) -> None:
        raw = self.query_one("#profile-path", Input).value.strip()
        start = Path(raw).expanduser() if raw else self.default_path
        picker_mode = "import" if self.mode == "import" else "export"
        self.app.push_screen(
            PathPickerModal(
                start,
                mode=picker_mode,
                filename=self.default_path.name,
                combined=self.mode is None,
                home=self.home_dir,
            ),
            callback=self._picked_path,
        )

    def _picked_path(self, path: Path | None) -> None:
        if path is None:
            return
        self.query_one("#profile-path", Input).value = str(path)
        target = "#profile-import" if self.mode == "import" else "#profile-download"
        if self.query(target):
            self.query_one(target, Button).focus()

    def action_close(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#profile-browse")
    def _browse_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self._open_picker()

    @on(Button.Pressed, "#profile-download")
    def _download_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self._submit("export")

    @on(Button.Pressed, "#profile-import")
    def _import_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self._submit("import")

    @on(Button.Pressed, "#profile-close")
    def _close_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_close()


__all__ = ["ProfileAction", "ProfileModal"]
