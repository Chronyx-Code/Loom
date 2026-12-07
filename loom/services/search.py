"""Client for the public search.nixos.org package index.

The NixOS website talks to an Elasticsearch-backed endpoint with credentials
that are embedded in its public JavaScript. loom uses the same, publicly
visible endpoint so search results match what users see on search.nixos.org.
The endpoint can be overridden with environment variables if it changes.

This module is intentionally resilient: index schema versions change over
time, so the index is discovered by probing and then cached.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections import OrderedDict
from collections.abc import Iterable
from typing import Any

import httpx

from ..cache import JsonCache
from ..config import CHANNELS, DEFAULT_CHANNEL, Channel
from ..models import Package, SearchResult
from ..util import utcnow

SEARCH_URL = os.environ.get("LOOM_SEARCH_URL", "https://search.nixos.org/backend").rstrip("/")
# These are the credentials the public search.nixos.org frontend ships with.
SEARCH_USERNAME = os.environ.get("LOOM_SEARCH_USERNAME", "aWVSALXpZv")
SEARCH_PASSWORD = os.environ.get("LOOM_SEARCH_PASSWORD", "X8gPHnzL52wFEekuxsfQ9cSh")
USER_AGENT = "loom/0.1.0 (terminal package browser; +https://github.com/loom/loom)"

DEFAULT_SCHEMA = 53
SCHEMA_PROBES = [DEFAULT_SCHEMA] + list(range(54, 61)) + list(range(52, 44, -1))
SOURCE_FIELDS = [
    "type",
    "package_attr_name",
    "package_pname",
    "package_pversion",
    "package_description",
    "package_homepage",
    "package_license_set",
    "package_maintainers",
    "package_programs",
    "package_platforms",
    "package_position",
    "package_repology_repos",
    "package_dep_count",
]
RESULT_CACHE_TTL = 600.0
RESULT_CACHE_SIZE = 64
INDEX_CACHE_TTL = 12 * 3600.0


class SearchError(Exception):
    """Base error for package search."""

    friendly = "Package search is unavailable."


class SearchOffline(SearchError):
    friendly = "Could not reach search.nixos.org. Check your connection."


class SearchAuthError(SearchError):
    friendly = "The nixpkgs search endpoint rejected its credentials. The upstream API may have changed."


class IndexNotFound(SearchError):
    friendly = "The nixpkgs search index could not be found. It may be rebuilding."


class SearchRateLimited(SearchError):
    friendly = "The nixpkgs search endpoint is rate limiting requests. Try again in a minute."


class SearchClient:
    """Async, cached nixpkgs search client."""

    def __init__(
        self,
        *,
        channel: str = DEFAULT_CHANNEL,
        cache: JsonCache | None = None,
        client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 15.0,
        base_url: str = SEARCH_URL,
        username: str = SEARCH_USERNAME,
        password: str = SEARCH_PASSWORD,
    ) -> None:
        self.channel = channel if channel in CHANNELS else DEFAULT_CHANNEL
        self.cache = cache
        self.base_url = base_url.rstrip("/")
        self._index: str | None = None
        self._index_lock = asyncio.Lock()
        self._result_cache: OrderedDict[tuple[Any, ...], tuple[float, SearchResult]] = OrderedDict()
        self._last_error: str = ""
        self._online: bool | None = None
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            auth=(username, password),
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Origin": "https://search.nixos.org",
                "Referer": "https://search.nixos.org/packages",
            },
            timeout=timeout,
            transport=transport,
        )

    @property
    def channel_info(self) -> Channel:
        return CHANNELS[self.channel]

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def online(self) -> bool | None:
        return self._online

    async def __aenter__(self) -> SearchClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def set_channel(self, channel: str) -> None:
        if channel not in CHANNELS:
            raise ValueError(f"Unknown channel: {channel}")
        if channel != self.channel:
            self.channel = channel
            self._index = None
            self._result_cache.clear()

    async def search(
        self,
        query: str,
        *,
        limit: int = 50,
        sort: str = "relevance",
    ) -> SearchResult:
        query = " ".join((query or "").split())[:200]
        limit = max(1, min(int(limit), 100))
        if not query:
            return SearchResult(channel=self.channel, query="")

        cache_key = (self.channel, query, limit, sort)
        cached = self._result_cache.get(cache_key)
        if cached and time.monotonic() - cached[0] <= RESULT_CACHE_TTL:
            self._result_cache.move_to_end(cache_key)
            return cached[1]

        body: dict[str, Any] = {
            "from": 0,
            "size": limit,
            "query": {
                "bool": {
                    "filter": [{"term": {"type": "package"}}],
                    "should": [
                        {"term": {"package_attr_name": {"value": query, "boost": 80}}},
                        {
                            "match_phrase_prefix": {
                                "package_attr_name.edge": {"query": query, "boost": 30}
                            }
                        },
                        {
                            "match_phrase_prefix": {
                                "package_pname.edge": {"query": query, "boost": 15}
                            }
                        },
                        {
                            "multi_match": {
                                "query": query,
                                "fields": [
                                    "package_attr_name.edge^8",
                                    "package_pname.edge^5",
                                    "package_description^2",
                                    "package_programs^4",
                                ],
                                "fuzziness": "AUTO",
                                "prefix_length": 2,
                            }
                        },
                    ],
                    "minimum_should_match": 1,
                }
            },
            "_source": SOURCE_FIELDS,
        }
        if sort == "name":
            body["sort"] = [{"package_attr_name": "asc"}]
        else:
            body["sort"] = ["_score"]

        data = await self._post_search(body)
        hits = data.get("hits", {})
        total_info = hits.get("total", {})
        total = int(total_info.get("value", 0)) if isinstance(total_info, dict) else int(total_info or 0)

        packages: list[Package] = []
        seen: set[str] = set()
        for hit in hits.get("hits", []):
            package = Package.from_hit(hit, channel=self.channel)
            if not package.attr or package.attr in seen:
                continue
            seen.add(package.attr)
            packages.append(package)

        if sort == "popularity":
            packages.sort(key=lambda item: (item.popularity, item.attr.lower()), reverse=True)

        result = SearchResult(
            packages=packages,
            total=total,
            channel=self.channel,
            query=query,
            took_ms=int(data.get("took", 0) or 0),
        )
        self._result_cache[cache_key] = (time.monotonic(), result)
        while len(self._result_cache) > RESULT_CACHE_SIZE:
            self._result_cache.popitem(last=False)
        return result

    async def get_by_attrs(
        self,
        attrs: Iterable[str],
        *,
        chunk_size: int = 100,
    ) -> dict[str, Package]:
        """Look up exact package attributes in as few requests as possible."""

        wanted: list[str] = []
        seen: set[str] = set()
        for attr in attrs:
            cleaned = str(attr).strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                wanted.append(cleaned)
        if not wanted:
            return {}

        found: dict[str, Package] = {}
        for start in range(0, len(wanted), chunk_size):
            chunk = wanted[start : start + chunk_size]
            body = {
                "size": min(len(chunk) * 2, 250),
                "query": {
                    "bool": {
                        "filter": [
                            {"term": {"type": "package"}},
                            {"terms": {"package_attr_name": chunk}},
                        ]
                    }
                },
                "_source": SOURCE_FIELDS,
            }
            data = await self._post_search(body)
            for hit in data.get("hits", {}).get("hits", []):
                package = Package.from_hit(hit, channel=self.channel)
                if package.attr in seen:
                    found[package.attr] = package
        return found

    async def _post_search(self, body: dict[str, Any]) -> dict[str, Any]:
        index = await self._ensure_index()
        try:
            return await self._post(index, body)
        except IndexNotFound:
            # The index can rotate underneath us; rediscover once.
            self._index = None
            index = await self._ensure_index(force=True)
            return await self._post(index, body)

    async def _ensure_index(self, force: bool = False) -> str:
        async with self._index_lock:
            if self._index and not force:
                return self._index
            if not force:
                cached = self._cached_index()
                if cached:
                    self._index = cached
                    return cached

            last_error: SearchError | None = None
            for schema in SCHEMA_PROBES:
                candidate = f"latest-{schema}-{self.channel_info.index_suffix}"
                try:
                    await self._post(candidate, {"size": 0, "query": {"term": {"type": "package"}}})
                except IndexNotFound:
                    continue
                except SearchError as error:
                    last_error = error
                    break
                self._index = candidate
                self._store_index(candidate)
                return candidate
            if last_error is not None:
                raise last_error
            raise IndexNotFound(
                "The nixpkgs search index could not be found. "
                "The upstream search service may be rebuilding."
            )

    def _cached_index(self) -> str | None:
        if self.cache is None:
            return None
        value = self.cache.get(f"search-index-{self.channel_info.index_suffix}", INDEX_CACHE_TTL)
        if isinstance(value, dict) and isinstance(value.get("index"), str):
            return value["index"]
        return None

    def _store_index(self, index: str) -> None:
        if self.cache is not None:
            self.cache.write(f"search-index-{self.channel_info.index_suffix}", {"index": index})

    async def _post(self, index: str, body: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}/{index}/_search?request_cache=true"
        try:
            response = await self._client.post(url, json=body)
        except (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError) as error:
            self._online = False
            self._last_error = SearchOffline.friendly
            raise SearchOffline(SearchOffline.friendly) from error
        except httpx.HTTPError as error:
            self._online = False
            self._last_error = f"Search request failed: {error}"
            raise SearchOffline(f"Search request failed: {error}") from error

        if response.status_code == 404:
            raise IndexNotFound("Index not found")
        if response.status_code in (401, 403):
            self._online = False
            self._last_error = SearchAuthError.friendly
            raise SearchAuthError(SearchAuthError.friendly)
        if response.status_code == 429:
            self._online = True
            self._last_error = SearchRateLimited.friendly
            raise SearchRateLimited(SearchRateLimited.friendly)
        if response.status_code >= 400:
            self._online = True
            message = _error_detail(response)
            self._last_error = message
            raise SearchError(message)
        try:
            data = response.json()
        except ValueError as error:
            self._online = True
            self._last_error = "Search returned an invalid response."
            raise SearchError("Search returned an invalid response.") from error
        if not isinstance(data, dict):
            self._online = True
            self._last_error = "Search returned an unexpected response."
            raise SearchError("Search returned an unexpected response.")
        self._online = True
        self._last_error = ""
        return data

    def describe_cache_age(self) -> str:
        return utcnow().isoformat()


def _error_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
        root = payload.get("error", {})
        if isinstance(root, dict):
            reason = root.get("reason")
            if reason:
                return str(reason)
    except ValueError:
        pass
    text = (response.text or "").strip().replace("\n", " ")
    return f"Search failed ({response.status_code})" + (f": {text[:180]}" if text else "")
