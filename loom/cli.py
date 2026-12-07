"""Command line entry point for loom."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import platform
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .config import CHANNEL_ORDER, CHANNELS, AppPaths, Settings
from .models import Package
from .services import nix
from .services.installed import InstalledService
from .services.loom_profile import LoomProfile, ProfileError
from .services.runner import OperationRunner, install_job
from .services.system_config import DEFAULT_CONFIG, SystemConfigService
from .services.verify import verify_packages
from .services.wishlist import Wishlist


def _one_line(value: str) -> str:
    return " ".join(value.split())


def _probe(argv: Sequence[str], timeout: float = 2.0) -> str:
    """Run a read-only command and return one line of output, or an empty string."""

    try:
        result = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if result.returncode != 0:
        return ""
    return _one_line(result.stdout)


def version_text() -> str:
    import textual

    return (
        f"loom {__version__}\n"
        f"Python {platform.python_version()} · Textual {textual.__version__}"
    )


def _path_state(path: Path) -> str:
    return "found" if path.exists() else "missing"


def status_text(
    settings: Settings,
    paths: AppPaths,
    *,
    system_version: str | None = None,
    nix_path: str | None = None,
    nix_version: str | None = None,
) -> str:
    """Describe the current loom setup without changing anything."""

    channel = settings.channel_info
    profile = (
        Path(settings.profile).expanduser()
        if settings.profile
        else nix.default_profile_path()
    )
    config = (
        Path(settings.nixos_config).expanduser()
        if settings.nixos_config
        else DEFAULT_CONFIG
    )

    if system_version is None:
        system_version = _probe(["nixos-version"]) or "NixOS not detected"
    if nix_path is None:
        nix_path = shutil.which("nix") or ""
    if nix_version is None:
        nix_version = _probe(["nix", "--version"]) if nix_path else ""

    nix_display = "not found"
    if nix_path:
        nix_display = f"{nix_path} · {nix_version}" if nix_version else nix_path

    behaviour = " · ".join(
        (
            f"weave {'on' if settings.ask_weave else 'off'}",
            f"remove confirm {'on' if settings.confirm_remove else 'off'}",
            f"motion {'reduced' if settings.reduce_motion else 'full'}",
        )
    )

    rows = [
        ("Channel", f"{channel.label} ({channel.status})"),
        ("Profile", f"{profile} · {_path_state(profile)}"),
        ("Config", f"{config} · {_path_state(config)}"),
        ("Nix", nix_display),
        (
            "Settings",
            f"{paths.settings_file} · {'saved' if paths.settings_file.exists() else 'defaults'}",
        ),
        ("Loom profile", f"{paths.profile_file} · {_path_state(paths.profile_file)}"),
        ("Behaviour", behaviour),
    ]
    width = max(len(label) for label, _ in rows) + 2
    lines = [f"loom {__version__} · {system_version}", ""]
    lines.extend(f"{label:<{width}}{value}" for label, value in rows)
    return "\n".join(lines)


# Loom profiles ---------------------------------------------------------------


def _profile_target(value: str | None, paths: AppPaths) -> Path:
    return Path(value).expanduser() if value else paths.profile_file


async def _export_current_profile(
    settings: Settings,
    paths: AppPaths,
    target: Path,
) -> LoomProfile:
    service = InstalledService(settings, profile=settings.profile or None)
    snapshot = await service.snapshot(force=True)
    wishlist = Wishlist.load(paths.wishlist_file)
    system_packages = SystemConfigService(settings).current_attrs()
    profile = LoomProfile.capture(
        settings,
        snapshot.packages,
        wishlist=[package.attr for package in wishlist.packages],
        system_packages=system_packages,
        source=snapshot.system,
    )
    profile.save(target)
    return profile


def _profile_export(args: argparse.Namespace) -> int:
    if args.demo:
        print(
            "loom: profile export reads the real profile; run it without --demo.",
            file=sys.stderr,
        )
        return 2

    paths = AppPaths.discover()
    settings = Settings.load(paths.settings_file, args.channel)
    target = _profile_target(args.path, paths)
    try:
        profile = asyncio.run(_export_current_profile(settings, paths, target))
    except OSError as error:
        print(f"loom: could not write {target}: {error}", file=sys.stderr)
        return 1

    for warning in profile.warnings:
        print(f"loom: {warning}", file=sys.stderr)
    print(f"Saved loom profile archive · {profile.summary()}")
    print(f"Channel {profile.channel} · {target}")
    print("Inside: README.md · INSTRUCTIONS.txt · loom-profile.json")
    if profile.source.get("nixos_version"):
        print(f"Source {profile.source['nixos_version']}")
    return 0


def _print_profile(profile: LoomProfile, path: Path) -> None:
    print(f"Loom profile  {path}")
    print(f"Channel       {CHANNELS[profile.channel].label} ({profile.channel})")
    print(f"Contents      {profile.summary()}")
    if profile.warnings:
        for warning in profile.warnings:
            print(f"Warning       {warning}")
    if profile.packages:
        print("\nApps")
        for package in profile.packages[:12]:
            version = f" · {package.version}" if package.version else ""
            print(f"  {package.attr}{version}")
        if len(profile.packages) > 12:
            print(f"  … +{len(profile.packages) - 12} more")
    if profile.system_packages:
        print("\nSystem packages")
        for attr in profile.system_packages[:12]:
            print(f"  {attr}")
        if len(profile.system_packages) > 12:
            print(f"  … +{len(profile.system_packages) - 12} more")
    if profile.wishlist:
        print(f"\nQueue         {', '.join(profile.wishlist[:8])}")


async def _weave_profile(settings: Settings, attrs: list[str]) -> int:
    service = SystemConfigService(settings)
    plan = service.plan(attrs)
    if plan.error:
        print(f"loom: {plan.error}", file=sys.stderr)
        return 1
    if not plan.added:
        print("Already present in the NixOS configuration; no weave needed.")
        return 0

    ok, message = await service.validate(plan.updated)
    if not ok:
        print(f"loom: the edited configuration did not validate: {message}", file=sys.stderr)
        return 1

    try:
        password = getpass.getpass("sudo password (hidden): ")
    except (EOFError, KeyboardInterrupt):
        print("\nloom: weave cancelled; settings and profile packages were kept.")
        return 1

    result = await service.write(plan, password, on_line=lambda line: print(f"  {line}"))
    if not result.ok:
        message = result.output or result.error or "the configuration was not written."
        print(f"loom: {message}", file=sys.stderr)
        return 1
    print(f"Updated {plan.path}")
    if plan.backup:
        print(f"Backup {plan.backup}")

    result = await service.rebuild(password, on_line=lambda line: print(f"  {line}"))
    if result.ok:
        print(
            f"System rebuilt · {len(plan.added)} "
            f"package{'s' if len(plan.added) != 1 else ''} woven."
        )
        return 0
    message = result.output or result.error or "nixos-rebuild did not finish."
    print(
        f"loom: the configuration was updated, but the rebuild failed: {message}\n"
        "Run `sudo nixos-rebuild switch` when you are ready.",
        file=sys.stderr,
    )
    return 1


async def _run_profile_import(
    profile: LoomProfile,
    settings: Settings,
    paths: AppPaths,
    *,
    weave: bool,
) -> int:
    apps = profile.to_packages(settings.channel)
    system_packages = profile.system_package_models(settings.channel)
    combined = {package.attr: package for package in [*apps, *system_packages]}

    valid: set[str] = set()
    if combined:
        print(
            f"Verifying {len(combined)} packages against "
            f"{settings.channel_info.label}…"
        )
        checks = await verify_packages(combined.values(), settings)
        for check in checks:
            if check.ok:
                valid.add(check.package.attr)
            else:
                print(f"  skip {check.label}: {check.detail}", file=sys.stderr)
    if combined and not valid:
        print(
            "loom: no packages passed verification; nothing was installed.",
            file=sys.stderr,
        )
        return 1

    service = InstalledService(settings, profile=settings.profile or None)
    snapshot = await service.snapshot(force=True)
    installed = snapshot.names
    pending = [
        package
        for package in apps
        if package.attr in valid and package.attr not in installed
    ]

    succeeded = 0
    failed = 0
    if pending:
        noun = "app" if len(pending) == 1 else "apps"
        print(f"\nInstalling {len(pending)} {noun} into the user profile…")
        runner = OperationRunner()
        for index, package in enumerate(pending, start=1):
            job = install_job(
                package,
                settings,
                profile=settings.profile or None,
            )
            print(f"\n[{index}/{len(pending)}] {job.title}")
            code = 0
            async for event in runner.stream(job):
                if event.kind == "line":
                    print(f"  {event.text}")
                elif event.kind == "error":
                    print(f"  error: {event.text}", file=sys.stderr)
                elif event.kind == "done":
                    code = event.returncode
            if code == 0:
                succeeded += 1
            else:
                failed += 1
    elif apps:
        print("All profile apps are already installed.")

    profile.apply_to(settings)
    settings.save(paths.settings_file)
    print(f"\nSettings restored · {settings.channel_info.label}")

    if profile.wishlist:
        queue = Wishlist.load(paths.wishlist_file)
        added = queue.add_many([Package(attr=attr) for attr in profile.wishlist])
        if added:
            print(f"Queue restored · {added} package{'s' if added != 1 else ''}")

    weave_attrs = [package.attr for package in [*apps, *system_packages] if package.attr in valid]
    if failed:
        print(
            f"\n{succeeded} installed · {failed} failed. "
            "Resolve the errors above, then run loom to finish the import.",
            file=sys.stderr,
        )
        return 1

    if weave_attrs:
        should_weave = weave
        if not should_weave and sys.stdin.isatty():
            answer = input(
                f"\nWeave {len(weave_attrs)} packages into the NixOS configuration "
                "and rebuild now? [y/N] "
            ).strip().lower()
            should_weave = answer in {"y", "yes"}
        if should_weave:
            if not sys.stdin.isatty():
                print(
                    "loom: the system weave needs an interactive terminal for sudo. "
                    "Run `loom` and choose the weave step, or edit configuration.nix manually.",
                    file=sys.stderr,
                )
                return 1
            print(f"\nWeaving {len(weave_attrs)} packages into the system configuration…")
            return await _weave_profile(settings, weave_attrs)
        print(
            "\nProfile ready. Run `loom` and choose the system weave to rebuild, "
            "or add the packages to configuration.nix manually."
        )

    print(
        f"\nImported {succeeded} new app{'s' if succeeded != 1 else ''} · "
        f"{len(valid)} verified · settings restored."
    )
    return 0


def _profile_import(args: argparse.Namespace) -> int:
    if args.demo:
        print(
            "loom: profile import changes the real profile; run it without --demo.",
            file=sys.stderr,
        )
        return 2

    path = Path(args.path).expanduser()
    try:
        profile = LoomProfile.load(path)
    except ProfileError as error:
        print(f"loom: {error}", file=sys.stderr)
        return 1

    _print_profile(profile, path)
    if not args.yes:
        if not sys.stdin.isatty():
            print(
                "loom: refusing to change the profile without confirmation. "
                "Re-run with --yes for a non-interactive import.",
                file=sys.stderr,
            )
            return 1
        answer = input("\nImport this loom profile? [y/N] ").strip().lower()
        if answer not in {"y", "yes"}:
            print("Import cancelled.")
            return 1

    if not nix.nix_available():
        print("loom: nix was not found on PATH.", file=sys.stderr)
        return 1

    paths = AppPaths.discover()
    settings = Settings.load(paths.settings_file)
    profile.apply_to(settings)
    if args.channel in CHANNELS:
        settings.channel = args.channel

    try:
        return asyncio.run(
            _run_profile_import(profile, settings, paths, weave=args.weave)
        )
    except KeyboardInterrupt:
        print("\nloom: import cancelled.", file=sys.stderr)
        return 130


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="loom",
        description="A keyboard-first TUI for discovering, installing, and managing NixOS packages.",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Use sample data and never invoke Nix (safe for screenshots and UI work).",
    )
    parser.add_argument(
        "--channel",
        choices=CHANNEL_ORDER,
        metavar="CHANNEL",
        help="Override the nixpkgs channel for this run (unstable, 26.11, 26.05).",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"loom {__version__}",
    )
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")
    commands.add_parser("version", help="Show loom, Python, and Textual versions.")
    commands.add_parser(
        "status",
        help="Show the channel, profile, configuration, Nix, and settings in use.",
    )

    profile = commands.add_parser(
        "profile",
        help="Download or import a portable loom profile archive (apps, settings, and config).",
    )
    actions = profile.add_subparsers(dest="profile_command", metavar="ACTION")
    export = actions.add_parser(
        "export",
        aliases=["download"],
        help="Write a loom profile ZIP with your apps, system packages, and settings.",
    )
    export.add_argument(
        "path",
        nargs="?",
        help="Destination archive (default: ~/loom-profile.zip).",
    )
    import_parser = actions.add_parser(
        "import",
        aliases=["insert"],
        help="Verify and import a loom profile archive, then optionally rebuild the system.",
    )
    import_parser.add_argument("path", help="Path to a loom-profile.zip archive.")
    import_parser.add_argument(
        "--yes",
        action="store_true",
        help="Do not ask for confirmation (use for automation).",
    )
    import_parser.add_argument(
        "--weave",
        action="store_true",
        help="Also weave the packages into NixOS and run nixos-rebuild switch.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "version":
        print(version_text())
        return 0
    if args.command == "status":
        paths = AppPaths.discover()
        settings = Settings.load(paths.settings_file, args.channel)
        print(status_text(settings, paths))
        return 0
    if args.command == "profile":
        if args.profile_command in {"export", "download"}:
            return _profile_export(args)
        if args.profile_command in {"import", "insert"}:
            return _profile_import(args)
        print("loom: choose `profile export` or `profile import`.", file=sys.stderr)
        return 2

    paths = AppPaths.discover()
    if not args.demo:
        paths.ensure()
    settings = Settings.load(paths.settings_file, args.channel)

    from .ui.app import LoomApp

    app = LoomApp(
        demo=args.demo,
        settings=settings,
        paths=paths,
        channel_override=args.channel,
    )
    try:
        app.run()
    except KeyboardInterrupt:
        return 130
    return 0


__all__ = [
    "build_parser",
    "main",
    "status_text",
    "version_text",
]
