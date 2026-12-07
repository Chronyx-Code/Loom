"""A small persisted wishlist, used as a staging area for installs."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from ..models import Package


@dataclass
class Wishlist:
    path: Path
    packages: list[Package] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> Wishlist:
        items: list[Package] = []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("packages"), list):
                items = [
                    Package.from_dict(item)
                    for item in raw["packages"]
                    if isinstance(item, dict) and item.get("attr")
                ]
        except (OSError, ValueError):
            items = []
        return cls(path=path, packages=items)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "packages": [pkg.to_dict() for pkg in self.packages]}
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def __contains__(self, attr: str) -> bool:
        return any(pkg.attr == attr for pkg in self.packages)

    def toggle(self, package: Package, *, save: bool = True) -> bool:
        """Toggle a package; return True when it is now saved."""

        for index, existing in enumerate(self.packages):
            if existing.attr == package.attr:
                del self.packages[index]
                if save:
                    self.save()
                return False
        self.packages.append(package)
        self.packages.sort(key=lambda item: item.attr.lower())
        if save:
            self.save()
        return True

    def add_many(self, packages: list[Package], *, save: bool = True) -> int:
        """Add unseen packages to the queue in one write."""

        existing = {pkg.attr for pkg in self.packages}
        added = 0
        for package in packages:
            if package.attr in existing:
                continue
            existing.add(package.attr)
            self.packages.append(package)
            added += 1
        if added:
            self.packages.sort(key=lambda item: item.attr.lower())
            if save:
                self.save()
        return added

    def remove(self, attr: str, *, save: bool = True) -> bool:
        before = len(self.packages)
        self.packages = [pkg for pkg in self.packages if pkg.attr != attr]
        if len(self.packages) != before:
            if save:
                self.save()
            return True
        return False

    def clear(self) -> None:
        self.packages = []
        self.save()

    def __len__(self) -> int:
        return len(self.packages)
