from __future__ import annotations

import asyncio
import unittest

from loom.config import Settings
from loom.models import InstalledPackage, OperationResult, Package
from loom.services.progress import ProgressTracker
from loom.services.runner import (
    OperationRunner,
    install_job,
    operation_summary,
    remove_job,
    upgrade_job,
)
from loom.services.snippets import (
    install_command,
    module_export,
    shell_script,
    system_packages_snippet,
)


class SnippetTests(unittest.TestCase):
    def test_install_command(self) -> None:
        settings = Settings(channel="unstable")
        command = install_command(settings, "firefox")
        self.assertIn("nix profile add", command)
        self.assertIn("nixos-unstable#firefox", command)

    def test_system_snippet(self) -> None:
        snippet = system_packages_snippet(["firefox", "python3Packages.requests", "bad; rm"])
        self.assertIn("pkgs.firefox", snippet)
        self.assertIn("pkgs.python3Packages.requests", snippet)
        self.assertNotIn("bad; rm", snippet)
        self.assertIn("sudo nixos-rebuild switch", snippet)

    def test_module_export(self) -> None:
        module = module_export(["git"])
        self.assertIn("{ pkgs, ... }:", module)
        self.assertIn("pkgs.git", module)

    def test_shell_script(self) -> None:
        settings = Settings(channel="26.11")
        script = shell_script(settings, ["git", "htop"])
        self.assertIn("set -euo pipefail", script)
        self.assertIn("nixos-26.11#git", script)


class RunnerTests(unittest.TestCase):
    def test_job_building(self) -> None:
        settings = Settings(channel="unstable")
        job = install_job(Package(attr="hello"), settings)
        self.assertEqual(job.kind, "install")
        self.assertIn("github:NixOS/nixpkgs/nixos-unstable#hello", job.argv)
        self.assertIn("--extra-experimental-features", job.argv)

    def test_invalid_attr(self) -> None:
        with self.assertRaises(ValueError):
            install_job(Package(attr="hello;rm"), Settings(channel="unstable"))

    def test_remove_job(self) -> None:
        package = InstalledPackage(element="hello", attr="hello")
        job = remove_job(package, Settings(channel="unstable"))
        self.assertEqual(job.kind, "remove")
        self.assertIn("remove", job.argv)
        self.assertIn("hello", job.argv)

    def test_upgrade_job(self) -> None:
        job = upgrade_job(Settings(channel="unstable"))
        self.assertEqual(job.kind, "upgrade")
        self.assertIn("--all", job.argv)

    def test_operation_summaries(self) -> None:
        self.assertEqual(
            operation_summary(OperationResult(kind="install", succeeded=2)),
            "Installed 2 packages into your profile",
        )
        self.assertEqual(
            operation_summary(OperationResult(kind="remove", succeeded=1)),
            "Removed 1 package from your profile",
        )
        self.assertEqual(
            operation_summary(OperationResult(kind="upgrade", succeeded=1)),
            "Upgraded all profile packages",
        )

    def test_demo_stream(self) -> None:
        async def run() -> None:
            runner = OperationRunner(demo=True, demo_delay=0)
            job = install_job(Package(attr="hello", version="1.0"), Settings(channel="unstable"))
            events = [event async for event in runner.stream(job)]
            self.assertTrue(any("profile updated" in event.text for event in events))
            self.assertEqual(events[-1].kind, "done")
            self.assertEqual(events[-1].returncode, 0)

        asyncio.run(run())


class ProgressTests(unittest.TestCase):
    def test_phases_advance(self) -> None:
        tracker = ProgressTracker("install")
        self.assertEqual(tracker.label, "Resolving package")
        tracker.observe("copying path '/nix/store/...' from cache.nixos.org")
        self.assertGreater(tracker.fraction, 0.1)
        tracker.observe("building '/nix/store/...drv'")
        self.assertGreaterEqual(tracker.fraction, 0.5)
        tracker.observe("adding 'firefox' to the profile")
        self.assertGreater(tracker.fraction, 0.7)
        tracker.complete()
        self.assertEqual(tracker.fraction, 1.0)

    def test_error_recording(self) -> None:
        tracker = ProgressTracker("install")
        tracker.observe("error: attribute 'nope' missing")
        self.assertTrue(tracker.errors)
        self.assertEqual(tracker.phase_index, 0)


if __name__ == "__main__":
    unittest.main()
