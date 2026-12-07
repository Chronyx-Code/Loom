"""Persistent chrome: the top bar, navigation sidebar, and footer."""

from __future__ import annotations

from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from .. import __version__
from ..models import ActivityEntry
from .widgets import (
    FAINT,
    GOLD,
    ICE,
    MUTED,
    ROSE,
    TEXT,
    VIOLET,
    hint_line,
    sidebar_activity,
)

NAV_ITEMS: tuple[tuple[str, str, str, str], ...] = (
    ("home", "◇", "Home", ICE),
    ("search", "⌕", "Search", ICE),
    ("new", "✦", "New", GOLD),
    ("installed", "▣", "Installed", VIOLET),
    ("settings", "⚙", "Settings", MUTED),
)


class TopBar(Horizontal):
    """Brand, current page, channel, and connection state."""

    def compose(self):
        yield Static("◆ loom", id="brand")
        yield Static("Overview", id="page-title")
        yield Static("", id="channel-pill", classes="pill")
        yield Static("", id="status-pill", classes="pill")

    def on_mount(self) -> None:
        self._apply_responsive()
        self.set_page("Overview")

    def on_resize(self) -> None:
        self._apply_responsive()

    def _apply_responsive(self) -> None:
        self.set_class(self.app.size.width < 100, "narrow")

    def set_page(self, title: str) -> None:
        self.query_one("#page-title", Static).update(title)

    def set_channel(self, label: str, status: str = "") -> None:
        text = label
        if status:
            text += f" · {status}"
        self.query_one("#channel-pill", Static).update(text)

    def set_status(self, label: str, mode: str = "live") -> None:
        pill = self.query_one("#status-pill", Static)
        pill.update(label)
        pill.set_classes("pill" + (f" -{mode}" if mode != "live" else ""))


class SideBar(Vertical):
    """Keyboard-first navigation with a small loom dashboard."""

    class Navigate(Message):
        def __init__(self, key: str) -> None:
            super().__init__()
            self.key = key

    def __init__(self, *, new_count: int = 0, queue_count: int = 0, installed_count: int = 0, **kwargs) -> None:
        super().__init__(**kwargs)
        self.new_count = new_count
        self.queue_count = queue_count
        self.installed_count = installed_count
        self._icon_only = False

    def on_mount(self) -> None:
        self._apply_compact()

    def on_resize(self) -> None:
        self._apply_compact()

    def _apply_compact(self) -> None:
        icon_only = self.app.size.width < 100
        changed = icon_only != self._icon_only
        self._icon_only = icon_only
        self.set_class(self.app.size.width < 118, "narrow")
        self.set_class(self.app.size.height < 28, "compact")
        self.set_class(icon_only, "rail")
        if changed and self.is_mounted:
            nav = self.query_one("#nav", OptionList)
            highlighted = nav.highlighted
            nav.set_options(self._nav_options())
            if highlighted is not None:
                nav.highlighted = min(highlighted, len(NAV_ITEMS) - 1)

    def compose(self):
        yield Static("NAVIGATE", classes="eyebrow", id="side-nav-label")
        yield OptionList(*self._nav_options(), id="nav")
        yield Static("────────────────────────", classes="side-rule")
        yield Static("AT A GLANCE", classes="eyebrow", id="side-stats-label")
        yield Static(self._stats_text(), id="side-stats")
        yield Static("RECENT ACTIVITY", classes="eyebrow", id="side-activity-label")
        yield Static(self._activity_text([]), id="side-activity")
        yield Static("", id="side-flex")
        yield Static(
            "? help  / search\n"
            "search.nixos.org",
            id="side-foot",
        )

    def _nav_options(self) -> list[Option]:
        options: list[Option] = []
        counts = {"new": self.new_count, "installed": self.installed_count}
        for key, icon, label, color in NAV_ITEMS:
            text = self._nav_text(key, icon, label, color, counts.get(key, 0))
            options.append(Option(text, id=key))
        return options

    def _nav_text(self, key: str, icon: str, label: str, color: str, count: int):  # noqa: ANN001
        from rich.text import Text

        text = Text()
        text.append(f"{icon}", style=color)
        if self._icon_only:
            return text
        text.append("  ")
        text.append(f"{label:<11}", style=TEXT)
        if key == "new" and count:
            text.append(f"{count:>2}", style=f"bold {ROSE}")
        elif key == "installed" and count:
            text.append(f"{count:>2}", style=FAINT)
        return text

    def _stats_text(self):  # noqa: ANN001
        from rich.text import Text

        text = Text()
        rows = (
            (ROSE, self.new_count, "new"),
            (GOLD, self.queue_count, "queued"),
            (VIOLET, self.installed_count, "installed"),
        )
        for index, (color, count, label) in enumerate(rows):
            text.append(f"{label:<10}", style=FAINT)
            text.append(f"{count:>2}", style=f"bold {color}")
            if index < len(rows) - 1:
                text.append("\n")
        return text

    def _activity_text(self, entries: list[ActivityEntry]):  # noqa: ANN001
        return sidebar_activity(entries)

    def set_active(self, key: str) -> None:
        nav = self.query_one("#nav", OptionList)
        for index, (item_key, _icon, _label, _color) in enumerate(NAV_ITEMS):
            if item_key == key:
                nav.highlighted = index
                return

    def update_stats(
        self,
        *,
        new_count: int,
        queue_count: int,
        installed_count: int,
    ) -> None:
        changed = (
            new_count != self.new_count
            or queue_count != self.queue_count
            or installed_count != self.installed_count
        )
        self.new_count = new_count
        self.queue_count = queue_count
        self.installed_count = installed_count
        if changed:
            nav = self.query_one("#nav", OptionList)
            current = nav.highlighted
            nav.set_options(self._nav_options())
            if current is not None:
                nav.highlighted = min(current, len(NAV_ITEMS) - 1)
        self.query_one("#side-stats", Static).update(self._stats_text())

    def set_activity(self, entries: list[ActivityEntry]) -> None:
        self.query_one("#side-activity", Static).update(self._activity_text(entries))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id == "nav" and event.option.id:
            event.stop()
            self.post_message(self.Navigate(event.option.id))


class FooterBar(Horizontal):
    """One line of key hints, one small signature."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._items: list[tuple[str, str]] = []

    def on_mount(self) -> None:
        self._apply_compact()

    def on_resize(self) -> None:
        self._apply_compact()

    def _apply_compact(self) -> None:
        narrow = self.app.size.width < 110
        self.set_class(narrow, "narrow")
        self._render_hints()

    def compose(self):
        yield Static("", id="footer-hints")
        yield Static(f"loom v{__version__}", id="footer-brand")

    def set_hints(self, items: list[tuple[str, str]]) -> None:
        self._items = list(items)
        self._render_hints()

    def _render_hints(self) -> None:
        items = self._items
        if self.app.size.width < 100:
            items = items[:3]
        elif self.app.size.width < 112:
            items = items[:4]
        if self.is_mounted:
            self.query_one("#footer-hints", Static).update(hint_line(items))

    def set_context(self, text: str, color: str = FAINT) -> None:
        brand = self.query_one("#footer-brand", Static)
        brand.update(text)
        brand.styles.color = color
