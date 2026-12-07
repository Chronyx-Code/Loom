"""Verify package attributes exist before an install starts downloading.

Nix already refuses missing attributes, but its failure can arrive after an
operation modal is open and looks like a download error. A short read-only
``nix eval`` per package catches bad or stale attributes first.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass

from ..config import Settings
from ..models import Package
from ..util import valid_attr
from . import nix

VERIFY_TIMEOUT = 60.0
MAX_CONCURRENCY = 3


@dataclass(slots=True)
class Verification:
    """The result of checking one package attribute."""

    package: Package
    ok: bool
    detail: str = ""

    @property
    def label(self) -> str:
        return self.package.attr or self.package.display_name


def _friendly_error(output: str) -> str:
    text = " ".join(output.split())
    lowered = text.lower()
    if "does not provide attribute" in lowered or (
        "attribute" in lowered and "missing" in lowered
    ):
        return "not available in this channel"
    if "unable to download" in lowered or "could not resolve" in lowered:
        return "could not reach nixpkgs"
    if "timed out" in lowered:
        return "verification timed out"
    return text[:160] or "verification failed"


async def verify_package(package: Package, settings: Settings) -> Verification:
    """Check one attribute against the configured nixpkgs channel."""

    attr = package.attr
    if not valid_attr(attr):
        return Verification(package, False, "invalid package attribute")

    ref = f"{settings.install_ref()}#{attr}"
    result = await nix.run(
        nix.nix_argv("eval", "--raw", f"{ref}.name"),
        timeout=VERIFY_TIMEOUT,
    )
    if result.ok:
        name = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else attr
        return Verification(package, True, name)
    return Verification(package, False, _friendly_error(result.output or result.error))


async def verify_packages(
    packages: Iterable[Package],
    settings: Settings,
    *,
    concurrency: int = MAX_CONCURRENCY,
) -> list[Verification]:
    """Verify packages concurrently while preserving the input order."""

    items = list(packages)
    if not items:
        return []
    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def check(package: Package) -> Verification:
        async with semaphore:
            return await verify_package(package, settings)

    return list(await asyncio.gather(*(check(package) for package in items)))


__all__ = ["Verification", "verify_package", "verify_packages"]
