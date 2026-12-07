"""Curated package catalog: popular picks and hand-picked collections."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from ..cache import JsonCache
from ..catalog import Catalog, load_catalog
from ..models import Collection, Package
from ..util import parse_iso, utcnow
from .search import SearchClient, SearchError


@dataclass(slots=True)
class CatalogResult:
    packages: list[Package] = field(default_factory=list)
    error: str = ""
    from_cache: bool = False
    fetched_at: str = ""


class CatalogService:
    """Loads curated metadata with a long-lived disk cache."""

    def __init__(
        self,
        search: SearchClient,
        cache: JsonCache,
        *,
        ttl_seconds: float = 24 * 3600,
    ) -> None:
        self.search = search
        self.cache = cache
        self.ttl_seconds = ttl_seconds
        self.catalog: Catalog = load_catalog()
        self._locks: dict[str, asyncio.Lock] = {}
        self._memory: dict[str, list[Package]] = {}

    @property
    def collections(self) -> tuple[Collection, ...]:
        return self.catalog.collections

    def collection(self, collection_id: str) -> Collection | None:
        for item in self.catalog.collections:
            if item.id == collection_id:
                return item
        return None

    async def popular(self, *, force: bool = False) -> CatalogResult:
        attrs = list(self.catalog.popular_attrs)
        result = await self._load(
            key=f"catalog-popular-{self.search.channel}",
            attrs=attrs,
            force=force,
        )
        # The curated order is intentional: it puts everyday applications
        # before toolchain packages. Repology counts remain available as a
        # popularity signal in package details.
        return result

    async def collection_packages(
        self,
        collection: Collection,
        *,
        force: bool = False,
    ) -> CatalogResult:
        result = await self._load(
            key=f"catalog-collection-{self.search.channel}-{collection.id}",
            attrs=list(collection.attrs),
            force=force,
        )
        if result.packages:
            order = {attr: index for index, attr in enumerate(collection.attrs)}
            result.packages.sort(key=lambda pkg: order.get(pkg.attr, 10_000))
        return result

    async def _load(self, *, key: str, attrs: list[str], force: bool) -> CatalogResult:
        memory_key = f"{key}-{self.search.channel}"
        if not force and memory_key in self._memory:
            return CatalogResult(packages=list(self._memory[memory_key]), from_cache=True)

        entry = self.cache.read(key)
        cache_age = entry.age_seconds if entry is not None else None
        stale_packages: list[Package] = []
        fetched_at = entry.saved_at if entry is not None else ""
        if entry is not None and isinstance(entry.value, dict):
            raw_packages = entry.value.get("packages", [])
            if isinstance(raw_packages, list):
                stale_packages = [
                    Package.from_dict(item) for item in raw_packages if isinstance(item, dict)
                ]
            if not force and cache_age is not None and cache_age <= self.ttl_seconds:
                self._memory[memory_key] = list(stale_packages)
                return CatalogResult(
                    packages=stale_packages,
                    from_cache=True,
                    fetched_at=fetched_at,
                )

        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            if memory_key in self._memory and not force:
                return CatalogResult(packages=list(self._memory[memory_key]), from_cache=True)
            try:
                found = await self.search.get_by_attrs(attrs)
            except SearchError as error:
                # Serve stale metadata rather than an empty catalog.
                return CatalogResult(
                    packages=stale_packages,
                    error=error.friendly,
                    from_cache=bool(stale_packages),
                    fetched_at=fetched_at,
                )

            packages = [found[attr] for attr in attrs if attr in found]
            payload = {
                "packages": [pkg.to_dict() for pkg in packages],
                "channel": self.search.channel,
                "requested": attrs,
            }
            self.cache.write(key, payload)
            self._memory[memory_key] = list(packages)
            return CatalogResult(
                packages=packages,
                fetched_at=utcnow().isoformat(timespec="seconds"),
                from_cache=False,
            )

    async def all_curated(self, *, force: bool = False) -> CatalogResult:
        attrs = list(self.catalog.all_curated_attrs)
        return await self._load(
            key=f"catalog-all-{self.search.channel}",
            attrs=attrs,
            force=force,
        )

    def cache_age_text(self) -> str:
        entry = self.cache.read(f"catalog-popular-{self.search.channel}")
        if entry is None:
            return "no cache"
        from ..util import relative_time

        return relative_time(entry.saved_at)

    @staticmethod
    def is_cache_fresh(entry_saved_at: str, ttl: float) -> bool:
        parsed = parse_iso(entry_saved_at)
        if parsed is None:
            return False
        return (utcnow() - parsed).total_seconds() <= ttl
