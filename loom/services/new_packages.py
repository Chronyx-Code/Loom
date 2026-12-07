"""Discover packages newly introduced to nixpkgs.

GitHub's commit search finds ``<pkg>: init at <version>`` commits. For each
candidate the commit detail is inspected; only commits that add a
``pkgs/by-name/<shard>/<name>/package.nix`` file are kept. The added patch
contains the package metadata, which is useful while the search index catches
up. Results and inspected commits are cached so a daily refresh stays well
within GitHub's unauthenticated rate limits.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from ..config import Settings
from ..models import NewPackage
from ..util import iso_now, parse_iso, utcnow
from .search import SearchClient, SearchError

GITHUB_API = os.environ.get("LOOM_GITHUB_API", "https://api.github.com").rstrip("/")
GITHUB_REPO = "NixOS/nixpkgs"
USER_AGENT = "loom/0.1.0 (+https://github.com/loom/loom)"
INIT_RE = re.compile(
    r"^\s*([A-Za-z0-9_][A-Za-z0-9_.+-]*):\s*init(?:\s+(?:at\s+)?([^\s(]+))?",
    re.IGNORECASE,
)
BY_NAME_RE = re.compile(r"^pkgs/by-name/[^/]+/([^/]+)/package\.nix$")
STATE_VERSION = 2


@dataclass(slots=True)
class NewScanReport:
    packages: list[NewPackage] = field(default_factory=list)
    added: int = 0
    inspected: int = 0
    pending: int = 0
    error: str = ""
    last_search_at: str = ""
    rate_reset: str = ""
    search_remaining: int | None = None
    core_remaining: int | None = None


@dataclass
class _State:
    version: int = STATE_VERSION
    last_search_at: str = ""
    last_inspect_at: str = ""
    packages: list[dict[str, Any]] = field(default_factory=list)
    inspected: list[str] = field(default_factory=list)
    pending: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""
    rate_reset: str = ""
    search_remaining: int | None = None
    core_remaining: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "last_search_at": self.last_search_at,
            "last_inspect_at": self.last_inspect_at,
            "packages": self.packages,
            "inspected": self.inspected[-600:],
            "pending": self.pending,
            "error": self.error,
            "rate_reset": self.rate_reset,
            "search_remaining": self.search_remaining,
            "core_remaining": self.core_remaining,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> _State:
        if raw.get("version") != STATE_VERSION:
            return cls()
        state = cls(
            last_search_at=str(raw.get("last_search_at") or ""),
            last_inspect_at=str(raw.get("last_inspect_at") or ""),
            inspected=[str(item) for item in raw.get("inspected") or [] if item],
            pending=[item for item in raw.get("pending") or [] if isinstance(item, dict)],
            error=str(raw.get("error") or ""),
            rate_reset=str(raw.get("rate_reset") or ""),
            search_remaining=_int_or_none(raw.get("search_remaining")),
            core_remaining=_int_or_none(raw.get("core_remaining")),
        )
        state.packages = [
            item for item in raw.get("packages") or [] if isinstance(item, dict) and item.get("attr")
        ]
        return state


class NewPackagesService:
    """Finds and caches new nixpkgs packages from GitHub."""

    def __init__(
        self,
        state_path: Path,
        *,
        settings: Settings,
        search: SearchClient | None = None,
        client: httpx.AsyncClient | None = None,
        token: str | None = None,
        scan_days: int | None = None,
        budget: int | None = None,
        scan_hours: int | None = None,
    ) -> None:
        self.state_path = state_path
        self.settings = settings
        self.search = search
        self.scan_days = scan_days or settings.new_scan_days
        self.budget = budget or settings.new_scan_budget
        self.scan_hours = scan_hours or settings.new_scan_hours
        self.token = token or os.environ.get("LOOM_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN")
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=20.0,
            headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
        )
        self._lock = asyncio.Lock()
        self._state = self._load()

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    @property
    def packages(self) -> list[NewPackage]:
        values = [NewPackage.from_dict(item) for item in self._state.packages]
        values.sort(key=lambda item: item.added_at, reverse=True)
        return values

    @property
    def unseen_count(self) -> int:
        return sum(1 for item in self.packages if not item.seen)

    @property
    def last_error(self) -> str:
        return self._state.error

    @property
    def last_search_at(self) -> str:
        return self._state.last_search_at

    @property
    def rate_reset(self) -> str:
        return self._state.rate_reset

    @property
    def pending_count(self) -> int:
        return len(self._state.pending)

    @property
    def search_remaining(self) -> int | None:
        return self._state.search_remaining

    @property
    def core_remaining(self) -> int | None:
        return self._state.core_remaining

    async def refresh(
        self,
        *,
        force: bool = False,
        inspect_limit: int | None = None,
    ) -> NewScanReport:
        """Refresh candidates and inspect up to ``inspect_limit`` commits."""

        async with self._lock:
            error = ""
            if force or self._should_search():
                error = await self._search_commits()
            added, inspect_error = await self._inspect_pending(
                max(1, min(inspect_limit or self.budget, 50))
            )
            error = error or inspect_error
            await self._enrich()
            self._state.error = error
            self._state.last_inspect_at = iso_now()
            self._save()
            return NewScanReport(
                packages=self.packages,
                added=added,
                inspected=len(self._state.inspected),
                pending=len(self._state.pending),
                error=error,
                last_search_at=self._state.last_search_at,
                rate_reset=self._state.rate_reset,
                search_remaining=self._state.search_remaining,
                core_remaining=self._state.core_remaining,
            )

    def mark_seen(self, attrs: list[str] | None = None) -> int:
        wanted = set(attrs) if attrs is not None else None
        changed = 0
        for item in self._state.packages:
            if wanted is not None and item.get("attr") not in wanted:
                continue
            if not item.get("seen"):
                item["seen"] = True
                changed += 1
        if changed:
            self._save()
        return changed

    def mark_seen_one(self, attr: str) -> bool:
        for item in self._state.packages:
            if item.get("attr") == attr and not item.get("seen"):
                item["seen"] = True
                self._save()
                return True
        return False

    def mark_all_seen(self) -> int:
        return self.mark_seen(None)

    def _should_search(self) -> bool:
        if not self._state.last_search_at:
            return True
        parsed = parse_iso(self._state.last_search_at)
        if parsed is None:
            return True
        return (utcnow() - parsed) >= timedelta(hours=self.scan_hours)

    async def _search_commits(self) -> str:
        now = utcnow()
        since = now - timedelta(days=self.scan_days)
        last = parse_iso(self._state.last_search_at)
        if last is not None:
            # Re-scan with overlap so commits merged just before the previous
            # scan are not missed if the search index was lagging.
            overlap = last - timedelta(days=1)
            if overlap > since:
                since = overlap
        query = (
            f'repo:{GITHUB_REPO} "init at" '
            f"committer-date:>={since.strftime('%Y-%m-%dT%H:%M:%SZ')}"
        )
        url = f"{GITHUB_API}/search/commits"
        params = {
            "q": query,
            "sort": "committer-date",
            "order": "desc",
            "per_page": 100,
        }
        try:
            response = await self._client.get(url, params=params, headers=self._headers(use_token=True))
        except (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError) as error:
            self._state.rate_reset = ""
            return f"Could not reach GitHub: {error}. Showing cached packages."

        self._capture_rate_headers(response)
        if response.status_code == 401 and self.token:
            # A bad token should not disable the whole feature.
            try:
                response = await self._client.get(url, params=params, headers=self._headers(use_token=False))
            except httpx.HTTPError as error:
                return f"GitHub request failed: {error}"
            self._capture_rate_headers(response)

        if response.status_code in (403, 429):
            reset = _rate_reset_from_headers(response)
            self._state.rate_reset = reset
            return (
                "GitHub's search rate limit was reached. "
                + (f"Try again after {reset}." if reset else "Try again in a minute.")
            )
        if response.status_code == 401:
            return "GitHub rejected the API token. Set a valid GITHUB_TOKEN or unset it."
        if response.status_code >= 400:
            return f"GitHub commit search failed ({response.status_code}). Showing cached packages."

        try:
            payload = response.json()
        except ValueError:
            return "GitHub returned an unreadable response. Showing cached packages."
        items = payload.get("items")
        if not isinstance(items, list):
            return "GitHub returned an unexpected response. Showing cached packages."

        existing_pending = {str(item.get("sha")) for item in self._state.pending}
        existing_known = set(self._state.inspected)
        candidates: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            sha = str(item.get("sha") or "")
            commit = item.get("commit") or {}
            message = str(commit.get("message") or "")
            parsed = _parse_init_message(message)
            if not parsed or not sha or sha in existing_pending or sha in existing_known:
                continue
            attr, version = parsed
            # Package-set inits (pythonPackages.foo) are noisy and are not
            # top-level packages users install by name.
            if "." in attr:
                continue
            candidates.append(
                {
                    "sha": sha,
                    "attr": attr,
                    "version": version,
                    "added_at": str((commit.get("committer") or {}).get("date") or ""),
                    "url": str(item.get("html_url") or f"https://github.com/{GITHUB_REPO}/commit/{sha}"),
                    "message": message.splitlines()[0] if message else "",
                }
            )
        merged = self._state.pending + candidates
        merged.sort(key=lambda item: str(item.get("added_at") or ""), reverse=True)
        self._state.pending = merged[:120]
        self._state.last_search_at = iso_now()
        self._state.error = ""
        self._save()
        return ""

    async def _inspect_pending(self, limit: int) -> tuple[int, str]:
        if not self._state.pending:
            return 0, ""
        added = 0
        error = ""
        remaining = list(self._state.pending)
        processed = 0
        for candidate in list(remaining):
            if processed >= limit:
                break
            sha = str(candidate.get("sha") or "")
            if not sha:
                remaining.remove(candidate)
                continue
            try:
                response = await self._client.get(
                    f"{GITHUB_API}/repos/{GITHUB_REPO}/commits/{sha}",
                    headers=self._headers(use_token=True),
                )
            except (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError) as exc:
                error = f"Could not inspect new packages: {exc}"
                break
            self._capture_rate_headers(response)
            if response.status_code in (403, 429):
                reset = _rate_reset_from_headers(response)
                self._state.rate_reset = reset
                error = (
                    "GitHub's API rate limit was reached while checking commits. "
                    + (f"Try again after {reset}." if reset else "Try again later.")
                )
                break
            if response.status_code == 401:
                error = "GitHub rejected the API token while checking commits."
                break
            processed += 1
            if response.status_code == 404:
                self._mark_inspected(sha)
                remaining.remove(candidate)
                continue
            if response.status_code >= 400:
                error = f"GitHub returned {response.status_code} while checking a commit."
                break
            try:
                detail = response.json()
            except ValueError:
                error = "GitHub returned an unreadable commit."
                self._mark_inspected(sha)
                remaining.remove(candidate)
                continue

            found_any = False
            for item in detail.get("files") or []:
                if not isinstance(item, dict):
                    continue
                filename = str(item.get("filename") or "")
                if item.get("status") != "added":
                    continue
                match = BY_NAME_RE.match(filename)
                if not match:
                    continue
                attr = match.group(1)
                text = _added_patch_text(str(item.get("patch") or ""))
                metadata = _parse_package_nix(text, attr, candidate.get("version", ""))
                existing = self._find_package(attr)
                added_at = str((detail.get("commit", {}).get("committer") or {}).get("date") or candidate.get("added_at") or "")
                new_package = NewPackage(
                    attr=attr,
                    version=metadata.get("version") or str(candidate.get("version") or ""),
                    description=metadata.get("description") or "Newly added to nixpkgs.",
                    added_at=added_at,
                    commit=sha,
                    url=str(detail.get("html_url") or candidate.get("url") or ""),
                    homepage=tuple(metadata.get("homepage") or ()),
                    licenses=tuple(metadata.get("licenses") or ()),
                    platforms=tuple(metadata.get("platforms") or ()),
                    channel="unstable",
                    seen=bool(existing.get("seen")) if existing else False,
                    source="github",
                )
                if existing:
                    # Keep user's seen state and fill in any newly available data.
                    new_package.seen = bool(existing.get("seen"))
                    self._replace_package(new_package)
                else:
                    added += 1
                    self._state.packages.insert(0, new_package.to_dict())
                found_any = True
            if not found_any:
                # Not a by-name package init (or a package-set change).
                pass
            self._mark_inspected(sha)
            remaining.remove(candidate)
            # Be polite to the API.
            await asyncio.sleep(0.08)

        self._state.pending = remaining
        self._state.packages = self._state.packages[:250]
        self._save()
        return added, error

    async def _enrich(self) -> None:
        if self.search is None or not self._state.packages:
            return
        attrs = [str(item.get("attr")) for item in self._state.packages if item.get("attr")]
        if not attrs:
            return
        try:
            found = await self.search.get_by_attrs(attrs)
        except SearchError:
            return
        if not found:
            return
        changed = False
        for item in self._state.packages:
            package = found.get(str(item.get("attr")))
            if package is None:
                continue
            updates = {
                "description": package.description,
                "version": package.version,
                "homepage": list(package.homepage),
                "licenses": list(package.licenses),
                "platforms": list(package.platforms),
                "popularity": package.popularity,
            }
            for key, value in updates.items():
                if value and not item.get(key):
                    item[key] = value
                    changed = True
            if package.popularity and int(item.get("popularity") or 0) != package.popularity:
                item["popularity"] = package.popularity
                changed = True
        if changed:
            self._save()

    def _headers(self, *, use_token: bool) -> dict[str, str]:
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if use_token and self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _capture_rate_headers(self, response: httpx.Response) -> None:
        remaining = response.headers.get("x-ratelimit-remaining")
        reset = response.headers.get("x-ratelimit-reset")
        resource = response.headers.get("x-ratelimit-resource", "")
        value = _int_or_none(remaining)
        if resource == "search":
            self._state.search_remaining = value
        else:
            self._state.core_remaining = value
        if reset:
            with contextlib.suppress(ValueError, OSError):
                self._state.rate_reset = (
                    datetime.fromtimestamp(int(reset), tz=UTC)
                    .astimezone(UTC)
                    .isoformat(timespec="seconds")
                )

    def _find_package(self, attr: str) -> dict[str, Any] | None:
        for item in self._state.packages:
            if item.get("attr") == attr:
                return item
        return None

    def _replace_package(self, package: NewPackage) -> None:
        for index, item in enumerate(self._state.packages):
            if item.get("attr") == package.attr:
                self._state.packages[index] = package.to_dict()
                return
        self._state.packages.insert(0, package.to_dict())

    def _mark_inspected(self, sha: str) -> None:
        if sha and sha not in self._state.inspected:
            self._state.inspected.append(sha)

    def _load(self) -> _State:
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return _State.from_dict(raw)
        except (OSError, ValueError):
            pass
        return _State()

    def _save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._state.to_dict(), indent=2), encoding="utf-8")
        tmp.replace(self.state_path)


def _parse_init_message(message: str) -> tuple[str, str] | None:
    if not message:
        return None
    first = message.splitlines()[0].strip()
    match = INIT_RE.match(first)
    if not match:
        return None
    attr = match.group(1).strip()
    version = (match.group(2) or "").strip().rstrip(",;")
    if not attr or "." in attr or attr.lower() in {"nixos", "nixpkgs"}:
        return None
    return attr, version


def _added_patch_text(patch: str) -> str:
    lines = []
    for line in patch.splitlines():
        if line.startswith("+++"):
            continue
        if line.startswith("+"):
            lines.append(line[1:])
    return "\n".join(lines)


def _nix_string(text: str, key: str) -> str:
    match = re.search(rf"(?m)^\s*{re.escape(key)}\s*=\s*\"((?:[^\"\\]|\\.)*)\"\s*;", text)
    if match:
        return _unescape_nix_string(match.group(1)).strip()
    match = re.search(rf"(?m)^\s*{re.escape(key)}\s*=\s*''(.*?)''\s*;", text, re.DOTALL)
    if match:
        return " ".join(match.group(1).split()).strip()
    return ""


def _unescape_nix_string(value: str) -> str:
    return (
        value.replace("\\n", "\n")
        .replace("\\t", "\t")
        .replace('\\"', '"')
        .replace("\\\\", "\\")
    )


def _parse_package_nix(text: str, attr: str, fallback_version: str = "") -> dict[str, Any]:
    result: dict[str, Any] = {}
    description = _nix_string(text, "description")
    if description:
        result["description"] = description
    version = _nix_string(text, "version")
    if version:
        result["version"] = version
    elif fallback_version:
        result["version"] = fallback_version

    homepages = _extract_homepages(text)
    if homepages:
        result["homepage"] = homepages

    licenses: list[str] = []
    for match in re.finditer(r"\blicenses?\.([A-Za-z0-9_+.-]+)", text):
        value = match.group(1)
        if value not in licenses:
            licenses.append(value)
    license_string = re.search(r"(?m)^\s*license\s*=\s*\"([^\"]+)\"\s*;", text)
    if license_string and license_string.group(1) not in licenses:
        licenses.append(license_string.group(1))
    if licenses:
        result["licenses"] = licenses

    platforms_match = re.search(r"(?ms)^\s*platforms\s*=\s*(.*?);", text)
    if platforms_match:
        platforms = sorted(set(re.findall(r"\"([a-zA-Z0-9_]+-(?:linux|darwin))\"", platforms_match.group(1))))
        if platforms:
            result["platforms"] = platforms
    return result


def _extract_homepages(text: str) -> list[str]:
    values: list[str] = []
    simple = re.search(r"(?m)^\s*homepage\s*=\s*\"([^\"]+)\"\s*;", text)
    if simple:
        values.append(simple.group(1))
    block = re.search(r"(?ms)^\s*homepage\s*=\s*\[(.*?)\];", text)
    if block:
        for url in re.findall(r"\"([^\"]+)\"", block.group(1)):
            if url not in values:
                values.append(url)
    if not values:
        # Some packages use `homepage = http://...;` without quotes.
        raw = re.search(r"(?m)^\s*homepage\s*=\s*([a-zA-Z][a-zA-Z0-9+.-]*://[^\s;]+)\s*;", text)
        if raw:
            values.append(raw.group(1))
    return [url for url in values if url.startswith(("http://", "https://"))]


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _rate_reset_from_headers(response: httpx.Response) -> str:
    reset = response.headers.get("x-ratelimit-reset")
    if not reset:
        return ""
    try:
        return (
            datetime.fromtimestamp(int(reset), tz=UTC)
            .astimezone(UTC)
            .isoformat(timespec="seconds")
        )
    except (ValueError, OSError):
        return ""
