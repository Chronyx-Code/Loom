from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

import httpx

from loom.cache import JsonCache
from loom.services.search import (
    SearchAuthError,
    SearchClient,
    SearchOffline,
)


def hit(attr: str, version: str = "1.0") -> dict[str, Any]:
    return {
        "_source": {
            "type": "package",
            "package_attr_name": attr,
            "package_pname": attr,
            "package_pversion": version,
            "package_description": f"The {attr} package",
            "package_license_set": ["MIT"],
            "package_programs": [attr],
            "package_repology_repos": 10,
        }
    }


def handler_factory(seen: list[httpx.Request], *, fail_schema_53: bool = False):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if path.endswith("/_search"):
            body = json.loads(request.content or b"{}")
            if "latest-53-" in path and fail_schema_53:
                return httpx.Response(404, json={"error": {"reason": "no such index"}})
            if body.get("size") == 0:
                return httpx.Response(200, json={"hits": {"total": {"value": 0}, "hits": []}})
            if "terms" in json.dumps(body):
                return httpx.Response(
                    200,
                    json={
                        "hits": {
                            "total": {"value": 2},
                            "hits": [hit("firefox", "161.0"), hit("git", "2.56.1")],
                        }
                    },
                )
            return httpx.Response(
                200,
                json={
                    "took": 3,
                    "hits": {
                        "total": {"value": 2},
                        "hits": [hit("firefox", "161.0"), hit("firefox-esr", "140.0")],
                    },
                },
            )
        return httpx.Response(404)

    return handler


class SearchClientTests(unittest.TestCase):
    def test_search_and_cache(self) -> None:
        seen: list[httpx.Request] = []
        transport = httpx.MockTransport(handler_factory(seen))
        with tempfile.TemporaryDirectory() as tmp:
            cache = JsonCache(Path(tmp))

            async def run() -> None:
                client = SearchClient(
                    channel="unstable",
                    cache=cache,
                    transport=transport,
                )
                try:
                    result = await client.search("firef", limit=10)
                    self.assertEqual(result.total, 2)
                    self.assertEqual(result.packages[0].attr, "firefox")
                    self.assertEqual(result.channel, "unstable")
                    self.assertTrue(client.online)
                    before = len(seen)
                    await client.search("firef", limit=10)
                    self.assertEqual(len(seen), before)
                    found = await client.get_by_attrs(["firefox", "git"])
                    self.assertEqual(set(found), {"firefox", "git"})
                    self.assertEqual(cache.get("search-index-nixos-unstable")["index"], "latest-53-nixos-unstable")
                finally:
                    await client.close()

            asyncio.run(run())

    def test_index_fallback(self) -> None:
        seen: list[httpx.Request] = []
        transport = httpx.MockTransport(handler_factory(seen, fail_schema_53=True))
        with tempfile.TemporaryDirectory() as tmp:
            cache = JsonCache(Path(tmp))

            async def run() -> None:
                client = SearchClient(cache=cache, transport=transport)
                try:
                    result = await client.search("firefox")
                    self.assertEqual(result.packages[0].attr, "firefox")
                    self.assertEqual(cache.get("search-index-nixos-unstable")["index"], "latest-54-nixos-unstable")
                finally:
                    await client.close()

            asyncio.run(run())

    def test_offline_error(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("no internet", request=request)

        transport = httpx.MockTransport(handler)
        with tempfile.TemporaryDirectory() as tmp:
            async def run() -> None:
                client = SearchClient(cache=JsonCache(Path(tmp)), transport=transport)
                try:
                    with self.assertRaises(SearchOffline):
                        await client.search("firefox")
                    self.assertFalse(client.online)
                finally:
                    await client.close()

            asyncio.run(run())

    def test_auth_error(self) -> None:
        transport = httpx.MockTransport(lambda request: httpx.Response(401, json={"message": "no"}))
        with tempfile.TemporaryDirectory() as tmp:
            async def run() -> None:
                client = SearchClient(cache=JsonCache(Path(tmp)), transport=transport)
                try:
                    with self.assertRaises(SearchAuthError):
                        await client.search("firefox")
                finally:
                    await client.close()

            asyncio.run(run())

    def test_empty_query(self) -> None:
        async def run() -> None:
            client = SearchClient(transport=httpx.MockTransport(lambda request: httpx.Response(500)))
            try:
                result = await client.search("   ")
                self.assertEqual(result.packages, [])
            finally:
                await client.close()

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
