"""Home: a calm overview of your package workspace."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, cast

from rich.text import Text
from textual import on, work
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, OptionList, Static
from textual.widgets.option_list import Option

from ..catalog import daily_pick
from ..models import Collection, NewPackage, Package
from ..util import shorten
from . import widgets as w

if TYPE_CHECKING:
    from .app import LoomApp

CATALOG_TTL = 15 * 60.0


class HomePage(VerticalScroll):
    """The landing page: popular packages, new arrivals, and collections."""

    BINDINGS = [
        ("i", "install_selected", "Install"),
        ("w", "queue_selected", "Queue"),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._popular: list[Package] = []
        self._new: list[NewPackage] = []
        self._collections: list[Collection] = []
        self._daily: Package | None = None
        self._popular_loaded_at = 0.0
        self._loading = False

    @property
    def loom(self) -> LoomApp:
        return cast("LoomApp", self.app)

    def compose(self):
        with Horizontal(id="hero"):
            yield Static(id="hero-wordmark")
        with Horizontal(id="home-main"):
            with Vertical(classes="panel", id="popular-panel"):
                yield Static("POPULAR PACKAGES", classes="section-label")
                yield OptionList(id="popular", classes="package-list")
            with Vertical(id="home-side"):
                with Vertical(classes="panel", id="daily-panel"):
                    yield Static("DAILY PICK", classes="eyebrow")
                    yield Static(id="daily")
                    yield Button("Open daily pick", id="daily-open")
                with Vertical(classes="panel"):
                    yield Static("NEW PACKAGES", classes="section-label")
                    yield OptionList(id="new-arrivals", classes="package-list")
                with Vertical(classes="panel"):
                    yield Static("COLLECTIONS", classes="section-label")
                    yield OptionList(id="collections", classes="collection-list")

    def on_mount(self) -> None:
        self._collections = list(self.loom.catalog_service.collections)
        self._render_collections()
        self._render_placeholder()
        self.refresh_hero()
        self._render_new()
        self._apply_layout()

    def on_resize(self) -> None:
        self._apply_layout()

    def _apply_layout(self) -> None:
        """Stack the dashboard on narrow terminals instead of clipping it."""

        self.set_class(self.app.size.width < 118, "narrow")
        self.refresh_hero()

    def activate(self) -> None:
        self._apply_layout()
        self.refresh_hero()
        self._render_new()
        self.load_catalog()
        self.focus_primary()

    def focus_primary(self) -> None:
        self.query_one("#popular", OptionList).focus()

    # Loading -----------------------------------------------------------------

    @work(exclusive=True, group="home-catalog")
    async def load_catalog(self, *, force: bool = False) -> None:
        if (
            not force
            and self._popular_loaded_at
            and time.monotonic() - self._popular_loaded_at < CATALOG_TTL
        ):
            return
        if self._loading:
            return
        self._loading = True
        try:
            result = await self.loom.catalog_service.popular(force=force)
            if result.packages:
                self._popular = result.packages
                self._popular_loaded_at = time.monotonic()
                self._render_popular()
                self._render_daily()
            elif result.error:
                self.loom.notify(result.error, severity="warning", timeout=6)
            else:
                self._render_placeholder()
        finally:
            self._loading = False

    def refresh_data(self) -> None:
        self.refresh_hero()
        self._render_new()
        self._render_popular()
        self._render_daily()

    # Rendering ---------------------------------------------------------------

    def refresh_hero(self) -> None:
        app = self.loom
        snapshot = app.installed_snapshot
        system = snapshot.system if snapshot is not None else None
        version = system.nixos_version if system is not None else ""
        self.query_one("#hero-wordmark", Static).update(
            w.hero_text(
                channel=app.settings.channel_info.label,
                nixos_version=version,
                installed=len(snapshot.packages) if snapshot is not None else 0,
                queued=len(app.wishlist),
                new_count=app.new_service.unseen_count,
                demo=app.demo,
                compact=app.size.width < 100 or app.size.height < 30,
            )
        )

    def _render_placeholder(self, message: str = "Loading the popular shelf…") -> None:
        option_list = self.query_one("#popular", OptionList)
        option_list.set_options([Option(w.empty_message(message), disabled=True)])
        self._daily = None
        self.query_one("#daily", Static).update(Text("Waiting for the catalog.", style=w.FAINT))
        self.query_one("#daily-open", Button).disabled = True

    def _render_popular(self) -> None:
        option_list = self.query_one("#popular", OptionList)
        previous = option_list.highlighted
        if not self._popular:
            option_list.set_options([Option(w.empty_message("No curated packages loaded yet."), disabled=True)])
            return
        options = [
            Option(w.package_row(pkg, installed=self.loom.is_installed(pkg), rank=index + 1))
            for index, pkg in enumerate(self._popular)
        ]
        option_list.set_options(options)
        if previous is not None and self._popular:
            option_list.highlighted = min(previous, len(self._popular) - 1)
        elif self._popular:
            option_list.highlighted = 0

    def _render_new(self) -> None:
        self._new = self.loom.new_service.packages[:3]
        option_list = self.query_one("#new-arrivals", OptionList)
        previous = option_list.highlighted
        if not self._new:
            option_list.set_options(
                [Option(w.empty_message("Nothing new yet — open New and press r."), disabled=True)]
            )
            return
        option_list.set_options(
            [
                Option(w.new_package_row(item, seen=item.seen, compact=True, description_width=34))
                for item in self._new
            ]
        )
        if previous is not None:
            option_list.highlighted = min(previous, len(self._new) - 1)
        elif self._new:
            option_list.highlighted = 0

    def _render_collections(self) -> None:
        option_list = self.query_one("#collections", OptionList)
        option_list.set_options(
            [Option(w.collection_row(collection)) for collection in self._collections]
        )
        if self._collections:
            option_list.highlighted = 0

    def _render_daily(self) -> None:
        package = daily_pick(self._popular)
        self._daily = package
        target = self.query_one("#daily", Static)
        button = self.query_one("#daily-open", Button)
        if package is None:
            target.update(Text("No daily pick available.", style=w.FAINT))
            button.disabled = True
            return
        button.disabled = False
        text = Text()
        text.append(package.display_name, style=f"bold {w.BRIGHT}")
        text.append(f" · {package.version_label}\n", style=w.MUTED)
        text.append(package.attr, style=w.ICE)
        text.append("\n\n")
        text.append(shorten(package.description or "A package worth a look today.", 92), style=w.TEXT)
        text.append("\n\n")
        text.append("★ ", style=w.GOLD)
        text.append(package.popularity_label, style=w.MUTED)
        target.update(text)

    # Events ------------------------------------------------------------------

    @on(OptionList.OptionSelected, "#popular")
    def _popular_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        index = event.option_index
        if 0 <= index < len(self._popular):
            self.loom.open_package(self._popular[index])

    @on(OptionList.OptionSelected, "#new-arrivals")
    def _new_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        index = event.option_index
        if not (0 <= index < len(self._new)):
            return
        item = self._new[index]
        if self.loom.new_service.mark_seen_one(item.attr):
            self.loom.update_new_counts()
            self._render_new()
        self.loom.open_package(
            item.to_package(),
            source="✦ newly introduced to nixpkgs",
            added=item.added_at,
            commit=item.commit,
        )

    @on(OptionList.OptionSelected, "#collections")
    def _collection_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        index = event.option_index
        if 0 <= index < len(self._collections):
            self.loom.open_collection(self._collections[index])

    @on(Button.Pressed, "#daily-open")
    def _daily_open_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if self._daily is not None:
            self.loom.open_package(self._daily, source="daily pick from the popular shelf")

    def _focused_list(self) -> str:
        focused = self.app.focused
        return focused.id if focused is not None and focused.id else ""

    def _selected_package(self) -> Package | None:
        focused = self._focused_list()
        if focused == "popular":
            index = self.query_one("#popular", OptionList).highlighted
            if index is not None and 0 <= index < len(self._popular):
                return self._popular[index]
        if focused == "new-arrivals":
            index = self.query_one("#new-arrivals", OptionList).highlighted
            if index is not None and 0 <= index < len(self._new):
                return self._new[index].to_package()
        return None

    def action_install_selected(self) -> None:
        package = self._selected_package()
        if package is None:
            self.loom.notify("Highlight a package first.", severity="warning")
            return
        self.loom.install_packages([package])

    def action_queue_selected(self) -> None:
        package = self._selected_package()
        if package is None:
            self.loom.notify("Highlight a package first.", severity="warning")
            return
        self.loom.toggle_queue(package)
        self._render_popular()
        self._render_new()
