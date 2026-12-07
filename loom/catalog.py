"""Curated collections bundled with loom."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

from .models import Collection, Package
from .util import utcnow


@dataclass(frozen=True, slots=True)
class Catalog:
    collections: tuple[Collection, ...]
    popular_attrs: tuple[str, ...]
    search_examples: tuple[str, ...]

    @property
    def all_curated_attrs(self) -> tuple[str, ...]:
        seen: dict[str, None] = {}
        for collection in self.collections:
            for attr in collection.attrs:
                seen.setdefault(attr, None)
        for attr in self.popular_attrs:
            seen.setdefault(attr, None)
        return tuple(seen)


@lru_cache(maxsize=1)
def load_catalog() -> Catalog:
    raw_text = resources.files("loom.data").joinpath("collections.json").read_text(encoding="utf-8")
    raw = json.loads(raw_text)
    collections = tuple(Collection.from_dict(item) for item in raw.get("collections", []))
    return Catalog(
        collections=collections,
        popular_attrs=tuple(str(item) for item in raw.get("popular", [])),
        search_examples=tuple(str(item) for item in raw.get("search_examples", [])),
    )


def collection_by_id(collection_id: str) -> Collection | None:
    for collection in load_catalog().collections:
        if collection.id == collection_id:
            return collection
    return None


def daily_pick(packages: list[Package]) -> Package | None:
    """Pick a deterministic package of the day from the curated set."""

    if not packages:
        return None
    ordered = sorted(packages, key=lambda item: item.attr)
    index = utcnow().date().toordinal() % len(ordered)
    return ordered[index]
