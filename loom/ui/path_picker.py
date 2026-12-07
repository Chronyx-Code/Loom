"""A keyboard-first file browser for loom profile paths."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from pathlib import Path

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, OptionList, Static
from textual.widgets.option_list import Option

from ..util import human_size
from . import widgets as w


@dataclass(frozen=True, slots=True)
class _Entry:
    path: Path
    is_dir: bool
    parent: bool = False
    selectable: bool = True


class PathPickerModal(ModalScreen[Path | None]):
    """Pick a folder for a download or an archive to build from."""

    BINDINGS = [
        ("escape", "cancel", "Cancel"),
        ("backspace", "parent", "Up"),
    ]

    def __init__(
        self,
        start: Path,
        *,
        mode: str = "export",
        filename: str = "loom-profile.zip",
        combined: bool = False,
        home: Path | None = None,
    ) -> None:
        super().__init__()
        if mode not in {"export", "import"}:
            raise ValueError(f"Unknown path picker mode: {mode}")
        self.mode = mode
        self.filename = filename
        self.combined = combined
        self.home = Path(home).expanduser() if home is not None else Path.home()
        self._current, self._filename = self._initial_location(start)
        self._entries: list[_Entry] = []

    # Layout ------------------------------------------------------------------

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal", id="picker-modal"):
            with Vertical(classes="modal-head"):
                yield Static(self._eyebrow(), classes="eyebrow")
                yield Static(self._title(), classes="modal-title")
                yield Static(id="picker-path", classes="modal-subtitle")
            yield OptionList(id="picker-list", classes="package-list")
            yield Static(id="picker-status")
            if self.mode == "export":
                with Vertical(id="picker-save-row"):
                    yield Static("FILE NAME", classes="eyebrow")
                    yield Input(value=self._filename, id="picker-name")
            with Horizontal(classes="modal-actions"):
                yield Static("↑↓ · enter · backspace · esc", classes="modal-hint")
                yield Button(
                    self._confirm_label(),
                    id="picker-confirm",
                    variant="primary",
                )
                yield Button("Cancel", id="picker-cancel")

    def on_mount(self) -> None:
        self._apply_compact()
        self._refresh()
        self.query_one("#picker-list", OptionList).focus()

    def on_resize(self) -> None:
        self._apply_compact()

    def _apply_compact(self) -> None:
        compact = self.app.size.height < 30 or self.app.size.width < 90
        self.query_one("#picker-modal").set_class(compact, "compact")

    def _eyebrow(self) -> str:
        if self.combined:
            return "LOOM PROFILE · PATH"
        if self.mode == "export":
            return "LOOM PROFILE · SAVE"
        return "LOOM PROFILE · OPEN"

    def _title(self) -> str:
        if self.combined:
            return "Choose a folder or archive"
        if self.mode == "export":
            return "Choose where to download"
        return "Choose a loom profile"

    def _confirm_label(self) -> str:
        if self.combined:
            return "Use this path"
        return "Save here" if self.mode == "export" else "Choose archive"

    # Paths -------------------------------------------------------------------

    def _expand_user(self, value: Path | str) -> Path:
        text = str(value)
        if text == "~":
            return self.home
        if text.startswith("~/"):
            return self.home / text[2:]
        return Path(text).expanduser()

    def _initial_location(self, start: Path) -> tuple[Path, str]:
        start = self._expand_user(start)
        if not start.is_absolute():
            start = Path.cwd() / start
        if start.is_dir():
            directory = start
            name = self.filename
        else:
            directory = start.parent
            name = (
                start.name
                if self.mode == "export" and start.name
                else self.filename
            )
        while not directory.exists() and directory != directory.parent:
            directory = directory.parent
        if not directory.is_dir():
            directory = self.home
        with contextlib.suppress(OSError, RuntimeError):
            directory = directory.resolve()
        return directory, name or self.filename

    def _display_path(self, path: Path) -> str:
        try:
            relative = path.relative_to(self.home)
        except ValueError:
            return str(path)
        return "~" if str(relative) == "." else f"~/{relative}"

    # Listing -----------------------------------------------------------------

    def _scan(self, directory: Path) -> list[_Entry]:
        entries: list[_Entry] = []
        if directory.parent != directory:
            entries.append(_Entry(directory.parent, True, parent=True))
        try:
            children = list(directory.iterdir())
        except OSError as error:
            self.notify(
                f"Could not read {self._display_path(directory)}: {error}",
                severity="warning",
                timeout=5,
            )
            return entries

        allowed = (
            {".zip", ".json"}
            if self.mode == "import" or self.combined
            else {".zip"}
        )
        rows: list[tuple[bool, str, Path, bool]] = []
        for child in children:
            try:
                is_dir = child.is_dir()
            except OSError:
                continue
            selectable = is_dir or child.suffix.lower() in allowed
            rows.append((is_dir, child.name.lower(), child, selectable))
        rows.sort(key=lambda row: (not row[0], row[1]))
        entries.extend(
            _Entry(path, is_dir, selectable=selectable)
            for is_dir, _, path, selectable in rows
        )
        return entries

    def _refresh(self) -> None:
        self._entries = self._scan(self._current)
        option_list = self.query_one("#picker-list", OptionList)
        if self._entries:
            option_list.set_options(
                [
                    Option(self._entry_row(entry), disabled=not entry.selectable)
                    for entry in self._entries
                ]
            )
            option_list.highlighted = next(
                (
                    index
                    for index, entry in enumerate(self._entries)
                    if entry.selectable and not entry.parent
                ),
                next(
                    (
                        index
                        for index, entry in enumerate(self._entries)
                        if entry.selectable
                    ),
                    None,
                ),
            )
        else:
            option_list.set_options(
                [Option(w.empty_message("This folder is empty."), disabled=True)]
            )
            option_list.highlighted = None
        self._update_header()

    def _entry_row(self, entry: _Entry) -> Text:
        text = Text()
        if entry.parent:
            text.append("↰ ", style=f"bold {w.MUTED}")
            text.append("..", style=f"bold {w.TEXT}")
            text.append("   parent folder", style=w.FAINT)
            return text
        if entry.is_dir:
            text.append("▸ ", style=w.ICE)
            text.append(entry.path.name, style=f"bold {w.BRIGHT}")
            text.append("/", style=w.MUTED)
            return text
        try:
            size = entry.path.stat().st_size
        except OSError:
            size = 0
        if not entry.selectable:
            text.append("· ", style=w.GHOST)
            text.append(entry.path.name, style=f"bold {w.MUTED}")
            if size:
                text.append(f"   {human_size(size)}", style=w.FAINT)
            note = (
                "not a loom profile"
                if self.mode == "import" or self.combined
                else "not a .zip"
            )
            text.append(f"   {note}", style=w.FAINT)
            return text
        text.append("◇ ", style=w.VIOLET)
        text.append(entry.path.name, style=f"bold {w.TEXT}")
        if size:
            text.append(f"   {human_size(size)}", style=w.GOLD)
        if entry.path.suffix.lower() == ".json":
            text.append("   legacy JSON", style=w.FAINT)
        return text

    def _update_header(self) -> None:
        self.query_one("#picker-path", Static).update(
            Text(self._display_path(self._current), style=w.MUTED)
        )
        folders = sum(
            1 for entry in self._entries if entry.is_dir and not entry.parent
        )
        files = sum(1 for entry in self._entries if not entry.is_dir)
        archives = sum(
            1
            for entry in self._entries
            if not entry.is_dir and entry.selectable
        )
        status = Text()
        status.append(
            f"{folders} folder{'s' if folders != 1 else ''}",
            style=f"bold {w.ICE}",
        )
        status.append("  ·  ", style=w.FAINT)
        status.append(f"{files} file{'s' if files != 1 else ''}", style=w.MUTED)
        if self.mode == "import" or self.combined:
            status.append("  ·  ", style=w.FAINT)
            status.append(
                f"{archives} archive{'s' if archives != 1 else ''}",
                style=w.GOLD if archives else w.FAINT,
            )
        if self.mode == "export":
            name = self.query_one("#picker-name", Input).value.strip()
            if name:
                status.append("  ·  ", style=w.FAINT)
                label = "use" if self.combined else "save as"
                status.append(f"{label} {name}", style=w.GOLD)
                try:
                    exists = (self._current / name).exists()
                except OSError:
                    exists = False
                if exists:
                    status.append("  ·  replaces existing", style=w.GOLD)
        self.query_one("#picker-status", Static).update(status)

    # Actions -----------------------------------------------------------------

    def _enter(self, directory: Path) -> None:
        with contextlib.suppress(OSError, RuntimeError):
            directory = directory.resolve()
        if not directory.is_dir():
            self.notify("That folder is no longer available.", severity="warning")
            return
        self._current = directory
        self._refresh()
        self.query_one("#picker-list", OptionList).focus()

    def _highlighted(self) -> _Entry | None:
        index = self.query_one("#picker-list", OptionList).highlighted
        if index is not None and 0 <= index < len(self._entries):
            return self._entries[index]
        return None

    def _save(self) -> None:
        raw = self.query_one("#picker-name", Input).value.strip()
        if not raw:
            self.notify("Enter a file name first.", severity="warning", timeout=4)
            return
        candidate = self._expand_user(raw)
        if not candidate.is_absolute():
            candidate = self._current / candidate
        if candidate.is_dir():
            self.notify(
                "That is a folder. Enter a file name such as loom-profile.zip.",
                severity="warning",
                timeout=5,
            )
            return
        allowed_suffixes = {".zip", ".json"} if self.combined else {".zip"}
        if not self.combined and candidate.suffix.lower() == ".json":
            candidate = candidate.with_suffix(".zip")
        elif candidate.suffix.lower() not in allowed_suffixes:
            candidate = candidate.with_name(f"{candidate.name}.zip")
        if not candidate.parent.is_dir():
            self.notify(
                f"The folder {self._display_path(candidate.parent)} does not exist.",
                severity="warning",
                timeout=5,
            )
            return
        if candidate.exists():
            self.notify(
                f"{candidate.name} already exists and will be replaced.",
                severity="warning",
                timeout=5,
            )
        self.dismiss(candidate)

    def action_confirm(self) -> None:
        if self.mode == "export":
            self._save()
            return
        entry = self._highlighted()
        if entry is None:
            self.notify("Choose an archive first.", severity="warning", timeout=4)
            return
        if not entry.selectable:
            self.notify(
                self._not_selectable_message(),
                severity="warning",
                timeout=5,
            )
            return
        if entry.is_dir:
            self._enter(entry.path)
            return
        self.dismiss(entry.path)

    def _not_selectable_message(self) -> str:
        if self.mode == "import" or self.combined:
            return "That file is not a loom profile. Choose a .zip or .json archive."
        return "That file is not a ZIP. Enter a name to save a new profile."

    def action_parent(self) -> None:
        parent = self._current.parent
        if parent != self._current:
            self._enter(parent)

    def action_cancel(self) -> None:
        self.dismiss(None)

    # Events ------------------------------------------------------------------

    @on(OptionList.OptionSelected, "#picker-list")
    def _option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        if not (0 <= event.option_index < len(self._entries)):
            return
        entry = self._entries[event.option_index]
        if not entry.selectable:
            self.notify(
                self._not_selectable_message(),
                severity="warning",
                timeout=5,
            )
            return
        if entry.is_dir:
            self._enter(entry.path)
            return
        if self.mode == "import":
            self.dismiss(entry.path)
            return
        self.query_one("#picker-name", Input).value = entry.path.name
        self.query_one("#picker-name", Input).focus()
        self._update_header()

    @on(Input.Submitted, "#picker-name")
    def _name_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._save()

    @on(Input.Changed, "#picker-name")
    def _name_changed(self, event: Input.Changed) -> None:
        event.stop()
        self._update_header()

    @on(Button.Pressed, "#picker-confirm")
    def _confirm_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_confirm()

    @on(Button.Pressed, "#picker-cancel")
    def _cancel_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_cancel()


__all__ = ["PathPickerModal"]
