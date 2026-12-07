from __future__ import annotations

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from loom import __version__
from loom.config import AppPaths, Settings
from loom.models import InstalledPackage, Package, SystemInfo
from loom.services import loom_profile as profile_module
from loom.services.loom_profile import (
    BUNDLE_MEMBER,
    DEFAULT_FILENAME,
    FORMAT_NAME,
    FORMAT_VERSION,
    INSTRUCTIONS_MEMBER,
    README_MEMBER,
    LoomProfile,
    ProfileError,
    ProfilePackage,
)


def sample_profile() -> LoomProfile:
    return LoomProfile(
        channel="26.11",
        packages=[
            ProfilePackage(attr="firefox", name="firefox", version="161.0"),
            ProfilePackage(attr="python3Packages.requests", version="2.32.3"),
        ],
        system_packages=["git", "nano"],
        wishlist=["ripgrep"],
        settings=Settings(channel="26.11").portable(),
        created_at="2026-12-06T12:00:00Z",
    )


class ProfilePackageTests(unittest.TestCase):
    def test_accepts_strings_and_objects(self) -> None:
        self.assertEqual(ProfilePackage.from_value("firefox").attr, "firefox")
        package = ProfilePackage.from_value(
            {"attr": "git", "name": "git", "version": "2.56.1"}
        )
        self.assertEqual(package.version, "2.56.1")
        self.assertIsNone(ProfilePackage.from_value("bad; rm -rf /"))
        self.assertIsNone(ProfilePackage.from_value(12))

    def test_default_name_is_the_last_attribute_part(self) -> None:
        self.assertEqual(ProfilePackage(attr="python3Packages.requests").name, "requests")


class LoomProfileTests(unittest.TestCase):
    def test_capture_dedupes_and_filters(self) -> None:
        settings = Settings(channel="unstable", reduce_motion=True)
        installed = [
            InstalledPackage(element="firefox", attr="firefox", version="161.0"),
            InstalledPackage(element="firefox", attr="firefox", version="161.0"),
            InstalledPackage(element="bad", attr="bad; rm", version="1"),
            InstalledPackage(
                element="private",
                attr="private",
                original_url="path:/home/me/private",
            ),
        ]
        source = SystemInfo(nixos_version="26.11", kernel="6.18", generation=23)
        profile = LoomProfile.capture(
            settings,
            installed,
            wishlist=["ripgrep", "firefox", "bad; rm"],
            system_packages=["git", "firefox", "bad; rm"],
            source=source,
        )
        self.assertEqual(profile.attrs, ["firefox"])
        self.assertEqual(profile.system_packages, ["git"])
        self.assertEqual(profile.wishlist, ["ripgrep"])
        self.assertEqual(profile.settings["reduce_motion"], True)
        self.assertEqual(profile.source["generation"], 23)
        self.assertTrue(any("not installed from nixpkgs" in warning for warning in profile.warnings))

    def test_capture_skips_flake_defaults(self) -> None:
        installed = [
            InstalledPackage(
                element="loom",
                attr="default",
                original_url="path:/home/me/Projects/loom",
            )
        ]
        profile = LoomProfile.capture(Settings(channel="unstable"), installed)
        self.assertEqual(profile.attrs, [])
        self.assertIn("not installed from nixpkgs", " ".join(profile.warnings))

    def test_round_trip_through_zip_and_disk(self) -> None:
        profile = sample_profile()
        with tempfile.TemporaryDirectory() as tmp:
            path = profile.save(Path(tmp) / "bundle.zip")
            self.assertTrue(path.exists())
            self.assertTrue(zipfile.is_zipfile(path))
            loaded = LoomProfile.load(path)
        self.assertEqual(loaded.to_dict(), profile.to_dict())
        self.assertEqual(loaded.attrs, ["firefox", "python3Packages.requests"])
        self.assertEqual(loaded.wishlist, ["ripgrep"])

    def test_archive_has_manifest_readme_and_instructions(self) -> None:
        profile = sample_profile()
        payload = profile.to_archive_bytes()
        self.assertTrue(payload.startswith(b"PK"))
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            self.assertEqual(
                sorted(archive.namelist()),
                sorted([BUNDLE_MEMBER, INSTRUCTIONS_MEMBER, README_MEMBER]),
            )
            manifest = json.loads(archive.read(BUNDLE_MEMBER))
            readme = archive.read(README_MEMBER).decode("utf-8")
            instructions = archive.read(INSTRUCTIONS_MEMBER).decode("utf-8")
        self.assertEqual(manifest, profile.to_dict())
        self.assertIn("# Your loom profile", readme)
        self.assertIn("Only loom can rebuild it", readme)
        self.assertIn("26.11", readme)
        self.assertIn("INSTRUCTIONS.txt", readme)
        self.assertIn("Only loom can rebuild it", instructions)
        self.assertIn("loom profile import loom-profile.zip", instructions)

    def test_save_into_directory_uses_default_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = sample_profile().save(Path(tmp))
            self.assertEqual(path.name, DEFAULT_FILENAME)
            self.assertEqual(path.suffix, ".zip")
            self.assertTrue(path.exists())
            self.assertTrue(zipfile.is_zipfile(path))

    def test_loads_legacy_plain_json_profiles(self) -> None:
        profile = sample_profile()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy.json"
            path.write_text(profile.to_json(), encoding="utf-8")
            loaded = LoomProfile.load(path)
        self.assertEqual(loaded.to_dict(), profile.to_dict())

    def test_archive_import_ignores_extra_members(self) -> None:
        profile = sample_profile()
        with tempfile.TemporaryDirectory() as tmp:
            path = profile.save(Path(tmp) / "bundle.zip")
            with zipfile.ZipFile(path, "a") as archive:
                archive.writestr("notes.txt", "extra member")
            loaded = LoomProfile.load(path)
        self.assertEqual(loaded.to_dict(), profile.to_dict())

    def test_rejects_zip_without_a_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "other.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(README_MEMBER, "# not a loom profile")
            with self.assertRaisesRegex(ProfileError, "does not contain loom-profile.json"):
                LoomProfile.load(path)

    def test_rejects_invalid_manifest_json_in_zip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(BUNDLE_MEMBER, "{not json")
            with self.assertRaisesRegex(ProfileError, "not valid JSON"):
                LoomProfile.load(path)

    def test_rejects_oversized_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "huge.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(BUNDLE_MEMBER, "x" * 2048)
            with (
                mock.patch.object(profile_module, "MAX_BUNDLE_BYTES", 1024),
                self.assertRaisesRegex(ProfileError, "larger than"),
            ):
                LoomProfile.load(path)

    def test_json_has_portable_format_markers(self) -> None:
        data = json.loads(sample_profile().to_json())
        self.assertEqual(data["format"], FORMAT_NAME)
        self.assertEqual(data["version"], FORMAT_VERSION)
        self.assertEqual(data["loom_version"], __version__)
        self.assertEqual(data["packages"][0]["attr"], "firefox")

    def test_accepts_hand_written_string_packages(self) -> None:
        profile = LoomProfile.from_dict(
            {
                "format": FORMAT_NAME,
                "version": 1,
                "channel": "unstable",
                "packages": ["firefox", {"attr": "git"}],
                "system_packages": ["nano", "nano"],
            }
        )
        self.assertEqual(profile.attrs, ["firefox", "git"])
        self.assertEqual(profile.system_packages, ["nano"])

    def test_rejects_wrong_format(self) -> None:
        with self.assertRaisesRegex(ProfileError, "not a loom profile"):
            LoomProfile.from_dict({"version": 1, "channel": "unstable"})

    def test_rejects_newer_format(self) -> None:
        with self.assertRaisesRegex(ProfileError, "Update loom first"):
            LoomProfile.from_dict(
                {
                    "format": FORMAT_NAME,
                    "version": FORMAT_VERSION + 1,
                    "channel": "unstable",
                }
            )

    def test_rejects_unknown_channel(self) -> None:
        with self.assertRaisesRegex(ProfileError, "unknown nixpkgs channel"):
            LoomProfile.from_dict(
                {"format": FORMAT_NAME, "version": 1, "channel": "ancient"}
            )

    def test_load_reports_missing_and_broken_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ProfileError, "does not exist"):
                LoomProfile.load(Path(tmp) / "missing.json")
            broken = Path(tmp) / "broken.json"
            broken.write_text("{not json", encoding="utf-8")
            with self.assertRaisesRegex(ProfileError, "not valid JSON"):
                LoomProfile.load(broken)

    def test_apply_to_keeps_machine_specific_paths(self) -> None:
        settings = Settings(
            channel="unstable",
            profile="/old/machine/profile",
            nixos_config="/old/machine/configuration.nix",
        )
        sample_profile().apply_to(settings)
        self.assertEqual(settings.channel, "26.11")
        self.assertEqual(settings.profile, "/old/machine/profile")
        self.assertEqual(settings.nixos_config, "/old/machine/configuration.nix")

    def test_to_packages_preserves_names_and_channel(self) -> None:
        packages = sample_profile().to_packages("26.11")
        self.assertIsInstance(packages[0], Package)
        self.assertEqual(packages[0].name, "firefox")
        self.assertEqual(packages[0].channel, "26.11")

    def test_summary(self) -> None:
        summary = sample_profile().summary()
        self.assertIn("2 apps", summary)
        self.assertIn("2 system packages", summary)
        self.assertIn("1 queued", summary)

    def test_app_paths_expose_the_default_archive(self) -> None:
        paths = AppPaths(
            Path("/tmp/config"),
            Path("/tmp/cache"),
            Path("/tmp/state"),
            home_dir=Path("/tmp/home"),
        )
        self.assertEqual(paths.profile_file, Path("/tmp/home/loom-profile.zip"))


class PortableSettingsTests(unittest.TestCase):
    def test_round_trip(self) -> None:
        source = Settings(
            channel="26.05",
            cache_ttl_minutes=120,
            new_scan_hours=12,
            new_scan_budget=20,
            new_scan_days=14,
            max_search_results=80,
            reduce_motion=True,
            confirm_remove=False,
            ask_weave=False,
        )
        target = Settings(channel="unstable")
        target.apply_portable(source.portable())
        self.assertEqual(target.channel, "26.05")
        self.assertEqual(target.cache_ttl_minutes, 120)
        self.assertEqual(target.new_scan_hours, 12)
        self.assertEqual(target.new_scan_budget, 20)
        self.assertEqual(target.new_scan_days, 14)
        self.assertEqual(target.max_search_results, 80)
        self.assertTrue(target.reduce_motion)
        self.assertFalse(target.confirm_remove)
        self.assertFalse(target.ask_weave)

    def test_clamps_and_ignores_wrong_types(self) -> None:
        settings = Settings(channel="unstable")
        settings.apply_portable(
            {
                "channel": "ancient",
                "cache_ttl_minutes": 999_999,
                "new_scan_budget": "many",
                "reduce_motion": "yes",
                "install_ref_template": "file:///tmp/nixpkgs",
            }
        )
        self.assertEqual(settings.channel, "unstable")
        self.assertEqual(settings.cache_ttl_minutes, 10_080)
        self.assertEqual(settings.new_scan_budget, 12)
        self.assertFalse(settings.reduce_motion)
        self.assertEqual(settings.install_ref_template, "github:NixOS/nixpkgs/{branch}")


if __name__ == "__main__":
    unittest.main()
