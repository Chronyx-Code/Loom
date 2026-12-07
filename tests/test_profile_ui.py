from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from textual.widgets import Input, OptionList

from loom.config import AppPaths, Settings
from loom.ui.app import LoomApp
from loom.ui.path_picker import PathPickerModal
from loom.ui.profile import ProfileModal


class ProfileUiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="loom-profile-ui-")
        root = Path(self.tmp.name)
        self.home = root / "home"
        self.home.mkdir()
        self.paths = AppPaths(
            root / "config",
            root / "cache",
            root / "state",
            home_dir=self.home,
        )
        self.app = LoomApp(
            demo=True,
            settings=Settings(channel="unstable", first_run=False),
            paths=self.paths,
            demo_delay=0.01,
        )

    async def asyncTearDown(self) -> None:
        self.tmp.cleanup()

    async def wait_for_modal(self, pilot) -> ProfileModal:
        for _ in range(120):
            if isinstance(self.app.screen, ProfileModal):
                return self.app.screen
            await pilot.pause(0.05)
        raise AssertionError(f"profile modal did not open; got {type(self.app.screen).__name__}")

    async def wait_for_picker(self, pilot) -> PathPickerModal:
        for _ in range(120):
            if isinstance(self.app.screen, PathPickerModal):
                return self.app.screen
            await pilot.pause(0.05)
        raise AssertionError(f"picker did not open; got {type(self.app.screen).__name__}")

    async def test_browse_button_picks_a_download_folder(self) -> None:
        saves = self.home / "saves"
        saves.mkdir()
        async with self.app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.4)
            self.app.show_page("settings")
            await pilot.pause(0.3)
            await pilot.click("#settings-profile-download")
            modal = await self.wait_for_modal(pilot)
            await pilot.click("#profile-browse")
            picker = await self.wait_for_picker(pilot)
            await pilot.pause(0.2)
            self.assertEqual(picker._current, self.home)
            self.assertEqual(picker.home, self.home)

            option_list = picker.query_one("#picker-list", OptionList)
            index = next(
                index
                for index, entry in enumerate(picker._entries)
                if entry.path == saves
            )
            option_list.highlighted = index
            await pilot.press("enter")
            await pilot.pause(0.2)

            name_input = picker.query_one("#picker-name", Input)
            name_input.value = "workspace"
            name_input.focus()
            await pilot.press("enter")
            await pilot.pause(0.3)

            self.assertIs(self.app.screen, modal)
            self.assertEqual(
                modal.query_one("#profile-path", Input).value,
                str(saves / "workspace.zip"),
            )
            self.assertFalse((saves / "workspace.zip").exists())
            modal.dismiss(None)
            await pilot.pause(0.2)
            self.assertFalse(self.paths.profile_file.exists())

    async def test_settings_buttons_open_download_and_build_modes(self) -> None:
        async with self.app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.4)
            self.app.show_page("settings")
            await pilot.pause(0.3)

            self.assertTrue(self.app.query("#settings-profile-download"))
            self.assertTrue(self.app.query("#settings-profile-build"))

            await pilot.click("#settings-profile-download")
            modal = await self.wait_for_modal(pilot)
            self.assertEqual(modal.mode, "export")
            self.assertTrue(modal.query("#profile-download"))
            self.assertFalse(modal.query("#profile-import"))
            modal.dismiss(None)
            await pilot.pause(0.2)

            await pilot.click("#settings-profile-build")
            modal = await self.wait_for_modal(pilot)
            self.assertEqual(modal.mode, "import")
            self.assertFalse(modal.query("#profile-download"))
            self.assertTrue(modal.query("#profile-import"))
            modal.dismiss(None)
            await pilot.pause(0.2)

            self.assertFalse(self.paths.profile_file.exists())

    async def test_browse_button_picks_an_archive_for_build(self) -> None:
        profiles = self.home / "profiles"
        profiles.mkdir()
        archive = profiles / "other.zip"
        archive.write_bytes(b"PK\x03\x04")
        async with self.app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.4)
            self.app.show_page("settings")
            await pilot.pause(0.3)
            await pilot.click("#settings-profile-build")
            modal = await self.wait_for_modal(pilot)
            await pilot.click("#profile-browse")
            picker = await self.wait_for_picker(pilot)
            await pilot.pause(0.2)
            self.assertEqual(picker.mode, "import")
            self.assertEqual(picker._current, self.home)

            option_list = picker.query_one("#picker-list", OptionList)
            folder_index = next(
                index
                for index, entry in enumerate(picker._entries)
                if entry.path == profiles
            )
            option_list.highlighted = folder_index
            await pilot.press("enter")
            await pilot.pause(0.2)

            index = next(
                index
                for index, entry in enumerate(picker._entries)
                if entry.path == archive
            )
            option_list.highlighted = index
            await pilot.press("enter")
            await pilot.pause(0.3)

            self.assertIs(self.app.screen, modal)
            self.assertEqual(
                modal.query_one("#profile-path", Input).value,
                str(archive),
            )
            modal.dismiss(None)
            await pilot.pause(0.2)
            self.assertFalse(self.paths.profile_file.exists())

    async def test_browse_is_reachable_by_keyboard(self) -> None:
        async with self.app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.4)
            await pilot.press("p")
            modal = await self.wait_for_modal(pilot)
            self.assertEqual(getattr(self.app.focused, "id", None), "profile-download")
            await pilot.press("shift+tab")
            await pilot.pause(0.2)
            self.assertEqual(getattr(self.app.focused, "id", None), "profile-browse")
            await pilot.press("enter")
            picker = await self.wait_for_picker(pilot)
            self.assertTrue(picker.combined)
            picker.dismiss(None)
            await pilot.pause(0.2)
            modal.dismiss(None)
            await pilot.pause(0.2)
            self.assertFalse(self.paths.profile_file.exists())

    async def test_global_p_opens_the_combined_dialog(self) -> None:
        async with self.app.run_test(size=(140, 44)) as pilot:
            await pilot.pause(0.4)
            await pilot.press("p")
            modal = await self.wait_for_modal(pilot)
            self.assertIsNone(modal.mode)
            self.assertTrue(modal.query("#profile-download"))
            self.assertTrue(modal.query("#profile-import"))
            await pilot.click("#profile-browse")
            picker = await self.wait_for_picker(pilot)
            self.assertTrue(picker.combined)
            picker.dismiss(None)
            await pilot.pause(0.2)
            modal.dismiss(None)
            await pilot.pause(0.2)
            self.assertFalse(self.paths.profile_file.exists())


if __name__ == "__main__":
    unittest.main()
