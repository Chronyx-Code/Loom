from __future__ import annotations

import unittest

from loom.models import NewPackage, Package
from loom.services.new_packages import _parse_init_message, _parse_package_nix
from loom.services.nix import parse_size_text, version_from_store
from loom.util import (
    clean_attr,
    human_size,
    platform_summary,
    relative_time,
    shorten,
    store_basename,
    valid_attr,
)


class UtilTests(unittest.TestCase):
    def test_human_size(self) -> None:
        self.assertEqual(human_size(0), "0 B")
        self.assertEqual(human_size(1024), "1.00 KiB")
        self.assertEqual(human_size(1024 * 1024 * 1.5), "1.50 MiB")
        self.assertEqual(human_size(9_800_000_000), "9.13 GiB")

    def test_shorten(self) -> None:
        self.assertEqual(shorten("hello world", 20), "hello world")
        self.assertEqual(shorten("hello world", 8), "hello w…")
        self.assertEqual(shorten("a\n b", 10), "a b")

    def test_relative_time(self) -> None:
        self.assertEqual(relative_time(None), "never")
        self.assertEqual(relative_time("not-a-date"), "unknown")

    def test_attr_helpers(self) -> None:
        self.assertTrue(valid_attr("python3Packages.requests"))
        self.assertFalse(valid_attr("-evil"))
        self.assertFalse(valid_attr("firefox; rm -rf /"))
        self.assertEqual(clean_attr("legacyPackages.x86_64-linux.hello"), "hello")
        self.assertEqual(clean_attr("packages.aarch64-darwin.firefox"), "firefox")

    def test_store_helpers(self) -> None:
        path = "/nix/store/00000000000000000000000000000000-hello-2.12.3"
        self.assertEqual(store_basename(path), "hello-2.12.3")
        self.assertEqual(version_from_store(path, "hello"), "2.12.3")
        self.assertEqual(version_from_store("/nix/store/x-firefox-161.0", "firefox"), "161.0")
        self.assertIsNone(parse_size_text("no size here"))
        self.assertEqual(parse_size_text("9.8 GiB"), 10_522_669_875)

    def test_platform_summary(self) -> None:
        self.assertEqual(platform_summary(("x86_64-linux", "aarch64-linux")), "Linux")
        self.assertEqual(platform_summary(("x86_64-linux", "aarch64-darwin")), "Linux + macOS")
        self.assertEqual(platform_summary(()), "—")


class ModelTests(unittest.TestCase):
    def test_package_from_hit(self) -> None:
        hit = {
            "_source": {
                "package_attr_name": "firefox",
                "package_pname": "firefox",
                "package_pversion": "161.0",
                "package_description": "Web browser",
                "package_homepage": ["https://mozilla.org"],
                "package_license_set": ["MPL-2.0"],
                "package_platforms": ["x86_64-linux"],
                "package_maintainers": [{"github": "alice"}],
                "package_programs": ["firefox"],
                "package_repology_repos": 149,
                "package_position": "pkgs/applications/firefox:1",
            }
        }
        package = Package.from_hit(hit, "unstable")
        self.assertEqual(package.attr, "firefox")
        self.assertEqual(package.version, "161.0")
        self.assertEqual(package.license_label, "MPL-2.0")
        self.assertEqual(package.popularity, 149)
        self.assertFalse(package.is_library_like)
        self.assertEqual(package.to_dict()["attr"], "firefox")

    def test_new_package_adapter(self) -> None:
        new = NewPackage(attr="hello", version="2.12.3", description="A program")
        package = new.to_package()
        self.assertEqual(package.attr, "hello")
        self.assertEqual(package.description, "A program")


class NewPackageParsingTests(unittest.TestCase):
    def test_init_message(self) -> None:
        self.assertEqual(_parse_init_message("hello: init at 2.12.3"), ("hello", "2.12.3"))
        self.assertEqual(_parse_init_message("hello: init"), ("hello", ""))
        self.assertEqual(
            _parse_init_message("jagex-launcher: init at 0.1.8 (#547255)"),
            ("jagex-launcher", "0.1.8"),
        )
        self.assertIsNone(_parse_init_message("hello: 2.0 -> 2.1"))
        self.assertIsNone(_parse_init_message("python311Packages.foo: init at 1.0"))

    def test_parse_package_nix(self) -> None:
        patch = """
{
  lib,
  stdenv,
  fetchurl,
}:
stdenv.mkDerivation (finalAttrs: {
  pname = "weave";
  version = "1.2.3";
  meta = {
    description = "A tiny weaving tool";
    homepage = "https://example.com/weave";
    license = lib.licenses.mit;
    platforms = [ "x86_64-linux" "aarch64-linux" ];
  };
})
"""
        result = _parse_package_nix(patch, "weave")
        self.assertEqual(result["version"], "1.2.3")
        self.assertEqual(result["description"], "A tiny weaving tool")
        self.assertEqual(result["licenses"], ["mit"])
        self.assertEqual(result["homepage"], ["https://example.com/weave"])
        self.assertEqual(result["platforms"], ["aarch64-linux", "x86_64-linux"])


if __name__ == "__main__":
    unittest.main()
