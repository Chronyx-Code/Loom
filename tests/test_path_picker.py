from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from textual.widgets import Input, OptionList

from loom.config import AppPaths, Settings
from loom.ui.app import LoomApp
from loom.ui.path_picker import PathPickerModal


class PathPickerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="loom-picker-")
        root = Path(self.tmp.name)
        self.home = root / "home"
        self.profiles = self.home / "profiles"
        self.nested = self.profiles / "nested"
        self.nested.mkdir(parents=True)
        (self.profiles / "a.zip").write_bytes(b"PK\x03\x04")
        (self.profiles / "b.json").write_text("{}", encoding="utf-8")
        (self.profiles / "notes.txt").write_text("ignore", encoding="utf-8")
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
        self.result: Path | None | str = "unset"

    async def asyncTearDown(self) -> None:
        self.tmp.cleanup()

    def _capture(self, result: Path | None) -> None:
        self.result = result

    async def open_picker(self, pilot, picker: PathPickerModal) -> PathPickerModal:
        self.result = "unset"
        self.app.push_screen(picker, callback=self._capture)
        for _ in range(120):
            if self.app.screen is picker:
                return picker
            await pilot.pause(0.05)
        raise AssertionError(
            f"picker did not open; got {type(self.app.screen).__name__}"
        )

    def entry(self, picker: PathPickerModal, name: str):
        for entry in picker._entries:
            if entry.path.name == name:
                return entry
        raise AssertionError(
            f"{name} not listed; got {[entry.path.name for entry in picker._entries]}"
        )

    def entry_index(self, picker: PathPickerModal, name: str) -> int:
        for index, entry in enumerate(picker._entries):
            if entry.path.name == name:
                return index
        raise AssertionError(
            f"{name} not listed; got {[entry.path.name for entry in picker._entries]}"
        )

    async def test_default_archive_opens_home_and_shows_every_file(self) -> None:
        (self.home / "notes.md").write_text("hello", encoding="utf-8")
        async with self.app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.3)
            picker = await self.open_picker(
                pilot,
                PathPickerModal(
                    self.home / "loom-profile.zip",
                    mode="export",
                    home=self.home,
                ),
            )
            await pilot.pause(0.2)
            self.assertEqual(picker._current, self.home)
            self.assertEqual(picker._display_path(self.home), "~")
            names = [entry.path.name for entry in picker._entries]
            self.assertIn("profiles", names)
            self.assertIn("notes.md", names)
            self.assertFalse(self.entry(picker, "notes.md").selectable)

    async def test_export_lists_everything_then_saves_a_zip(self) -> None:
        async with self.app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.3)
            picker = await self.open_picker(
                pilot,
                PathPickerModal(self.profiles, mode="export", home=self.home),
            )
            await pilot.pause(0.2)
            names = [entry.path.name for entry in picker._entries]
            self.assertIn("nested", names)
            self.assertIn("a.zip", names)
            self.assertIn("b.json", names)
            self.assertIn("notes.txt", names)
            self.assertTrue(self.entry(picker, "a.zip").selectable)
            self.assertFalse(self.entry(picker, "b.json").selectable)
            self.assertFalse(self.entry(picker, "notes.txt").selectable)

            option_list = picker.query_one("#picker-list", OptionList)
            option_list.highlighted = self.entry_index(picker, "nested")
            await pilot.press("enter")
            await pilot.pause(0.2)
            self.assertEqual(picker._current, self.nested)

            name_input = picker.query_one("#picker-name", Input)
            name_input.value = "backup"
            name_input.focus()
            await pilot.press("enter")
            await pilot.pause(0.2)
            self.assertEqual(self.result, self.nested / "backup.zip")

    async def test_import_lists_archives_and_chooses_one(self) -> None:
        async with self.app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.3)
            picker = await self.open_picker(
                pilot,
                PathPickerModal(self.profiles, mode="import", home=self.home),
            )
            await pilot.pause(0.2)
            names = [entry.path.name for entry in picker._entries]
            self.assertIn("a.zip", names)
            self.assertIn("b.json", names)
            self.assertIn("notes.txt", names)
            self.assertTrue(self.entry(picker, "a.zip").selectable)
            self.assertTrue(self.entry(picker, "b.json").selectable)
            self.assertFalse(self.entry(picker, "notes.txt").selectable)

            option_list = picker.query_one("#picker-list", OptionList)
            option_list.highlighted = self.entry_index(picker, "a.zip")
            await pilot.press("enter")
            await pilot.pause(0.2)
            self.assertEqual(self.result, self.profiles / "a.zip")

    async def test_export_turns_a_json_name_into_a_zip(self) -> None:
        async with self.app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.3)
            picker = await self.open_picker(
                pilot,
                PathPickerModal(self.profiles, mode="export", home=self.home),
            )
            await pilot.pause(0.2)
            name_input = picker.query_one("#picker-name", Input)
            name_input.value = "legacy.json"
            name_input.focus()
            await pilot.press("enter")
            await pilot.pause(0.2)
            self.assertEqual(self.result, self.profiles / "legacy.zip")

    async def test_combined_picker_returns_an_existing_json_archive(self) -> None:
        async with self.app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.3)
            picker = await self.open_picker(
                pilot,
                PathPickerModal(
                    self.profiles,
                    mode="export",
                    combined=True,
                    home=self.home,
                ),
            )
            await pilot.pause(0.2)
            names = [entry.path.name for entry in picker._entries]
            self.assertIn("b.json", names)
            self.assertIn("notes.txt", names)
            self.assertTrue(self.entry(picker, "b.json").selectable)
            self.assertFalse(self.entry(picker, "notes.txt").selectable)

            option_list = picker.query_one("#picker-list", OptionList)
            option_list.highlighted = self.entry_index(picker, "b.json")
            await pilot.press("enter")
            await pilot.pause(0.2)
            name_input = picker.query_one("#picker-name", Input)
            self.assertEqual(name_input.value, "b.json")
            name_input.focus()
            await pilot.press("enter")
            await pilot.pause(0.2)
            self.assertEqual(self.result, self.profiles / "b.json")

    async def test_backspace_goes_up_a_folder(self) -> None:
        async with self.app.run_test(size=(140, 44)) as pilot:
            await pilot.pause(0.3)
            picker = await self.open_picker(
                pilot,
                PathPickerModal(self.nested, mode="import", home=self.home),
            )
            await pilot.pause(0.2)
            self.assertEqual(picker._current, self.nested)
            await pilot.press("backspace")
            await pilot.pause(0.2)
            self.assertEqual(picker._current, self.profiles)

    async def test_escape_cancels_without_a_path(self) -> None:
        async with self.app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.3)
            await self.open_picker(
                pilot,
                PathPickerModal(self.profiles, mode="import", home=self.home),
            )
            await pilot.pause(0.2)
            await pilot.press("escape")
            await pilot.pause(0.2)
            self.assertIsNone(self.result)


if __name__ == "__main__":
    unittest.main()
