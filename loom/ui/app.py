"""The loom application shell: services, pages, navigation, operations."""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from textual import work
from textual.app import App, ComposeResult
from textual.containers import Horizontal
from textual.screen import ModalScreen
from textual.widgets import ContentSwitcher

from ..cache import JsonCache
from ..config import CHANNELS, AppPaths, Settings
from ..demo import DemoCatalog, DemoNewPackages, DemoSearch, demo_installed
from ..models import (
    Collection,
    InstalledPackage,
    InstalledSnapshot,
    OperationResult,
    Package,
    WeaveResult,
)
from ..services.catalog import CatalogService
from ..services.history import ActivityLog
from ..services.installed import InstalledService
from ..services.loom_profile import LoomProfile, ProfileError
from ..services.new_packages import NewPackagesService
from ..services.runner import (
    OperationRunner,
    install_job,
    operation_summary,
    remove_job,
    upgrade_job,
)
from ..services.search import SearchClient
from ..services.system_config import SystemConfigService, WeavePlan
from ..services.verify import verify_packages
from ..services.wishlist import Wishlist
from .chrome import FooterBar, SideBar, TopBar
from .collection import CollectionModal
from .detail import InstalledDetail, PackageDetail
from .export import ExportModal
from .help import ConfirmModal, HelpModal
from .home import HomePage
from .install import OperationModal
from .installed import InstalledPage
from .new import NewPage
from .palette import PALETTE, THEME_NAME
from .profile import ProfileAction, ProfileModal
from .queue import QueueModal
from .search import SearchPage
from .settings import SettingsPage
from .weave import SudoPasswordModal, WeaveModal, WeavePrompt

if TYPE_CHECKING:
    pass

PAGE_ORDER: tuple[str, ...] = ("home", "search", "new", "installed", "settings")
PAGE_TITLES = {
    "home": "Overview",
    "search": "Search nixpkgs",
    "new": "New packages",
    "installed": "Installed packages",
    "settings": "Settings",
}
PAGE_IDS = {
    "home": "home-page",
    "search": "search-page",
    "new": "new-page",
    "installed": "installed-page",
    "settings": "settings-page",
}
PAGE_HINTS: dict[str, list[tuple[str, str]]] = {
    "home": [
        ("1–5", "pages"),
        ("/", "search"),
        ("i", "install"),
        ("w", "queue"),
        ("Q", "the queue"),
        ("p", "profile"),
        ("?", "help"),
    ],
    "search": [
        ("↑↓", "choose"),
        ("esc", "leave query"),
        ("enter", "package card"),
        ("i", "install"),
        ("w", "queue"),
        ("p", "profile"),
    ],
    "new": [
        ("r", "rescan"),
        ("m", "mark seen"),
        ("i", "install"),
        ("w", "queue"),
        ("enter", "package card"),
        ("p", "profile"),
    ],
    "installed": [
        ("x", "remove"),
        ("u", "upgrade all"),
        ("e", "export"),
        ("p", "profile"),
        ("r", "refresh"),
        ("enter", "package card"),
    ],
    "settings": [
        ("ctrl+s", "save"),
        ("tab", "next control"),
        ("1–5", "leave"),
        ("p", "profile"),
        ("?", "help"),
    ],
}


class LoomApp(App[None]):
    """A quiet workbench for nixpkgs."""

    TITLE = "loom"
    SUB_TITLE = "weave packages into your NixOS system"
    CSS_PATH = "theme.tcss"
    BINDINGS = [
        ("1", "show_home", "Home"),
        ("2", "show_search", "Search"),
        ("3", "show_new", "New"),
        ("4", "show_installed", "Installed"),
        ("5", "show_settings", "Settings"),
        ("slash", "search", "Search"),
        ("question_mark", "help", "Help"),
        ("p", "profile", "Profile"),
        ("shift+q", "queue", "Queue"),
        ("q", "quit", "Quit"),
    ]

    def __init__(
        self,
        *,
        demo: bool = False,
        settings: Settings | None = None,
        paths: AppPaths | None = None,
        channel_override: str | None = None,
        demo_delay: float = 0.14,
    ) -> None:
        super().__init__()
        self.register_theme(PALETTE.theme())
        self.theme = THEME_NAME
        self.demo = demo
        self.paths = paths or AppPaths.discover()
        if not demo:
            self.paths.ensure()
        self.settings = settings or Settings.load(self.paths.settings_file, channel_override)
        if channel_override in CHANNELS:
            self.settings.channel = channel_override
        self.cache = JsonCache(self.paths.cache_dir / "metadata")

        self.search_client: SearchClient | DemoSearch
        if demo:
            self.search_client = DemoSearch()
            self.catalog_service: CatalogService | DemoCatalog = DemoCatalog(
                CatalogService(self.search_client, self.cache)  # type: ignore[arg-type]
            )
            self.new_service: NewPackagesService | DemoNewPackages = DemoNewPackages()
        else:
            self.search_client = SearchClient(
                channel=self.settings.channel,
                cache=self.cache,
            )
            self.catalog_service = CatalogService(self.search_client, self.cache)
            self.new_service = NewPackagesService(
                self.paths.new_packages_file,
                settings=self.settings,
                search=self.search_client,
            )

        self.installed_service = InstalledService(
            self.settings,
            search=self.search_client,  # type: ignore[arg-type]
            profile=self.settings.profile or None,
            demo=demo,
            demo_packages=demo_installed() if demo else None,
        )
        self.runner = OperationRunner(demo=demo, demo_delay=demo_delay)
        self.system_service = SystemConfigService(
            self.settings,
            demo=demo,
            demo_delay=demo_delay,
        )
        self.wishlist = Wishlist.load(self.paths.wishlist_file)
        self.activity = ActivityLog(self.paths.activity_file, demo=demo)

        self.installed_snapshot: InstalledSnapshot | None = None
        self._current_page = "home"
        self._services_closed = False

    # Layout ------------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield TopBar(id="topbar")
        with Horizontal(id="body"):
            yield SideBar(id="sidebar")
            with ContentSwitcher(id="pages", initial=PAGE_IDS["home"]):
                yield HomePage(id="home-page", classes="page")
                yield SearchPage(id="search-page", classes="page")
                yield NewPage(id="new-page", classes="page")
                yield InstalledPage(id="installed-page", classes="page")
                yield SettingsPage(id="settings-page", classes="page")
        yield FooterBar(id="footer")

    def on_mount(self) -> None:
        topbar = self.topbar
        channel = self.settings.channel_info
        topbar.set_channel(channel.label, channel.status)
        topbar.set_status("● demo" if self.demo else "● live", "demo" if self.demo else "live")
        self.footer.set_context("demo data · safe to explore" if self.demo else "search.nixos.org")
        self.update_counts()
        self.update_activity()
        self.show_page("home")
        self.refresh_installed(force=True)

    def on_unmount(self) -> None:
        if self._services_closed:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(self._close_services())

    async def _close_services(self) -> None:
        if self._services_closed:
            return
        self._services_closed = True
        with contextlib.suppress(Exception):
            await self.search_client.close()
        with contextlib.suppress(Exception):
            await self.new_service.close()

    # Chrome helpers ----------------------------------------------------------

    @property
    def topbar(self) -> TopBar:
        return self.query_one(TopBar)

    @property
    def sidebar(self) -> SideBar:
        return self.query_one(SideBar)

    @property
    def footer(self) -> FooterBar:
        return self.query_one(FooterBar)

    @property
    def current_page(self) -> str:
        return self._current_page

    def _page_widgets(self) -> dict[str, object]:
        return {
            "home": self.query_one(HomePage),
            "search": self.query_one(SearchPage),
            "new": self.query_one(NewPage),
            "installed": self.query_one(InstalledPage),
            "settings": self.query_one(SettingsPage),
        }

    def _modal_open(self) -> bool:
        return isinstance(self.screen, ModalScreen)

    def show_page(self, key: str) -> None:
        if key not in PAGE_ORDER:
            return
        self._current_page = key
        self.query_one("#pages", ContentSwitcher).current = PAGE_IDS[key]
        self.topbar.set_page(PAGE_TITLES[key])
        self.sidebar.set_active(key)
        self.footer.set_hints(PAGE_HINTS[key])
        page = self._page_widgets()[key]
        activate = getattr(page, "activate", None)
        if callable(activate):
            activate()

    def _navigate(self, key: str) -> None:
        if self._modal_open():
            return
        self.show_page(key)

    # Counts and activity -----------------------------------------------------

    def update_counts(self) -> None:
        if not self.is_mounted:
            return
        installed = len(self.installed_snapshot.packages) if self.installed_snapshot else 0
        try:
            self.sidebar.update_stats(
                new_count=self.new_service.unseen_count,
                queue_count=len(self.wishlist),
                installed_count=installed,
            )
        except Exception:
            return

    def update_new_counts(self) -> None:
        self.update_counts()

    def update_queue_counts(self) -> None:
        self.update_counts()

    def update_installed_counts(self) -> None:
        self.update_counts()

    def update_activity(self) -> None:
        if not self.is_mounted:
            return
        self.sidebar.set_activity(self.activity.recent(4))

    def refresh_views(self) -> None:
        """Re-render every page in place; preserve each page's selection."""

        if not self.is_mounted:
            return
        for page in self._page_widgets().values():
            refresh = getattr(page, "refresh_data", None)
            if callable(refresh):
                try:
                    refresh()
                except Exception:
                    continue
        self.update_activity()

    # Installation state ------------------------------------------------------

    def is_installed(self, package: Package | str) -> bool:
        snapshot = self.installed_snapshot
        if snapshot is None:
            return False
        attr = package if isinstance(package, str) else package.attr
        return attr in snapshot.names

    @work(exclusive=True, group="installed-refresh")
    async def refresh_installed(self, *, force: bool = False) -> None:
        try:
            snapshot = await self.installed_service.snapshot(force=force)
        except Exception as error:
            self.notify(f"Could not read the Nix profile: {error}", severity="error", timeout=7)
            return
        self.installed_snapshot = snapshot
        if not self.is_mounted:
            return
        self.update_counts()
        home = self.query_one(HomePage)
        if home.is_mounted:
            home.refresh_hero()
        installed = self.query_one(InstalledPage)
        if installed.is_mounted:
            installed.render_snapshot(snapshot)
        search = self.query_one(SearchPage)
        if search.is_mounted:
            search.refresh_data()
        new = self.query_one(NewPage)
        if new.is_mounted:
            new.refresh_data()
        if snapshot.error:
            self.notify(snapshot.error, severity="warning", timeout=6)

    # Package cards and modals ------------------------------------------------

    def open_package(
        self,
        package: Package,
        *,
        source: str = "",
        added: str = "",
        commit: str = "",
    ) -> None:
        self.push_screen(
            PackageDetail(
                package,
                installed=self.is_installed(package),
                source=source,
                added=added,
                commit=commit,
            ),
            callback=lambda _result: self.refresh_views(),
        )

    def open_installed(self, package: InstalledPackage) -> None:
        self.push_screen(InstalledDetail(package))

    def open_collection(self, collection: Collection) -> None:
        self.push_screen(CollectionModal(collection))

    def open_queue(self) -> None:
        if self._modal_open():
            return
        self.push_screen(QueueModal())

    def open_export(self) -> None:
        snapshot = self.installed_snapshot
        attrs = [package.attr for package in snapshot.packages] if snapshot else []
        if not attrs:
            self.notify("There are no profile packages to export yet.", severity="warning")
            return
        self.push_screen(
            ExportModal(
                attrs,
                self.settings,
                source=f"{len(attrs)} installed packages",
            )
        )

    # Loom profile ------------------------------------------------------------

    def current_loom_profile(self) -> LoomProfile:
        """Capture live state as a portable archive without writing anything."""

        snapshot = self.installed_snapshot
        return LoomProfile.capture(
            self.settings,
            snapshot.packages if snapshot else [],
            wishlist=[package.attr for package in self.wishlist.packages],
            system_packages=self.system_service.current_attrs(),
            source=snapshot.system if snapshot else None,
        )

    def open_profile(self, mode: str | None = None) -> None:
        if self._modal_open():
            return
        if self.installed_snapshot is None:
            self.notify("The profile is still loading; try again in a moment.", timeout=4)
            return
        profile = self.current_loom_profile()
        self.push_screen(
            ProfileModal(
                self.paths.profile_file,
                app_count=len(profile.packages),
                system_count=len(profile.system_packages),
                demo=self.demo,
                mode=mode,
                home_dir=self.paths.home_dir,
            ),
            callback=self._after_profile,
        )

    def _after_profile(self, action: ProfileAction | None) -> None:
        if action is None:
            return
        if action.kind == "export":
            self.download_loom_profile(action.path)
        elif action.kind == "import":
            self._begin_loom_import(action.path)

    def download_loom_profile(self, path: Path) -> None:
        profile = self.current_loom_profile()
        if self.demo:
            self.copy_text(
                profile.to_json(),
                "Demo loom profile manifest copied to clipboard",
            )
            self.activity.record(
                "profile",
                "Downloaded loom profile (demo)",
                detail=profile.summary(),
            )
            self.update_activity()
            return
        try:
            saved = profile.save(path)
        except OSError as error:
            self.notify(
                f"Could not save the loom profile: {error}",
                severity="error",
                timeout=8,
            )
            return
        self.activity.record(
            "profile",
            f"Downloaded loom profile · {saved}",
            detail=profile.summary(),
        )
        self.update_activity()
        self.notify(
            f"Loom profile archive saved · {profile.summary()} · {saved}",
            title="download complete",
            timeout=7,
        )
        for warning in profile.warnings:
            self.notify(warning, severity="warning", timeout=8)

    def _begin_loom_import(self, path: Path) -> None:
        if self.demo:
            try:
                profile = LoomProfile.from_dict(self.current_loom_profile().to_dict())
            except ProfileError as error:
                self.notify(str(error), severity="error", timeout=8)
                return
            message = (
                f"Demo build · {profile.summary()}, taken from this machine's demo "
                "workspace. No Nix commands run and no files are written."
            )
        else:
            try:
                profile = LoomProfile.load(path)
            except ProfileError as error:
                self.notify(str(error), severity="error", timeout=9)
                return
            channel = CHANNELS[profile.channel]
            message = (
                f"{profile.summary()} from {path}.\n\n"
                f"Channel: {channel.label} ({channel.status})\n"
                "Build verifies every package, installs what is missing, restores "
                "portable settings, and then offers the NixOS system weave. Machine "
                "specific profile and configuration paths stay unchanged."
            )
        if profile.warnings:
            message += "\n\n" + " ".join(profile.warnings)

        def confirmed(ok: bool | None) -> None:
            if ok:
                self._start_loom_import(profile)

        self.push_screen(
            ConfirmModal(
                "Build this loom profile?",
                message,
                confirm_label="Build",
            ),
            callback=confirmed,
        )

    def _start_loom_import(self, profile: LoomProfile) -> None:
        target = replace(self.settings, channel=profile.channel)
        profile.apply_to(target)
        self._prepare_loom_import(profile, target)

    @work(exclusive=True, group="profile-import")
    async def _prepare_loom_import(self, profile: LoomProfile, target: Settings) -> None:
        apps = profile.to_packages(target.channel)
        system_packages = profile.system_package_models(target.channel)
        combined = {package.attr: package for package in [*apps, *system_packages]}
        verified_note = ""

        if not self.demo and combined:
            noun = "package" if len(combined) == 1 else "packages"
            self.notify(
                f"Verifying {len(combined)} {noun} against "
                f"{target.channel_info.label}…",
                title="checking nixpkgs",
                timeout=4,
            )
            try:
                checks = await verify_packages(combined.values(), target)
            except Exception as error:
                self.notify(
                    f"Could not verify the loom profile: {error}",
                    severity="error",
                    timeout=8,
                )
                return
            failed = [check for check in checks if not check.ok]
            valid = {check.package.attr for check in checks if check.ok}
            apps = [package for package in apps if package.attr in valid]
            system_packages = [
                package for package in system_packages if package.attr in valid
            ]
            if failed:
                names = ", ".join(check.label for check in failed[:3])
                if len(failed) > 3:
                    names += f" +{len(failed) - 3} more"
                skipped = "package" if len(failed) == 1 else "packages"
                self.notify(
                    f"Skipped {len(failed)} {skipped}: {names} · {failed[0].detail}",
                    severity="warning",
                    timeout=9,
                )
            if valid:
                noun = "package" if len(valid) == 1 else "packages"
                verified_note = (
                    f"Verified {len(valid)} {noun} against "
                    f"{target.channel_info.label}"
                )
            if combined and not apps and not system_packages:
                self.notify(
                    "No packages passed verification. Nothing was installed or "
                    "changed; check the names and your connection.",
                    severity="error",
                    timeout=9,
                )
                return

        pending = [package for package in apps if not self.is_installed(package)]
        jobs = []
        for package in pending:
            try:
                jobs.append(
                    install_job(
                        package,
                        target,
                        profile=self.installed_service.profile,
                    )
                )
            except ValueError as error:
                self.notify(str(error), severity="error")

        packages = [*apps, *system_packages]
        if not jobs:
            self._complete_loom_import(profile, packages, None)
            return

        self.push_screen(
            OperationModal(
                jobs,
                self.runner,
                reduce_motion=target.reduce_motion,
                verified_note=verified_note,
            ),
            callback=lambda result: self._after_loom_import(profile, packages, result),
        )

    def _after_loom_import(
        self,
        profile: LoomProfile,
        packages: list[Package],
        result: OperationResult | None,
    ) -> None:
        if result is None:
            return
        if result.cancelled:
            self.notify(
                "Build cancelled before settings were restored.",
                severity="warning",
                timeout=6,
            )
            return
        self._after_operation(result, offer_weave=False, announce=False)
        self._complete_loom_import(profile, packages, result)

    def _complete_loom_import(
        self,
        profile: LoomProfile,
        packages: list[Package],
        result: OperationResult | None,
    ) -> None:
        self._apply_loom_settings(profile)

        if profile.wishlist:
            restored = self.wishlist.add_many(
                [Package(attr=attr) for attr in profile.wishlist],
                save=not self.demo,
            )
            if restored:
                self.update_counts()

        self.activity.record(
            "profile",
            f"Built loom profile · {profile.summary()}",
            detail=f"channel {profile.channel}",
        )
        self.update_activity()

        if result is not None and result.failed:
            self.notify(
                "Some apps failed to install. Settings were restored; the log has "
                "the details.",
                severity="error",
                timeout=9,
            )
            return

        self.notify(
            f"Loom profile built · {profile.summary()}",
            title="profile rebuilt",
            timeout=6,
        )
        if packages:
            self._offer_weave(packages, force=True)

    def _apply_loom_settings(self, profile: LoomProfile) -> None:
        changed_channel = profile.channel != self.settings.channel
        profile.apply_to(self.settings)
        if not self.demo:
            self.settings.save(self.paths.settings_file)
        self._settings_committed(changed_channel)
        self.notify(
            f"Loom settings restored · {self.settings.channel_info.label}",
            timeout=4,
        )

    def open_help(self) -> None:
        if self._modal_open():
            return
        self.push_screen(HelpModal())

    # Queue -------------------------------------------------------------------

    def toggle_queue(self, package: Package) -> bool:
        queued = self.wishlist.toggle(package, save=not self.demo)
        self.update_counts()
        if queued:
            self.notify(f"Queued {package.display_name} for later.", timeout=3)
        else:
            self.notify(f"Removed {package.display_name} from the queue.", timeout=3)
        return queued

    def queue_packages(self, packages: list[Package]) -> int:
        added = self.wishlist.add_many(list(packages), save=not self.demo)
        if added:
            self.update_counts()
        return added

    # Operations --------------------------------------------------------------

    @work(exclusive=True, group="install-verification")
    async def install_packages(self, packages: list[Package]) -> None:
        pending: list[Package] = []
        seen: set[str] = set()
        for package in packages:
            if not package.attr or package.attr in seen:
                continue
            seen.add(package.attr)
            if self.is_installed(package):
                continue
            pending.append(package)
        if not pending:
            self.notify("Everything selected is already in your profile.", timeout=4)
            return

        verified_note = ""
        if not self.demo:
            noun = "package" if len(pending) == 1 else "packages"
            self.notify(
                f"Verifying {len(pending)} {noun} against "
                f"{self.settings.channel_info.label}…",
                title="checking nixpkgs",
                timeout=4,
            )
            try:
                checks = await verify_packages(pending, self.settings)
            except Exception as error:
                self.notify(
                    f"Could not verify packages: {error}",
                    severity="error",
                    timeout=8,
                )
                return
            failed = [check for check in checks if not check.ok]
            pending = [check.package for check in checks if check.ok]
            if failed:
                names = ", ".join(check.label for check in failed[:3])
                if len(failed) > 3:
                    names += f" +{len(failed) - 3} more"
                skipped = "package" if len(failed) == 1 else "packages"
                self.notify(
                    f"Skipped {len(failed)} {skipped}: {names} · {failed[0].detail}",
                    severity="error" if not pending else "warning",
                    timeout=9,
                )
            if not pending:
                return
            noun = "package" if len(pending) == 1 else "packages"
            verified_note = (
                f"Verified {len(pending)} {noun} against "
                f"{self.settings.channel_info.label}"
            )

        jobs = []
        for package in pending:
            try:
                jobs.append(
                    install_job(
                        package,
                        self.settings,
                        profile=self.installed_service.profile,
                    )
                )
            except ValueError as error:
                self.notify(str(error), severity="error")
        if not jobs:
            return
        self.push_screen(
            OperationModal(
                jobs,
                self.runner,
                reduce_motion=self.settings.reduce_motion,
                verified_note=verified_note,
            ),
            callback=self._after_operation,
        )

    def request_remove(self, package: InstalledPackage) -> None:
        if not self.settings.confirm_remove:
            self._remove(package)
            return

        def confirmed(ok: bool | None) -> None:
            if ok:
                self._remove(package)

        self.push_screen(
            ConfirmModal(
                f"Remove {package.name}?",
                f"This removes {package.attr} from your user profile. "
                "The NixOS system configuration and other users are untouched. "
                "You can reinstall it from search at any time.",
                confirm_label="Remove",
                destructive=True,
            ),
            callback=confirmed,
        )

    def _remove(self, package: InstalledPackage) -> None:
        job = remove_job(
            package,
            self.settings,
            profile=self.installed_service.profile,
        )
        self.push_screen(
            OperationModal(
                [job],
                self.runner,
                reduce_motion=self.settings.reduce_motion,
            ),
            callback=self._after_operation,
        )

    def upgrade_all(self) -> None:
        snapshot = self.installed_snapshot
        if snapshot is None:
            self.notify("The profile is still loading.", timeout=3)
            return
        if not snapshot.packages:
            self.notify("Your profile is empty — nothing to upgrade.", timeout=4)
            return
        job = upgrade_job(self.settings, profile=self.installed_service.profile)
        self.push_screen(
            OperationModal(
                [job],
                self.runner,
                reduce_motion=self.settings.reduce_motion,
            ),
            callback=self._after_operation,
        )

    def _after_operation(
        self,
        result: OperationResult | None,
        *,
        offer_weave: bool = True,
        announce: bool = True,
    ) -> None:
        if result is None:
            return
        if self.demo:
            self._update_demo_profile(result)
        if result.kind == "install":
            for package in result.packages:
                self.wishlist.remove(package.attr, save=not self.demo)
        self._record_operation(result)
        self.update_counts()
        self.refresh_installed(force=True)
        self.refresh_views()
        modal_refresh = getattr(self.screen, "refresh_data", None)
        if callable(modal_refresh):
            with contextlib.suppress(Exception):
                modal_refresh()

        if announce:
            if result.cancelled:
                self.notify("Operation cancelled.", severity="warning", timeout=5)
            elif result.failed:
                self.notify(
                    f"{result.failed} operation{'s' if result.failed != 1 else ''} failed. "
                    "The log has the details.",
                    severity="error",
                    timeout=7,
                )
            elif self.demo:
                self.notify(
                    f"{operation_summary(result)} · demo only.",
                    title="dry run",
                    timeout=4,
                )
            else:
                self.notify(
                    f"{operation_summary(result)}.",
                    title="profile updated",
                    timeout=4,
                )

        if (
            offer_weave
            and result.kind == "install"
            and result.packages
            and result.failed == 0
            and not result.cancelled
        ):
            self._offer_weave(result.packages)

    # System weave ------------------------------------------------------------

    def _offer_weave(self, packages: list[Package], *, force: bool = False) -> None:
        if not force and not self.settings.ask_weave:
            return
        plan = self.system_service.plan([package.attr for package in packages])
        if plan.error:
            self.notify(
                f"Could not prepare a system weave: {plan.error}",
                severity="warning",
                timeout=8,
            )
            return
        if not plan.added:
            self.notify(
                "Already present in your NixOS configuration; no weave needed.",
                timeout=4,
            )
            return

        def after_prompt(choice: bool | None) -> None:
            if not choice:
                return
            if self.demo:
                self._open_weave(plan, "")
                return

            def after_password(password: str | None) -> None:
                if password is None:
                    self.notify(
                        "System weave cancelled; only your profile was changed.",
                        timeout=4,
                    )
                    return
                self._open_weave(plan, password)

            self.push_screen(SudoPasswordModal(plan), callback=after_password)

        self.push_screen(
            WeavePrompt(packages, plan, demo=self.demo),
            callback=after_prompt,
        )

    def _open_weave(self, plan: WeavePlan, password: str) -> None:
        self.push_screen(
            WeaveModal(
                plan,
                self.system_service,
                password,
                reduce_motion=self.settings.reduce_motion,
            ),
            callback=self._after_weave,
        )

    def _after_weave(self, result: WeaveResult | None) -> None:
        if result is None:
            return
        if result.cancelled:
            self.notify(
                "System weave stopped. Check the log and the configuration backup.",
                severity="warning",
                timeout=7,
            )
            self.activity.record(
                "weave",
                "System weave stopped",
                success=False,
                detail=result.path,
            )
        elif result.failed:
            message = result.messages[-1] if result.messages else "The weave did not finish."
            self.notify(message, severity="error", timeout=9)
            self.activity.record(
                "weave",
                f"Weave needs attention · {result.path}",
                success=False,
                detail=message,
            )
        else:
            noun = "package" if len(result.added) == 1 else "packages"
            if result.rebuilt:
                message = f"Woven into NixOS · {len(result.added)} {noun}. System rebuilt."
                detail = f"{result.path} · rebuilt"
            else:
                message = (
                    f"Configuration updated · {len(result.added)} {noun}. "
                    "Run sudo nixos-rebuild switch to apply it."
                )
                detail = f"{result.path} · rebuild pending"
            if result.backup:
                detail += f" · backup {result.backup}"
            self.notify(message, title="system weave", timeout=6)
            self.activity.record(
                "weave",
                f"Wove {len(result.added)} {noun} into NixOS",
                success=True,
                detail=detail,
            )
        self.update_activity()
        self.refresh_views()

    def _update_demo_profile(self, result: OperationResult) -> None:
        service = self.installed_service
        if result.kind == "install":
            for package in result.packages:
                service.demo_add(
                    InstalledPackage(
                        element=package.attr,
                        attr=package.attr,
                        version=package.version,
                        store_paths=(
                            "/nix/store/"
                            + "0" * 32
                            + f"-{package.attr}-{package.version or 'latest'}",
                        ),
                        size=24_000_000 + len(package.attr) * 2_700_000,
                        original_url=f"github:NixOS/nixpkgs/{self.settings.channel_info.branch}",
                        active=True,
                        description=package.description,
                    )
                )
        elif result.kind == "remove":
            for element in result.elements:
                service.demo_remove(element)

    def _record_operation(self, result: OperationResult) -> None:
        success = result.failed == 0 and not result.cancelled
        if result.kind == "install":
            names = ", ".join(package.display_name for package in result.packages[:4])
            if len(result.packages) > 4:
                names += f" +{len(result.packages) - 4}"
            title = f"Installed {names}" if names else "Install operation"
        elif result.kind == "remove":
            title = "Removed " + (", ".join(result.elements[:3]) or "a profile package")
        elif result.kind == "upgrade":
            title = "Upgraded the profile" if success else "Profile upgrade failed"
        else:
            title = result.kind.title() or "Operation"
        detail = ""
        if result.cancelled:
            detail = "Cancelled by the user."
        elif result.messages:
            detail = result.messages[-1]
        self.activity.record(
            result.kind or "operation",
            title,
            success=success,
            detail=detail,
        )

    # Settings ----------------------------------------------------------------

    def apply_settings(
        self,
        *,
        channel: str,
        profile: str,
        nixos_config: str,
        reduce_motion: bool,
        confirm_remove: bool,
        ask_weave: bool,
    ) -> None:
        if channel not in CHANNELS:
            return
        changed_channel = channel != self.settings.channel
        self.settings.channel = channel
        self.settings.profile = profile
        self.settings.nixos_config = nixos_config.strip()
        self.settings.reduce_motion = reduce_motion
        self.settings.confirm_remove = confirm_remove
        self.settings.ask_weave = ask_weave
        if not self.demo:
            self.settings.save(self.paths.settings_file)
        self._settings_committed(changed_channel)
        if self.demo:
            self.notify(
                f"Settings applied · {self.settings.channel_info.label} · demo only",
                title="dry run",
                timeout=3,
            )
        else:
            self.notify(
                f"Settings saved · {self.settings.channel_info.label}",
                timeout=3,
            )

    def _settings_committed(self, changed_channel: bool) -> None:
        """Refresh services and pages after settings changed in memory."""

        self.search_client.set_channel(self.settings.channel)
        self.installed_service.profile = self.settings.profile
        self.installed_service.invalidate()
        self.installed_snapshot = None

        info = self.settings.channel_info
        self.topbar.set_channel(info.label, info.status)
        self.update_counts()
        self.refresh_views()
        self.refresh_installed(force=True)
        if changed_channel:
            self.query_one(HomePage).load_catalog(force=True)
            self.query_one(SearchPage).on_channel_changed()

    def copy_text(self, text: str, label: str = "Copied to clipboard") -> None:
        try:
            self.copy_to_clipboard(text)
        except Exception as error:
            self.notify(f"Could not copy: {error}", severity="error")
            return
        self.notify(label, timeout=3)

    # Actions -----------------------------------------------------------------

    def action_show_home(self) -> None:
        self._navigate("home")

    def action_show_search(self) -> None:
        self._navigate("search")

    def action_show_new(self) -> None:
        self._navigate("new")

    def action_show_installed(self) -> None:
        self._navigate("installed")

    def action_show_settings(self) -> None:
        self._navigate("settings")

    def action_search(self) -> None:
        if self._modal_open():
            return
        self.show_page("search")

    def action_help(self) -> None:
        self.open_help()

    def action_profile(self) -> None:
        self.open_profile()

    def action_queue(self) -> None:
        self.open_queue()

    async def action_quit(self) -> None:
        await self._close_services()
        self.exit()

    # Messages ----------------------------------------------------------------

    def on_side_bar_navigate(self, event: SideBar.Navigate) -> None:
        event.stop()
        self._navigate(event.key)


def run(demo: bool = False) -> None:
    """Convenience entry point used by tests and tiny scripts."""

    LoomApp(demo=demo).run()


__all__ = ["LoomApp", "run"]
