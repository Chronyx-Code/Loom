"""Newly introduced nixpkgs packages, discovered from GitHub."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, cast

from rich.text import Text
from textual import on, work
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, OptionList, Static
from textual.widgets.option_list import Option

from ..models import NewPackage
from ..util import relative_time
from . import widgets as w

if TYPE_CHECKING:
    from .app import LoomApp

AUTO_REFRESH_SECONDS = 15 * 60.0


class NewPage(Vertical):
    """A fresh-arrivals feed built from ``init`` commits."""

    BINDINGS = [
        ("r", "rescan", "Rescan"),
        ("m", "mark_all_seen", "Mark seen"),
        ("i", "install_selected", "Install"),
        ("w", "queue_selected", "Queue"),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._packages: list[NewPackage] = []
        self._last_auto = 0.0
        self._busy = False

    @property
    def loom(self) -> LoomApp:
        return cast("LoomApp", self.app)

    def compose(self):
        with Horizontal(id="new-toolbar"):
            yield Static("New packages, fresh off the nixpkgs loom.", id="new-summary")
            yield Button("Rescan", id="new-refresh", variant="primary")
            yield Button("Mark all seen", id="new-mark-seen")
        yield Static(id="new-meta")
        with Horizontal(id="new-body"):
            yield OptionList(id="new-list", classes="package-list")
            with VerticalScroll(classes="panel detail-panel", id="new-detail"):
                yield Static(id="new-detail-content")

    def on_mount(self) -> None:
        self._show_detail(None)
        self._refresh_feed()
        self._apply_responsive()

    def on_resize(self) -> None:
        self._apply_responsive()

    def _apply_responsive(self) -> None:
        narrow = self.app.size.width < 108
        self.set_class(narrow, "narrow")
        self.query_one("#new-detail", VerticalScroll).display = not narrow

    def activate(self) -> None:
        self._apply_responsive()
        self._refresh_feed()
        self.query_one("#new-list", OptionList).focus()
        now = time.monotonic()
        if self._busy or now - self._last_auto < AUTO_REFRESH_SECONDS:
            return
        service = self.loom.new_service
        if not service.packages or not service.last_search_at:
            self._last_auto = now
            self.refresh_scan(force=False)

    # Rendering ---------------------------------------------------------------

    def _refresh_feed(self) -> None:
        service = self.loom.new_service
        self._packages = service.packages
        option_list = self.query_one("#new-list", OptionList)
        previous = option_list.highlighted
        if not self._packages:
            option_list.set_options(
                [Option(w.empty_message("No new packages cached yet. Press r to scan GitHub."), disabled=True)]
            )
            self._show_detail(None)
        else:
            option_list.set_options([Option(w.new_package_row(item, seen=item.seen)) for item in self._packages])
            if previous is not None:
                option_list.highlighted = min(previous, len(self._packages) - 1)
            else:
                option_list.highlighted = 0
            self._show_detail(self._packages[option_list.highlighted or 0])
        self._render_summary()
        self._render_meta()

    def _render_summary(self) -> None:
        service = self.loom.new_service
        total = len(self._packages)
        unseen = service.unseen_count
        text = Text()
        if self.app.size.width < 108:
            text.append(f"{total} new", style=f"bold {w.ICE}")
            if unseen:
                text.append(f"  ·  {unseen} unseen", style=w.GOLD)
            text.append(f"  ·  {relative_time(service.last_search_at)}", style=w.FAINT)
        else:
            text.append(f"{total} new packages", style=f"bold {w.ICE}")
            if unseen:
                text.append(f"  ·  {unseen} unseen", style=w.GOLD)
            text.append(f"  ·  last scan {relative_time(service.last_search_at)}", style=w.FAINT)
        if self._busy:
            text.append("  ·  scanning GitHub…", style=f"bold {w.VIOLET}")
        self.query_one("#new-summary", Static).update(text)

    def _render_meta(self) -> None:
        service = self.loom.new_service
        text = Text()
        pending = service.pending_count
        if pending:
            text.append(f"{pending} commit checks pending", style=w.FAINT)
        search_remaining = service.search_remaining
        core_remaining = service.core_remaining
        if search_remaining is not None or core_remaining is not None:
            if text:
                text.append("  ·  ", style=w.FAINT)
            text.append(
                f"GitHub budget: {search_remaining if search_remaining is not None else '—'} search"
                f" · {core_remaining if core_remaining is not None else '—'} core",
                style=w.FAINT,
            )
        error = getattr(service, "last_error", "")
        if error:
            if text:
                text.append("\n")
            text.append(error, style=w.ROSE)
        if not text:
            text.append(
                "New packages are found by scanning “init at” commits in NixOS/nixpkgs.",
                style=w.FAINT,
            )
        self.query_one("#new-meta", Static).update(text)

    def _show_detail(self, package: NewPackage | None) -> None:
        target = self.query_one("#new-detail-content", Static)
        if package is None:
            target.update(
                Text.from_markup(
                    "[dim]◇[/] New packages appear here as they land in nixpkgs.\n\n"
                    "The scanner looks at commits adding a package under "
                    "[dim]pkgs/by-name/…[/] and reads the package metadata from the patch.\n\n"
                    "[dim]r[/] rescans · [dim]m[/] marks everything seen"
                )
            )
            return
        target.update(
            w.new_package_details(
                package,
                installed=self.loom.is_installed(package.attr),
            )
        )

    # Scanning ----------------------------------------------------------------

    @work(exclusive=True, group="new-scan")
    async def refresh_scan(self, *, force: bool = False) -> None:
        if self._busy:
            return
        self._busy = True
        self._render_summary()
        self.query_one("#new-refresh", Button).disabled = True
        try:
            report = await self.loom.new_service.refresh(
                force=force,
                inspect_limit=self.loom.settings.new_scan_budget,
            )
        finally:
            self._busy = False
            self.query_one("#new-refresh", Button).disabled = False
        self.loom.update_new_counts()
        self._refresh_feed()
        if report.error:
            self.loom.notify(report.error, severity="warning", timeout=7)
        elif report.added:
            noun = "package" if report.added == 1 else "packages"
            self.loom.notify(f"Found {report.added} new {noun}.", title="fresh off the loom")
        if report.rate_reset:
            self._render_meta()

    # Events ------------------------------------------------------------------

    @on(Button.Pressed, "#new-refresh")
    def _refresh_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.refresh_scan(force=True)

    @on(Button.Pressed, "#new-mark-seen")
    def _mark_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_mark_all_seen()

    @on(OptionList.OptionHighlighted, "#new-list")
    def _highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if 0 <= event.option_index < len(self._packages):
            self._show_detail(self._packages[event.option_index])

    @on(OptionList.OptionSelected, "#new-list")
    def _selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        if not (0 <= event.option_index < len(self._packages)):
            return
        item = self._packages[event.option_index]
        if self.loom.new_service.mark_seen_one(item.attr):
            self.loom.update_new_counts()
            self._refresh_feed()
        self.loom.open_package(
            item.to_package(),
            source="✦ newly introduced to nixpkgs",
            added=item.added_at,
            commit=item.commit,
        )

    def _selected_item(self) -> NewPackage | None:
        index = self.query_one("#new-list", OptionList).highlighted
        if index is not None and 0 <= index < len(self._packages):
            return self._packages[index]
        return None

    def action_rescan(self) -> None:
        self.refresh_scan(force=True)

    def action_mark_all_seen(self) -> None:
        changed = self.loom.new_service.mark_all_seen()
        if changed:
            self.loom.update_new_counts()
            self._refresh_feed()
            self.loom.notify(f"Marked {changed} packages as seen.", timeout=3)
        else:
            self.loom.notify("Everything is already seen.", timeout=3)

    def action_install_selected(self) -> None:
        item = self._selected_item()
        if item is None:
            self.loom.notify("Highlight a new package first.", severity="warning")
            return
        self.loom.install_packages([item.to_package()])

    def action_queue_selected(self) -> None:
        item = self._selected_item()
        if item is None:
            self.loom.notify("Highlight a new package first.", severity="warning")
            return
        self.loom.toggle_queue(item.to_package())
        self._refresh_feed()

    def refresh_data(self) -> None:
        self._refresh_feed()
