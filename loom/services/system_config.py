"""Safely weave installed attributes into the NixOS system configuration.

Editing ``/etc/nixos/configuration.nix`` requires root, so this service keeps
the mechanical parts (reading, text editing, validation) separate from the
privileged parts (backup, write, rebuild). Passwords are only ever written to
the ``sudo`` process on stdin; they are never stored on disk or logged.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..config import Settings
from ..util import strip_ansi, valid_attr
from . import nix

DEFAULT_CONFIG = Path("/etc/nixos/configuration.nix")

_ATTR_ASSIGN = re.compile(r"(?m)^(?P<indent>[ \t]*)environment\.systemPackages[ \t]*=")
_WITH_PKGS = re.compile(r"with[ \t]+[A-Za-z0-9_'-]+[ \t]*;")

DEMO_CONFIG = """{ config, pkgs, ... }:

{
  # Sample configuration used by loom demo mode.
  environment.systemPackages = with pkgs; [
    firefox
    git
  ];

  system.stateVersion = "26.11";
}
"""


@dataclass(slots=True)
class WeavePlan:
    """A prepared, non-destructive edit of one NixOS configuration file."""

    path: Path
    attrs: tuple[str, ...] = ()
    added: tuple[str, ...] = ()
    present: tuple[str, ...] = ()
    original: str = ""
    updated: str = ""
    backup: Path | None = None
    created_block: bool = False
    error: str = ""

    @property
    def changed(self) -> bool:
        return bool(self.added) and not self.error

    @property
    def summary(self) -> str:
        if self.error:
            return self.error
        if not self.added:
            return "Already present in the system configuration."
        noun = "package" if len(self.added) == 1 else "packages"
        return f"{len(self.added)} {noun} ready to weave into {self.path}"


def _line_indent(value: str) -> str:
    return value[: len(value) - len(value.lstrip(" \t"))]


def _skip_nix_space(text: str, index: int) -> int:
    """Skip whitespace and Nix comments starting at ``index``."""

    length = len(text)
    while index < length:
        char = text[index]
        if char in " \t\r\n":
            index += 1
        elif char == "#":
            newline = text.find("\n", index)
            index = length if newline < 0 else newline + 1
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            index = length if end < 0 else end + 2
        else:
            break
    return index


def _find_list_start(text: str, after_equals: int) -> int:
    index = _skip_nix_space(text, after_equals)
    limit = min(len(text), after_equals + 600)
    while index < limit:
        if text[index] == "[":
            return index
        match = _WITH_PKGS.match(text, index)
        if match:
            index = _skip_nix_space(text, match.end())
            continue
        return -1
    return -1


def _find_matching_bracket(text: str, start: int) -> int:
    depth = 0
    index = start
    length = len(text)
    while index < length:
        char = text[index]
        if char == "#":
            newline = text.find("\n", index)
            if newline < 0:
                return -1
            index = newline
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                return -1
            index = end + 1
        elif char == '"':
            index += 1
            while index < length:
                if text[index] == "\\":
                    index += 2
                    continue
                if text[index] == '"':
                    break
                index += 1
        elif text.startswith("''", index):
            end = text.find("''", index + 2)
            if end < 0:
                return -1
            index = end + 1
        elif char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return -1


def _mask_nix(text: str) -> str:
    """Blank out strings and comments so duplicate checks ignore prose."""

    result = list(text)
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char == "#":
            newline = text.find("\n", index)
            if newline < 0:
                newline = length
            for offset in range(index, newline):
                result[offset] = " "
            index = newline
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                end = length - 2
            for offset in range(index, min(length, end + 2)):
                if result[offset] != "\n":
                    result[offset] = " "
            index = end + 2
        elif char == '"':
            result[index] = " "
            index += 1
            while index < length:
                if text[index] == "\\":
                    result[index] = " "
                    if index + 1 < length:
                        result[index + 1] = " "
                    index += 2
                    continue
                if text[index] == '"':
                    result[index] = " "
                    break
                if result[index] != "\n":
                    result[index] = " "
                index += 1
        elif text.startswith("''", index):
            end = text.find("''", index + 2)
            if end < 0:
                end = length
            for offset in range(index, min(length, end + 2)):
                if result[offset] != "\n":
                    result[offset] = " "
            index = end + 2
            continue
        index += 1
    return "".join(result)


def _has_attr(masked: str, attr: str) -> bool:
    pattern = re.compile(
        r"(?<![\w.-])(?:pkgs\.)?" + re.escape(attr) + r"(?![\w.-])"
    )
    return bool(pattern.search(masked))


def _normalize_items(content: str, item_indent: str) -> list[str]:
    """Preserve existing entries while normalising their common indentation."""

    lines = content.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return []
    nonempty = [line for line in lines if line.strip()]
    common = min(len(_line_indent(line)) for line in nonempty)
    normalized: list[str] = []
    for line in lines:
        line = line.rstrip()
        if not line.strip():
            normalized.append("")
            continue
        prefix = line[:common]
        if prefix.strip():
            stripped = line.lstrip(" \t")
            normalized.append(f"{item_indent}{stripped}")
        else:
            normalized.append(f"{item_indent}{line[common:]}")
    return normalized


def system_packages_from_text(text: str) -> list[str]:
    """Best-effort list of simple attributes in ``environment.systemPackages``.

    The result is intentionally conservative: entries containing expressions,
    functions, or other punctuation are skipped rather than guessed at. The
    list is used to travel a machine's system-level package set inside a loom
    profile, never to rewrite the configuration on its own.
    """

    match = _ATTR_ASSIGN.search(text)
    if not match:
        return []
    list_start = _find_list_start(text, match.end())
    if list_start < 0:
        return []
    list_end = _find_matching_bracket(text, list_start)
    if list_end < 0:
        return []
    masked = _mask_nix(text[list_start + 1 : list_end])
    attrs: list[str] = []
    for line in masked.splitlines():
        stripped = line.strip()
        if not stripped or any(char in stripped for char in "(){}[]=;"):
            continue
        for token in stripped.replace(",", " ").split():
            if token.startswith("pkgs."):
                token = token[len("pkgs.") :]
            if valid_attr(token) and token not in attrs:
                attrs.append(token)
    return attrs


def _rewrite_list(
    text: str,
    list_start: int,
    list_end: int,
    base_indent: str,
    attrs: tuple[str, ...],
) -> str:
    content = text[list_start + 1 : list_end]
    line_start = text.rfind("\n", 0, list_end) + 1
    close_prefix = text[line_start:list_end]
    close_indent = close_prefix if not close_prefix.strip() else base_indent
    first_line = next((line for line in content.splitlines() if line.strip()), "")
    first_indent = _line_indent(first_line)
    if content.startswith("\n") and len(first_indent) > len(base_indent):
        item_indent = first_indent
    else:
        item_indent = base_indent + "  "
    items = _normalize_items(content, item_indent)
    items.extend(f"{item_indent}pkgs.{attr}" for attr in attrs)
    rebuilt = "\n" + "\n".join(items) + "\n" + close_indent
    return text[: list_start + 1] + rebuilt + text[list_end:]


def _append_system_packages(text: str, attrs: tuple[str, ...]) -> str | None:
    """Create a module-level block before the final closing brace, if possible."""

    end = len(text.rstrip())
    if end == 0 or text[end - 1] != "}":
        return None
    close_index = end - 1
    line_start = text.rfind("\n", 0, close_index) + 1
    prefix = text[line_start:close_index]
    outer_indent = prefix if not prefix.strip() else ""
    indent = outer_indent + "  "
    lines = [f"{indent}environment.systemPackages = with pkgs; ["]
    lines.extend(f"{indent}  pkgs.{attr}" for attr in attrs)
    lines.append(f"{indent}];")
    block = "\n".join(lines) + "\n"
    return text[:line_start] + block + text[line_start:]


def weave_text(text: str, attrs: list[str] | tuple[str, ...]) -> tuple[str, list[str], list[str], bool, str]:
    """Insert ``attrs`` into ``environment.systemPackages``.

    Returns ``(updated_text, added, present, created_block, error)``.
    The edit is purely textual; callers must validate before writing.
    """

    cleaned: list[str] = []
    for attr in attrs:
        value = str(attr).strip()
        if not value or value in cleaned:
            continue
        if not valid_attr(value):
            return text, [], [], False, f"Invalid package attribute: {value!r}"
        cleaned.append(value)
    if not cleaned:
        return text, [], [], False, "No packages to weave."

    match = _ATTR_ASSIGN.search(text)
    if match:
        list_start = _find_list_start(text, match.end())
        if list_start >= 0:
            list_end = _find_matching_bracket(text, list_start)
            if list_end >= 0:
                content = text[list_start + 1 : list_end]
                masked = _mask_nix(content)
                present = [attr for attr in cleaned if _has_attr(masked, attr)]
                added = tuple(attr for attr in cleaned if attr not in present)
                if not added:
                    return text, [], present, False, ""
                updated = _rewrite_list(
                    text,
                    list_start,
                    list_end,
                    match.group("indent"),
                    added,
                )
                return updated, list(added), present, False, ""
        return (
            text,
            [],
            [],
            False,
            "Found environment.systemPackages, but could not understand its list. "
            "Add the package with Export instead.",
        )

    appended = _append_system_packages(text, tuple(cleaned))
    if appended is None:
        return (
            text,
            [],
            [],
            False,
            "No environment.systemPackages block was found and the file does not "
            "end with a top-level attribute set. Add the package with Export instead.",
        )
    return appended, cleaned, [], True, ""


class SystemConfigService:
    """Read, edit, and apply the NixOS system configuration."""

    def __init__(
        self,
        settings: Settings,
        *,
        demo: bool = False,
        demo_delay: float = 0.18,
    ) -> None:
        self.settings = settings
        self.demo = demo
        self.demo_delay = demo_delay
        self._process: asyncio.subprocess.Process | None = None
        self._cancelled = False

    @property
    def path(self) -> Path:
        configured = self.settings.nixos_config.strip()
        return Path(configured).expanduser() if configured else DEFAULT_CONFIG

    def current_attrs(self) -> list[str]:
        """Packages currently listed in ``environment.systemPackages``."""

        if self.demo:
            return system_packages_from_text(DEMO_CONFIG)
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError:
            return []
        return system_packages_from_text(text)

    def plan(self, attrs: list[str]) -> WeavePlan:
        path = self.path
        if self.demo:
            original = DEMO_CONFIG
        else:
            try:
                original = path.read_text(encoding="utf-8")
            except FileNotFoundError:
                return WeavePlan(path=path, attrs=tuple(attrs), error=f"{path} does not exist.")
            except PermissionError:
                return WeavePlan(
                    path=path,
                    attrs=tuple(attrs),
                    error=f"Permission denied reading {path}. Make the file readable, then retry.",
                )
            except OSError as error:
                return WeavePlan(path=path, attrs=tuple(attrs), error=str(error))

        updated, added, present, created, error = weave_text(original, attrs)
        return WeavePlan(
            path=path,
            attrs=tuple(attrs),
            added=tuple(added),
            present=tuple(present),
            original=original,
            updated=updated,
            created_block=created,
            error=error,
        )

    async def validate(self, text: str) -> tuple[bool, str]:
        """Parse the edited file with ``nix-instantiate`` when available."""

        if self.demo:
            return True, ""
        tool = shutil.which("nix-instantiate")
        if tool is None:
            return True, ""
        path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                prefix="loom-config-",
                suffix=".nix",
                delete=False,
                encoding="utf-8",
            ) as handle:
                path = Path(handle.name)
                handle.write(text)
            process = await asyncio.create_subprocess_exec(
                tool,
                "--parse",
                str(path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                stdin=asyncio.subprocess.DEVNULL,
            )
            _, stderr = await process.communicate()
            if process.returncode == 0:
                return True, ""
            message = stderr.decode("utf-8", errors="replace").strip()
            return False, message or "nix-instantiate could not parse the edited configuration."
        except (OSError, asyncio.SubprocessError) as error:
            return False, f"Could not validate the configuration: {error}"
        finally:
            if path is not None:
                with contextlib.suppress(OSError):
                    path.unlink()

    async def write(
        self,
        plan: WeavePlan,
        password: str,
        on_line: Callable[[str], None] | None = None,
    ) -> nix.CommandResult:
        """Back up and replace the configuration through sudo."""

        if self.demo:
            lines = [
                f"(demo) backing up {plan.path}",
                f"(demo) writing {len(plan.added)} package(s) into environment.systemPackages",
            ]
            for line in lines:
                if on_line:
                    on_line(line)
                await asyncio.sleep(self.demo_delay)
            return nix.CommandResult(returncode=0, stdout="\n".join(lines))
        if self._cancelled:
            return nix.CommandResult(returncode=-2, error="Cancelled")
        try:
            current = plan.path.read_text(encoding="utf-8")
        except OSError as error:
            return nix.CommandResult(returncode=1, error=f"Could not re-read {plan.path}: {error}")
        if current != plan.original:
            return nix.CommandResult(
                returncode=1,
                error=(
                    f"{plan.path} changed after loom read it. "
                    "Close this dialog and start the weave again so nothing is overwritten."
                ),
            )

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = plan.path.with_name(f"{plan.path.name}.loom-backup-{stamp}")
        try:
            mode = stat.S_IMODE(plan.path.stat().st_mode)
        except OSError:
            mode = 0o644

        if on_line:
            on_line(f"backing up {plan.path} -> {backup.name}")
        result = await self._run_sudo(
            ["install", "-m", "0600", "--", str(plan.path), str(backup)],
            password,
            on_line,
        )
        if not result.ok:
            return result
        plan.backup = backup

        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                prefix="loom-config-",
                suffix=".nix",
                delete=False,
                encoding="utf-8",
            ) as handle:
                temp_path = Path(handle.name)
                handle.write(plan.updated)
            os.chmod(temp_path, 0o600)
            if on_line:
                on_line(f"writing {len(plan.added)} package(s) into environment.systemPackages")
            result = await self._run_sudo(
                ["install", "-m", f"{mode:o}", "--", str(temp_path), str(plan.path)],
                password,
                on_line,
            )
        finally:
            if temp_path is not None:
                with contextlib.suppress(OSError):
                    temp_path.unlink()
        return result

    async def rebuild(
        self,
        password: str,
        on_line: Callable[[str], None] | None = None,
    ) -> nix.CommandResult:
        """Apply the edited configuration with ``nixos-rebuild switch``."""

        if self.demo:
            lines = [
                "(demo) running sudo nixos-rebuild switch",
                "building the system configuration...",
                "activating the configuration...",
                "system generation 43 built · demo only",
            ]
            for line in lines:
                if on_line:
                    on_line(line)
                await asyncio.sleep(self.demo_delay)
            return nix.CommandResult(returncode=0, stdout="\n".join(lines))
        if self._cancelled:
            return nix.CommandResult(returncode=-2, error="Cancelled")
        tool = shutil.which("nixos-rebuild")
        if tool is None:
            return nix.CommandResult(
                returncode=127,
                error=(
                    "nixos-rebuild was not found. The configuration file was updated; "
                    "run `sudo nixos-rebuild switch` when you are ready."
                ),
            )
        argv = [
            "env",
            "PAGER=cat",
            "SYSTEMD_PAGER=cat",
            "NO_COLOR=1",
            tool,
            "switch",
        ]
        flake = self.path.parent / "flake.nix"
        if flake.exists():
            argv.extend(["--flake", str(flake.parent)])
            argv.insert(1, "NIX_CONFIG=experimental-features = nix-command flakes")
        if on_line:
            on_line("running sudo nixos-rebuild switch")
        return await self._run_sudo(argv, password, on_line)

    async def cancel(self) -> None:
        self._cancelled = True
        process = self._process
        if process is None:
            return
        with contextlib.suppress(ProcessLookupError):
            process.terminate()
        try:
            await asyncio.wait_for(process.wait(), timeout=5)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()

    async def _run_sudo(
        self,
        argv: list[str],
        password: str,
        on_line: Callable[[str], None] | None = None,
    ) -> nix.CommandResult:
        sudo = shutil.which("sudo")
        if sudo is None:
            return nix.CommandResult(
                returncode=127,
                error="sudo was not found. Install it or run the command manually.",
            )
        self._cancelled = False
        env = os.environ.copy()
        env.setdefault("LC_ALL", "C.UTF-8")
        env.setdefault("NO_COLOR", "1")
        try:
            process = await asyncio.create_subprocess_exec(
                sudo,
                "-S",
                "-p",
                "",
                "--",
                *argv,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
            )
        except (FileNotFoundError, PermissionError, OSError) as error:
            return nix.CommandResult(returncode=127, error=f"Could not start sudo: {error}")

        self._process = process
        lines: list[str] = []
        try:
            if process.stdin is not None:
                with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                    process.stdin.write((password + "\n").encode("utf-8"))
                    await process.stdin.drain()
                    process.stdin.close()
                    await process.stdin.wait_closed()
            if process.stdout is not None:
                while True:
                    raw = await process.stdout.readline()
                    if not raw:
                        break
                    decoded = raw.decode("utf-8", errors="replace")
                    for line in decoded.replace("\r", "\n").splitlines():
                        clean = strip_ansi(line).strip()
                        if clean:
                            lines.append(clean)
                            if on_line:
                                on_line(clean)
            returncode = await process.wait()
        except asyncio.CancelledError:
            await self.cancel()
            raise
        finally:
            self._process = None
        return nix.CommandResult(returncode=returncode, stdout="\n".join(lines))
