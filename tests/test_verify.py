from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

from loom.config import Settings
from loom.models import Package
from loom.services.nix import CommandResult
from loom.services.verify import verify_package, verify_packages


class VerifyTests(unittest.IsolatedAsyncioTestCase):
    async def test_verifies_existing_attribute(self) -> None:
        package = Package(attr="firefox")
        run = AsyncMock(
            return_value=CommandResult(returncode=0, stdout="firefox-161.0\n")
        )
        with patch("loom.services.verify.nix.run", run):
            check = await verify_package(package, Settings(channel="unstable"))

        self.assertTrue(check.ok)
        self.assertEqual(check.detail, "firefox-161.0")
        argv = run.await_args.args[0]
        self.assertIn("eval", argv)
        self.assertIn("--raw", argv)
        self.assertEqual(
            argv[-1],
            "github:NixOS/nixpkgs/nixos-unstable#firefox.name",
        )

    async def test_invalid_attribute_skips_nix(self) -> None:
        package = Package(attr="hello;rm")
        run = AsyncMock()
        with patch("loom.services.verify.nix.run", run):
            check = await verify_package(package, Settings(channel="unstable"))

        self.assertFalse(check.ok)
        self.assertEqual(check.detail, "invalid package attribute")
        run.assert_not_awaited()

    async def test_missing_attribute_is_friendly(self) -> None:
        package = Package(attr="not-a-real-package")
        run = AsyncMock(
            return_value=CommandResult(
                returncode=1,
                stderr=(
                    "error: flake 'github:NixOS/nixpkgs/nixos-unstable' does not "
                    "provide attribute 'not-a-real-package.name'"
                ),
            )
        )
        with patch("loom.services.verify.nix.run", run):
            check = await verify_package(package, Settings(channel="unstable"))

        self.assertFalse(check.ok)
        self.assertEqual(check.detail, "not available in this channel")

    async def test_verifies_a_batch_in_order(self) -> None:
        packages = [Package(attr="hello"), Package(attr="firefox")]

        async def fake_run(argv, *, timeout=0.0):
            if "hello" in argv[-1]:
                return CommandResult(returncode=0, stdout="hello-2.12.3\n")
            return CommandResult(returncode=1, stderr="error: attribute missing")

        with patch("loom.services.verify.nix.run", new=fake_run):
            checks = await verify_packages(packages, Settings(channel="unstable"))

        self.assertEqual([check.package.attr for check in checks], ["hello", "firefox"])
        self.assertEqual([check.ok for check in checks], [True, False])

    async def test_empty_batch(self) -> None:
        self.assertEqual(
            await verify_packages([], Settings(channel="unstable")),
            [],
        )


if __name__ == "__main__":
    unittest.main()
