from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from loom.cache import JsonCache
from loom.config import Settings


class CacheTests(unittest.TestCase):
    def test_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = JsonCache(Path(tmp))
            cache.write("hello", {"answer": 42})
            self.assertEqual(cache.get("hello"), {"answer": 42})
            self.assertEqual(cache.stats()[0], 1)
            self.assertIsNotNone(cache.age("hello"))

    def test_ttl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = JsonCache(Path(tmp))
            cache.write("hello", "world")
            self.assertIsNone(cache.get("hello", ttl_seconds=0))
            self.assertIsNotNone(cache.get("hello", ttl_seconds=60))

    def test_corrupt_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            cache = JsonCache(path)
            (path / "broken.json").write_text("{not json", encoding="utf-8")
            self.assertIsNone(cache.get("broken"))
            cache.write("broken", "fixed")
            self.assertEqual(cache.get("broken"), "fixed")

    def test_clear(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = JsonCache(Path(tmp))
            cache.write("one", 1)
            cache.write("two", 2)
            removed = cache.clear()
            self.assertGreaterEqual(removed, 2)
            self.assertEqual(cache.stats()[0], 0)

    def test_key_sanitizing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = JsonCache(Path(tmp))
            cache.write("a/b c", "value")
            self.assertEqual(cache.get("a/b c"), "value")
            files = list(Path(tmp).glob("*.json"))
            self.assertEqual(len(files), 1)


class SettingsTests(unittest.TestCase):
    def test_defaults(self) -> None:
        settings = Settings(channel="unstable")
        self.assertEqual(settings.channel, "unstable")
        self.assertEqual(settings.new_scan_budget, 12)
        self.assertIn("nixos-unstable", settings.install_ref())

    def test_load_ignores_unknown_and_clamps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "channel": "bogus",
                        "new_scan_budget": 999,
                        "cache_ttl_minutes": -5,
                        "mystery": True,
                    }
                ),
                encoding="utf-8",
            )
            settings = Settings.load(path)
            self.assertIn(settings.channel, ("unstable", "26.11", "26.05"))
            self.assertEqual(settings.new_scan_budget, 50)
            self.assertEqual(settings.cache_ttl_minutes, 5)

    def test_save_and_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            settings = Settings(channel="26.11", reduce_motion=True)
            settings.save(path)
            loaded = Settings.load(path, channel_override="unstable")
            self.assertEqual(loaded.channel, "unstable")
            self.assertTrue(loaded.reduce_motion)


if __name__ == "__main__":
    unittest.main()
