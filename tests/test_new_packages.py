from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

import httpx

from loom.config import Settings
from loom.services.new_packages import NewPackagesService

PACKAGE_PATCH = """
+{
+  lib,
+  stdenv,
+  fetchurl,
+}:
+stdenv.mkDerivation (finalAttrs: {
+  pname = "weave";
+  version = "1.2.3";
+  src = fetchurl {
+    url = "https://example.com/weave-${finalAttrs.version}.tar.gz";
+  };
+  meta = {
+    description = "A tiny weaving tool";
+    homepage = "https://example.com/weave";
+    license = lib.licenses.mit;
+    platforms = [ "x86_64-linux" "aarch64-linux" ];
+  };
+})
+"""


def github_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/search/commits":
        return httpx.Response(
            200,
            headers={
                "x-ratelimit-remaining": "9",
                "x-ratelimit-resource": "search",
                "x-ratelimit-reset": "1893456000",
            },
            json={
                "items": [
                    {
                        "sha": "abc123",
                        "html_url": "https://github.com/NixOS/nixpkgs/commit/abc123",
                        "commit": {
                            "message": "weave: init at 1.2.3 (#42)",
                            "committer": {"date": "2026-12-01T00:00:00Z"},
                        },
                    },
                    {
                        "sha": "skipdot",
                        "html_url": "https://example.com",
                        "commit": {
                            "message": "pythonPackages.foo: init at 1.0",
                            "committer": {"date": "2026-12-01T00:00:00Z"},
                        },
                    },
                ]
            },
        )
    if request.url.path.endswith("/commits/abc123"):
        return httpx.Response(
            200,
            headers={"x-ratelimit-remaining": "50", "x-ratelimit-resource": "core"},
            json={
                "sha": "abc123",
                "html_url": "https://github.com/NixOS/nixpkgs/commit/abc123",
                "commit": {"committer": {"date": "2026-12-01T00:00:00Z"}},
                "files": [
                    {
                        "filename": "pkgs/by-name/we/weave/package.nix",
                        "status": "added",
                        "patch": PACKAGE_PATCH,
                    }
                ],
            },
        )
    return httpx.Response(404, json={})


class NewPackagesTests(unittest.TestCase):
    def test_scan_and_persist(self) -> None:
        transport = httpx.MockTransport(github_handler)
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "new.json"
            settings = Settings(channel="unstable", new_scan_days=30)

            async def run() -> None:
                service = NewPackagesService(
                    state_path,
                    settings=settings,
                    client=httpx.AsyncClient(transport=transport),
                )
                try:
                    report = await service.refresh(force=True, inspect_limit=5)
                    self.assertEqual(report.error, "")
                    self.assertGreaterEqual(report.added, 1)
                    self.assertEqual(len(service.packages), 1)
                    package = service.packages[0]
                    self.assertEqual(package.attr, "weave")
                    self.assertEqual(package.version, "1.2.3")
                    self.assertEqual(package.description, "A tiny weaving tool")
                    self.assertEqual(package.homepage, ("https://example.com/weave",))
                    self.assertFalse(package.seen)
                    self.assertEqual(service.unseen_count, 1)
                    self.assertEqual(service.mark_seen_one("weave"), True)
                    self.assertEqual(service.unseen_count, 0)
                    self.assertTrue(state_path.exists())
                finally:
                    await service.close()

                # A fresh service should load the persisted state and not
                # duplicate the already-inspected commit.
                service2 = NewPackagesService(
                    state_path,
                    settings=settings,
                    client=httpx.AsyncClient(transport=transport),
                )
                try:
                    self.assertEqual(len(service2.packages), 1)
                    report2 = await service2.refresh(force=True, inspect_limit=5)
                    self.assertEqual(report2.added, 0)
                    self.assertEqual(len(service2.packages), 1)
                finally:
                    await service2.close()

            asyncio.run(run())

    def test_search_rate_limit_keeps_cache(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                403,
                headers={
                    "x-ratelimit-remaining": "0",
                    "x-ratelimit-reset": "1893456000",
                },
                json={"message": "API rate limit exceeded"},
            )

        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(channel="unstable")

            async def run() -> None:
                service = NewPackagesService(
                    Path(tmp) / "new.json",
                    settings=settings,
                    client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
                )
                try:
                    report = await service.refresh(force=True)
                    self.assertIn("rate limit", report.error.lower())
                    self.assertEqual(report.packages, [])
                finally:
                    await service.close()

            asyncio.run(run())

    def test_demo_new_packages(self) -> None:
        from loom.demo import DemoNewPackages

        async def run() -> None:
            demo = DemoNewPackages()
            self.assertGreater(demo.unseen_count, 0)
            report = await demo.refresh(force=True)
            self.assertGreaterEqual(report.added, 1)
            self.assertTrue(any(pkg.attr == "loomctl" for pkg in demo.packages))

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
