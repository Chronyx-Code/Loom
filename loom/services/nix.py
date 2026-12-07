"""Thin helpers around the Nix CLI.

All commands pass the experimental features explicitly so loom works even
when the user has not enabled them globally.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from ..util import store_basename


@dataclass(slots=True)
class CommandResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.error

    @property
    def output(self) -> str:
        return "\n".join(part for part in (self.stdout.strip(), self.stderr.strip()) if part)


def nix_available() -> bool:
    return shutil.which("nix") is not None


def nix_argv(*args: str) -> list[str]:
    return [
        shutil.which("nix") or "nix",
        "--extra-experimental-features",
        "nix-command flakes",
        *args,
    ]


async def run(
    argv: list[str],
    *,
    timeout: float = 20.0,
    extra_env: dict[str, str] | None = None,
) -> CommandResult:
    env = os.environ.copy()
    env.setdefault("LC_ALL", "C.UTF-8")
    if extra_env:
        env.update(extra_env)
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.DEVNULL,
            env=env,
        )
    except (FileNotFoundError, PermissionError, OSError) as error:
        return CommandResult(returncode=127, error=f"{argv[0]}: {error}")

    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
        return CommandResult(
            returncode=process.returncode if process.returncode is not None else -1,
            stdout=stdout.decode("utf-8", errors="replace"),
            stderr=stderr.decode("utf-8", errors="replace"),
        )
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        with contextlib.suppress(ProcessLookupError):
            await process.wait()
        return CommandResult(
            returncode=-1,
            stdout="",
            stderr="",
            timed_out=True,
            error="Command timed out",
        )


def default_profile_path() -> Path:
    state = os.environ.get("XDG_STATE_HOME")
    root = Path(state).expanduser() if state else Path.home() / ".local" / "state"
    preferred = root / "nix" / "profiles" / "profile"
    legacy = Path.home() / ".nix-profile"
    if preferred.exists() or not legacy.exists():
        return preferred
    return legacy


def version_from_store(store_path: str, element: str) -> str:
    """Guess a package version from a Nix store path."""

    if not store_path:
        return ""
    base = store_basename(store_path)
    candidates = [element]
    last = element.rsplit(".", 1)[-1] if element else ""
    if last and last not in candidates:
        candidates.append(last)
    for name in candidates:
        if name and base.startswith(name + "-"):
            return base[len(name) + 1 :]
    match = re.search(r"-(\d[0-9A-Za-z.+_~-]*?)(?:-(?:man|dev|doc|info|lib|bin))?$", base)
    return match.group(1) if match else ""


def parse_size_text(text: str) -> int | None:
    """Parse the human size output of ``nix path-info -Sh``."""

    match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*([KMGTPE]i?B)", text)
    if not match:
        return None
    value = float(match.group(1))
    unit = match.group(2)[0].upper()
    multiplier = {"K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4, "P": 1024**5}.get(unit)
    if multiplier is None:
        return int(value)
    return int(value * multiplier)
