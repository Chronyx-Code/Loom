"""Run install, remove, and upgrade commands with streamed output."""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

from ..config import Settings
from ..models import InstalledPackage, InstallJob, OperationResult, Package
from ..util import strip_ansi, valid_attr
from . import nix

DEMO_DELAY = 0.18


@dataclass(slots=True)
class RunnerEvent:
    kind: str  # "line" | "done" | "error"
    text: str = ""
    returncode: int = 0
    cancelled: bool = False


def profile_args(settings: Settings, profile: str | None = None) -> list[str]:
    target = profile if profile is not None else settings.profile
    return ["--profile", str(Path(target).expanduser())] if target else []


def install_job(
    package: Package,
    settings: Settings,
    *,
    profile: str | None = None,
    priority: int | None = None,
) -> InstallJob:
    attr = package.attr
    if not valid_attr(attr):
        raise ValueError(f"Invalid package attribute: {attr!r}")
    ref = f"{settings.install_ref()}#{attr}"
    argv = [*nix.nix_argv("profile", "add"), *profile_args(settings, profile)]
    if priority is not None:
        argv.extend(["--priority", str(priority)])
    argv.append(ref)
    return InstallJob(
        kind="install",
        title=f"Install {package.display_name}",
        subtitle=f"{attr} · {ref}",
        argv=tuple(argv),
        package=package,
        demo_lines=_demo_install_lines(package, ref),
    )


def remove_job(
    package: InstalledPackage,
    settings: Settings,
    *,
    profile: str | None = None,
) -> InstallJob:
    argv = [
        *nix.nix_argv("profile", "remove"),
        *profile_args(settings, profile),
        package.element,
    ]
    return InstallJob(
        kind="remove",
        title=f"Remove {package.name}",
        subtitle=f"{package.element} · profile element",
        argv=tuple(argv),
        element=package.element,
        demo_lines=(
            f"removing '{package.element}' from the profile",
            f"unlinking {package.primary_store_path or package.element}",
            "profile updated",
        ),
    )


def upgrade_job(settings: Settings, *, profile: str | None = None) -> InstallJob:
    argv = [*nix.nix_argv("profile", "upgrade", "--all"), *profile_args(settings, profile)]
    return InstallJob(
        kind="upgrade",
        title="Upgrade all profile packages",
        subtitle="nix profile upgrade --all",
        argv=tuple(argv),
        demo_lines=(
            "checking 6 profile packages for upgrades",
            "fetching updated nixpkgs input",
            "comparing store paths",
            "upgrading firefox-161.0 -> firefox-162.0",
            "upgrading ripgrep-16.0.0 -> ripgrep-16.1.0",
            "profile updated",
        ),
    )


def operation_summary(result: OperationResult) -> str:
    """One line describing a completed profile operation."""

    noun = "package" if result.succeeded == 1 else "packages"
    if result.kind == "remove":
        return f"Removed {result.succeeded} {noun} from your profile"
    if result.kind == "upgrade":
        return "Upgraded all profile packages"
    return f"Installed {result.succeeded} {noun} into your profile"


class OperationRunner:
    """Streams output from a Nix operation, one line at a time."""

    def __init__(self, *, demo: bool = False, demo_delay: float = DEMO_DELAY) -> None:
        self.demo = demo
        self.demo_delay = demo_delay
        self._process: asyncio.subprocess.Process | None = None
        self._cancelled = False

    async def stream(self, job: InstallJob) -> AsyncIterator[RunnerEvent]:
        if self.demo:
            async for event in self._demo_stream(job):
                yield event
            return
        if shutil.which("nix") is None:
            yield RunnerEvent(kind="error", text="nix was not found on PATH.")
            yield RunnerEvent(kind="done", returncode=127)
            return

        env = os.environ.copy()
        env.setdefault("NO_COLOR", "1")
        env.setdefault("TERM", "dumb")
        try:
            process = await asyncio.create_subprocess_exec(
                *job.argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                stdin=asyncio.subprocess.DEVNULL,
                env=env,
            )
        except (FileNotFoundError, PermissionError, OSError) as error:
            yield RunnerEvent(kind="error", text=f"Could not start nix: {error}")
            yield RunnerEvent(kind="done", returncode=127)
            return

        self._process = process
        self._cancelled = False
        try:
            if process.stdout is not None:
                while True:
                    raw = await process.stdout.readline()
                    if not raw:
                        break
                    decoded = raw.decode("utf-8", errors="replace")
                    for line in decoded.replace("\r", "\n").splitlines():
                        clean = strip_ansi(line).strip()
                        if clean:
                            yield RunnerEvent(kind="line", text=clean)
            returncode = await process.wait()
            yield RunnerEvent(
                kind="done",
                returncode=returncode,
                cancelled=self._cancelled,
            )
        except asyncio.CancelledError:
            await self.cancel()
            raise
        finally:
            self._process = None

    async def cancel(self) -> None:
        self._cancelled = True
        process = self._process
        if process is None:
            return
        try:
            process.terminate()
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(process.wait(), timeout=3)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()

    async def _demo_stream(self, job: InstallJob) -> AsyncIterator[RunnerEvent]:
        lines = job.demo_lines or ("working…",)
        for line in lines:
            if self._cancelled:
                yield RunnerEvent(kind="done", returncode=-2, cancelled=True)
                return
            yield RunnerEvent(kind="line", text=line)
            await asyncio.sleep(self.demo_delay)
        yield RunnerEvent(kind="done", returncode=0)


def _demo_install_lines(package: Package, ref: str) -> tuple[str, ...]:
    label = package.attr
    return (
        f"evaluating '{ref}'",
        "this path will be fetched (63.4 MiB download, 210.2 MiB unpacked):",
        f"  /nix/store/00000000000000000000000000000000-{label}-{package.version or 'latest'}",
        "copying path '/nix/store/00000000000000000000000000000000-"
        f"{label}-{package.version or 'latest'}' from 'https://cache.nixos.org'...",
        "building '/nix/store/11111111111111111111111111111111-user-environment.drv'...",
        f"adding '{label}' to the profile",
        "profile updated successfully",
    )
