from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from loom.models import Package
from loom.services.history import ActivityLog
from loom.services.wishlist import Wishlist


class ActivityLogTests(unittest.TestCase):
    def test_records_and_reads_recent_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = ActivityLog(Path(tmp) / "activity.jsonl")
            log.record("install", "Installed hello")
            log.record("profile", "Downloaded a loom profile")
            recent = log.recent(1)
            self.assertEqual(len(recent), 1)
            self.assertEqual(recent[0].title, "Downloaded a loom profile")
            self.assertTrue(log.path.exists())

    def test_demo_is_in_memory_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "activity.jsonl"
            log = ActivityLog(path, demo=True)
            log.record("install", "Demo install")
            self.assertEqual(log.recent(1)[0].title, "Demo install")
            self.assertFalse(path.exists())


class WishlistSaveTests(unittest.TestCase):
    def test_save_false_keeps_memory_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wishlist.json"
            wishlist = Wishlist(path=path)
            self.assertEqual(
                wishlist.add_many([Package(attr="firefox")], save=False),
                1,
            )
            self.assertTrue(wishlist.remove("firefox", save=False))
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
