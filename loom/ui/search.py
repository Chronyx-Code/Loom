"""Package search against the public nixpkgs index."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from rich.text import Text
from textual import on, work
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, OptionList, Select, Static
from textual.widgets.option_list import Option

from ..models import Package, SearchResult
from ..services.search import SearchError
from . import widgets as w

if TYPE_CHECKING:
    from .app import LoomApp


class SearchPage(Vertical):
    """Search with a live detail panel and apps-only filtering."""

    BINDINGS = [
        ("i", "install_selected", "Install"),
        ("w", "queue_selected", "Queue"),
        ("escape", "leave_input", "Results"),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._result: SearchResult | None = None
        self._packages: list[Package] = []
        self._apps_only = False
        self._active_query = ""
        self._timer = None
        self._sort = "relevance"
        self._searching = False

    @property
    def loom(self) -> LoomApp:
        return cast("LoomApp", self.app)

    def compose(self):
        with Horizontal(id="search-controls"):
            yield Input(
                placeholder="Search nixpkgs…",
                id="search-input",
            )
            yield Button("Search", id="search-go", variant="primary")
            yield Button("Apps only: off", id="apps-toggle")
            yield Select(
                [("Relevance", "relevance"), ("Name A→Z", "name")],
                value="relevance",
                allow_blank=False,
                id="sort-select",
                compact=True,
            )
        yield Static(id="search-meta")
        with Horizontal(id="search-body"):
            yield OptionList(id="search-results", classes="package-list")
            with VerticalScroll(classes="panel detail-panel", id="search-detail"):
                yield Static(id="search-detail-content")

    def on_mount(self) -> None:
        self._show_detail(None)
        meta = Text("Type to search nixpkgs. Try ", style=w.FAINT)
        meta.append("firefox", style=f"bold {w.ICE}")
        meta.append(", ", style=w.FAINT)
        meta.append("neovim", style=f"bold {w.ICE}")
        meta.append(", or ", style=w.FAINT)
        meta.append("ripgrep", style=f"bold {w.ICE}")
        meta.append(".", style=w.FAINT)
        self.query_one("#search-meta", Static).update(meta)
        self._apply_responsive()

    def on_resize(self) -> None:
        self._apply_responsive()

    def _apply_responsive(self) -> None:
        narrow = self.app.size.width < 108
        self.set_class(narrow, "narrow")
        self.query_one("#search-detail", VerticalScroll).display = not narrow

    def activate(self) -> None:
        self._apply_responsive()
        self.query_one("#search-input", Input).focus()

    def focus_primary(self) -> None:
        self.activate()

    def focus_input(self) -> None:
        self.query_one("#search-input", Input).focus()

    # Searching ---------------------------------------------------------------

    def _schedule(self) -> None:
        query = self.query_one("#search-input", Input).value.strip()
        self._active_query = query
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        if not query:
            self._result = None
            self._packages = []
            self._render_results()
            meta = Text("Type to search nixpkgs. Try ", style=w.FAINT)
            meta.append("firefox", style=f"bold {w.ICE}")
            meta.append(", ", style=w.FAINT)
            meta.append("neovim", style=f"bold {w.ICE}")
            meta.append(", or ", style=w.FAINT)
            meta.append("ripgrep", style=f"bold {w.ICE}")
            meta.append(".", style=w.FAINT)
            self.query_one("#search-meta", Static).update(meta)
            return
        self.query_one("#search-meta", Static).update(
            Text(f"Searching for “{query}”…", style=w.MUTED)
        )
        self._timer = self.set_timer(0.35, lambda: self.perform_search(query))

    @work(exclusive=True, group="search")
    async def perform_search(self, query: str) -> None:
        if query != self._active_query:
            return
        self._searching = True
        try:
            result = await self.loom.search_client.search(
                query,
                limit=self.loom.settings.max_search_results,
                sort=self._sort,
            )
        except SearchError as error:
            if query != self._active_query:
                return
            self.query_one("#search-meta", Static).update(Text(error.friendly, style=w.ROSE))
            self.loom.notify(error.friendly, severity="error", timeout=6)
            return
        finally:
            self._searching = False
        if query != self._active_query:
            return
        self._result = result
        self._render_results()
        self._render_meta()

    def search_now(self) -> None:
        query = self.query_one("#search-input", Input).value.strip()
        if not query:
            return
        self._active_query = query
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        self.perform_search(query)

    def on_channel_changed(self) -> None:
        if self._result is not None:
            self.search_now()

    # Rendering ---------------------------------------------------------------

    def _filtered(self) -> list[Package]:
        packages = list(self._result.packages) if self._result else []
        if self._apps_only:
            packages = [pkg for pkg in packages if not pkg.is_library_like]
        return packages

    def _render_results(self) -> None:
        option_list = self.query_one("#search-results", OptionList)
        previous = option_list.highlighted
        self._packages = self._filtered()
        if not self._packages:
            if self._result is not None and self._result.packages:
                message = "No application-like packages in these results. Turn off Apps only."
            elif self._result is not None:
                message = "No matches. Try a shorter term, a different spelling, or another channel."
            else:
                message = "Search results will appear here."
            option_list.set_options([Option(w.empty_message(message), disabled=True)])
            self._show_detail(None)
            return
        options: list[Option] = []
        for index, package in enumerate(self._packages):
            note = "queued" if package.attr in self.loom.wishlist else ""
            options.append(
                Option(
                    w.package_row(
                        package,
                        installed=self.loom.is_installed(package),
                        rank=index + 1,
                        note=note,
                    )
                )
            )
        option_list.set_options(options)
        option_list.highlighted = min(previous, len(self._packages) - 1) if previous is not None else 0
        self._show_detail(self._packages[option_list.highlighted or 0])

    def _render_meta(self) -> None:
        meta = self.query_one("#search-meta", Static)
        if self._result is None:
            return
        text = Text()
        result = self._result
        text.append(f"“{result.query}”", style=f"bold {w.ICE}")
        text.append(f"  ·  {result.total:,} matches", style=w.MUTED)
        if self._apps_only:
            text.append("  ·  apps only", style=w.VIOLET)
        text.append(f"  ·  {result.took_ms} ms", style=w.FAINT)
        text.append(f"  ·  {self.loom.settings.channel_info.label}", style=w.FAINT)
        if self._packages and len(self._packages) != len(result.packages):
            text.append(f"  ·  showing {len(self._packages)}", style=w.FAINT)
        meta.update(text)

    def _show_detail(self, package: Package | None) -> None:
        target = self.query_one("#search-detail-content", Static)
        if package is None:
            text = Text()
            text.append("Nothing selected yet\n", style=f"bold {w.BRIGHT}")
            text.append(
                "Highlight a result to read its description, license, and maintainers.",
                style=w.FAINT,
            )
            text.append("\n\n")
            text.append("enter", style=f"bold {w.ICE}")
            text.append(" · open the full package card\n", style=w.MUTED)
            text.append("i", style=f"bold {w.ICE}")
            text.append(" · install into your profile\n", style=w.MUTED)
            text.append("w", style=f"bold {w.ICE}")
            text.append(" · add to the queue\n\n", style=w.MUTED)
            text.append(
                "Results come from the public nixpkgs index at search.nixos.org.",
                style=w.FAINT,
            )
            target.update(text)
            return
        source = ""
        if package.attr in self.loom.wishlist:
            source = "◇ waiting in your queue"
        target.update(
            w.package_details(
                package,
                installed=self.loom.is_installed(package),
                source=source,
            )
        )

    # Events ------------------------------------------------------------------

    @on(Input.Changed, "#search-input")
    def _input_changed(self, event: Input.Changed) -> None:
        self._schedule()

    @on(Input.Submitted, "#search-input")
    def _input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.search_now()
        self.query_one("#search-results", OptionList).focus()

    @on(Button.Pressed, "#search-go")
    def _search_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.search_now()

    @on(Button.Pressed, "#apps-toggle")
    def _apps_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self._apps_only = not self._apps_only
        button = self.query_one("#apps-toggle", Button)
        button.label = f"Apps only: {'on' if self._apps_only else 'off'}"
        self._render_results()
        self._render_meta()

    @on(Select.Changed, "#sort-select")
    def _sort_changed(self, event: Select.Changed) -> None:
        event.stop()
        self._sort = str(event.value)
        if self._active_query:
            self.search_now()

    @on(OptionList.OptionHighlighted, "#search-results")
    def _highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_index < len(self._packages):
            self._show_detail(self._packages[event.option_index])

    @on(OptionList.OptionSelected, "#search-results")
    def _selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        if event.option_index < len(self._packages):
            self.loom.open_package(self._packages[event.option_index])

    def _selected_package(self) -> Package | None:
        index = self.query_one("#search-results", OptionList).highlighted
        if index is not None and 0 <= index < len(self._packages):
            return self._packages[index]
        return None

    def action_leave_input(self) -> None:
        if self.app.focused is self.query_one("#search-input", Input):
            self.query_one("#search-results", OptionList).focus()

    def action_install_selected(self) -> None:
        package = self._selected_package()
        if package is None:
            self.loom.notify("Search for and highlight a package first.", severity="warning")
            return
        self.loom.install_packages([package])

    def action_queue_selected(self) -> None:
        package = self._selected_package()
        if package is None:
            self.loom.notify("Search for and highlight a package first.", severity="warning")
            return
        self.loom.toggle_queue(package)
        self._render_results()
        self._show_detail(package)

    def refresh_data(self) -> None:
        self._render_results()
