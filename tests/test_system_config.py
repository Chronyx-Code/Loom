from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from loom.config import Settings
from loom.services.system_config import (
    DEMO_CONFIG,
    SystemConfigService,
    system_packages_from_text,
    weave_text,
)

SYSTEM_CONFIG = """{ config, pkgs, ... }:

{
  # Installs command-line and security tools for all users.
  environment.systemPackages = with pkgs; [
    nano
    pkgs.appimage-run
    # blender is mentioned here but not installed
  ];

  system.stateVersion = "26.11";
}
"""

INLINE_CONFIG = """{ config, pkgs, ... }:
{
  environment.systemPackages = [ pkgs.git ];
}
"""

NO_BLOCK_CONFIG = """{ config, pkgs, ... }:
{
  system.stateVersion = "26.11";
}
"""

UNSUPPORTED_CONFIG = """{ config, pkgs, ... }:
{
  environment.systemPackages = lib.mkForce [ pkgs.git ];
}
"""


class WeaveTextTests(unittest.TestCase):
    def test_inserts_and_keeps_existing_entries(self) -> None:
        updated, added, present, created, error = weave_text(SYSTEM_CONFIG, ["blender"])
        self.assertEqual(error, "")
        self.assertEqual(added, ["blender"])
        self.assertEqual(present, [])
        self.assertFalse(created)
        self.assertIn("    nano\n", updated)
        self.assertIn("    pkgs.appimage-run\n", updated)
        self.assertIn("    pkgs.blender\n", updated)
        self.assertNotIn("pkgs.appimage-run\n    pkgs.git", updated)
        self.assertTrue(updated.rstrip().endswith("}"))

    def test_detects_existing_bare_and_prefixed_attrs(self) -> None:
        updated, added, present, created, error = weave_text(
            SYSTEM_CONFIG, ["nano", "appimage-run", "blender"]
        )
        self.assertEqual(error, "")
        self.assertEqual(present, ["nano", "appimage-run"])
        self.assertEqual(added, ["blender"])
        self.assertFalse(created)
        self.assertIn("pkgs.blender", updated)

    def test_all_present_is_a_noop(self) -> None:
        updated, added, present, created, error = weave_text(
            SYSTEM_CONFIG, ["nano", "pkgs.appimage-run"]
        )
        self.assertEqual(error, "")
        self.assertEqual(added, [])
        self.assertEqual(present, ["nano", "pkgs.appimage-run"])
        self.assertEqual(updated, SYSTEM_CONFIG)

    def test_ignores_names_inside_comments(self) -> None:
        updated, added, _, _, error = weave_text(SYSTEM_CONFIG, ["blender", "nautilus"])
        self.assertEqual(error, "")
        self.assertEqual(added, ["blender", "nautilus"])
        self.assertIn("    pkgs.nautilus\n", updated)

    def test_inline_list_becomes_multiline(self) -> None:
        updated, added, _, created, error = weave_text(INLINE_CONFIG, ["htop"])
        self.assertEqual(error, "")
        self.assertEqual(added, ["htop"])
        self.assertFalse(created)
        self.assertIn("  environment.systemPackages = [\n", updated)
        self.assertIn("    pkgs.git\n", updated)
        self.assertIn("    pkgs.htop\n", updated)
        self.assertIn("  ];\n", updated)

    def test_creates_block_before_final_brace(self) -> None:
        updated, added, present, created, error = weave_text(NO_BLOCK_CONFIG, ["htop"])
        self.assertEqual(error, "")
        self.assertEqual(added, ["htop"])
        self.assertEqual(present, [])
        self.assertTrue(created)
        self.assertIn("  environment.systemPackages = with pkgs; [\n", updated)
        self.assertIn("    pkgs.htop\n", updated)
        self.assertTrue(updated.rstrip().endswith("}"))

    def test_unsupported_expression_is_reported(self) -> None:
        updated, added, present, created, error = weave_text(UNSUPPORTED_CONFIG, ["htop"])
        self.assertEqual(updated, UNSUPPORTED_CONFIG)
        self.assertEqual(added, [])
        self.assertEqual(present, [])
        self.assertFalse(created)
        self.assertIn("could not understand", error)

    def test_invalid_attribute_is_rejected(self) -> None:
        updated, added, present, created, error = weave_text(SYSTEM_CONFIG, ["htop; rm -rf /"])
        self.assertEqual(updated, SYSTEM_CONFIG)
        self.assertEqual(added, [])
        self.assertFalse(created)
        self.assertIn("Invalid package attribute", error)

    def test_duplicate_request_is_deduplicated(self) -> None:
        updated, added, _, _, error = weave_text(SYSTEM_CONFIG, ["htop", "htop"])
        self.assertEqual(error, "")
        self.assertEqual(added, ["htop"])
        self.assertEqual(updated.count("pkgs.htop"), 1)


class SystemPackagesFromTextTests(unittest.TestCase):
    def test_reads_simple_entries(self) -> None:
        self.assertEqual(
            system_packages_from_text(SYSTEM_CONFIG),
            ["nano", "appimage-run"],
        )

    def test_reads_inline_lists_and_strips_pkgs(self) -> None:
        self.assertEqual(system_packages_from_text(INLINE_CONFIG), ["git"])

    def test_reads_demo_config(self) -> None:
        self.assertEqual(system_packages_from_text(DEMO_CONFIG), ["firefox", "git"])

    def test_skips_unknown_expressions(self) -> None:
        self.assertEqual(system_packages_from_text(UNSUPPORTED_CONFIG), [])
        self.assertEqual(system_packages_from_text(NO_BLOCK_CONFIG), [])

    def test_skips_function_entries_in_a_list(self) -> None:
        text = """{ pkgs, ... }:
{
  environment.systemPackages = with pkgs; [
    git
    (pkgs.foo.override { enable = true; })
    python3Packages.requests
  ];
}
"""
        self.assertEqual(
            system_packages_from_text(text),
            ["git", "python3Packages.requests"],
        )


class SystemConfigServiceTests(unittest.TestCase):
    def test_current_attrs_reads_the_configured_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "configuration.nix"
            path.write_text(SYSTEM_CONFIG, encoding="utf-8")
            service = SystemConfigService(
                Settings(channel="unstable", nixos_config=str(path))
            )
            self.assertEqual(service.current_attrs(), ["nano", "appimage-run"])

    def test_current_attrs_demo_config(self) -> None:
        service = SystemConfigService(Settings(channel="unstable"), demo=True)
        self.assertEqual(service.current_attrs(), ["firefox", "git"])

    def test_plan_reads_and_edits_a_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "configuration.nix"
            path.write_text(SYSTEM_CONFIG, encoding="utf-8")
            settings = Settings(channel="unstable", nixos_config=str(path))
            service = SystemConfigService(settings)
            plan = service.plan(["blender"])
            self.assertEqual(plan.error, "")
            self.assertEqual(plan.added, ("blender",))
            self.assertEqual(plan.path, path)
            self.assertIn("pkgs.blender", plan.updated)
            self.assertNotIn("pkgs.blender", plan.original)

    def test_demo_plan_never_reads_the_real_path(self) -> None:
        settings = Settings(channel="unstable", nixos_config="/definitely/not/a/real/file")
        service = SystemConfigService(settings, demo=True)
        plan = service.plan(["blender"])
        self.assertEqual(plan.error, "")
        self.assertEqual(plan.added, ("blender",))
        self.assertEqual(plan.original, DEMO_CONFIG)
        self.assertIn("pkgs.blender", plan.updated)

    def test_missing_file_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(
                channel="unstable",
                nixos_config=str(Path(tmp) / "missing.nix"),
            )
            plan = SystemConfigService(settings).plan(["htop"])
            self.assertIn("does not exist", plan.error)


if __name__ == "__main__":
    unittest.main()
