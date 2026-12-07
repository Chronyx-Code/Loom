from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from loom import __version__
from loom.cli import build_parser, main, status_text
from loom.config import AppPaths, Settings


class CliTests(unittest.TestCase):
    def test_version_subcommand(self) -> None:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = main(["version"])
        self.assertEqual(code, 0)
        output = buffer.getvalue()
        self.assertIn(f"loom {__version__}", output)
        self.assertIn("Python", output)
        self.assertIn("Textual", output)

    def test_version_flag(self) -> None:
        buffer = io.StringIO()
        with self.assertRaises(SystemExit) as raised, contextlib.redirect_stdout(buffer):
            build_parser().parse_args(["--version"])
        self.assertEqual(raised.exception.code, 0)
        self.assertEqual(buffer.getvalue().strip(), f"loom {__version__}")

    def test_status_text_reports_setup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = AppPaths(
                config_dir=root / "config",
                cache_dir=root / "cache",
                state_dir=root / "state",
                home_dir=root / "home",
            )
            settings = Settings(
                channel="26.05",
                profile=str(root / "profile"),
                nixos_config=str(root / "configuration.nix"),
                first_run=False,
            )
            text = status_text(
                settings,
                paths,
                system_version="26.05.1234 (test)",
                nix_path="/nix/bin/nix",
                nix_version="nix (Nix) 2.31.1",
            )
        self.assertIn(f"loom {__version__} · 26.05.1234 (test)", text)
        self.assertIn("nixos-26.05 (stable)", text)
        self.assertIn(f"{root / 'profile'} · missing", text)
        self.assertIn(f"{root / 'configuration.nix'} · missing", text)
        self.assertIn("/nix/bin/nix · nix (Nix) 2.31.1", text)
        self.assertIn("defaults", text)
        self.assertIn(str(paths.profile_file), text)
        self.assertIn("weave on", text)

    def test_status_handles_missing_nix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = AppPaths(
                root / "config",
                root / "cache",
                root / "state",
                home_dir=root / "home",
            )
            settings = Settings(channel="unstable", first_run=False)
            text = status_text(
                settings,
                paths,
                system_version="NixOS not detected",
                nix_path="",
                nix_version="",
            )
        self.assertIn("NixOS not detected", text)
        self.assertIn("not found", text)

    def test_status_subcommand_parses(self) -> None:
        args = build_parser().parse_args(["status"])
        self.assertEqual(args.command, "status")

    def test_profile_export_parses(self) -> None:
        args = build_parser().parse_args(["profile", "export", "/tmp/bundle.zip"])
        self.assertEqual(args.command, "profile")
        self.assertEqual(args.profile_command, "export")
        self.assertEqual(args.path, "/tmp/bundle.zip")

    def test_profile_import_parses(self) -> None:
        args = build_parser().parse_args(
            ["profile", "import", "bundle.zip", "--yes", "--weave"]
        )
        self.assertEqual(args.profile_command, "import")
        self.assertTrue(args.yes)
        self.assertTrue(args.weave)

    def test_profile_command_aliases(self) -> None:
        download = build_parser().parse_args(["profile", "download"])
        insert = build_parser().parse_args(["profile", "insert", "bundle.zip"])
        self.assertEqual(download.profile_command, "download")
        self.assertEqual(insert.profile_command, "insert")

    def test_profile_commands_refuse_demo_mode(self) -> None:
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            self.assertEqual(main(["--demo", "profile", "export"]), 2)
        self.assertIn("without --demo", error.getvalue())


if __name__ == "__main__":
    unittest.main()
