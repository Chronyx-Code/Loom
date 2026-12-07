"""Optional system weave: confirmation, sudo password, and rebuild."""

from __future__ import annotations

import asyncio
import contextlib

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, RichLog, Static

from ..models import Package, WeaveResult
from ..services.system_config import SystemConfigService, WeavePlan
from . import widgets as w
from .widgets import LoomMeter


class WeavePrompt(ModalScreen[bool]):
    """Ask whether a profile install should also join the NixOS config."""

    BINDINGS = [
        ("escape", "skip", "Profile only"),
        ("n", "skip", "Profile only"),
        ("y", "weave", "Weave"),
    ]

    def __init__(
        self,
        packages: list[Package],
        plan: WeavePlan,
        *,
        demo: bool = False,
    ) -> None:
        super().__init__()
        self.packages = list(packages)
        self.plan = plan
        self.demo = demo

    def compose(self) -> ComposeResult:
        attrs = [f"pkgs.{attr}" for attr in self.plan.added]
        shown = attrs[:8]
        package_text = Text()
        for attr in shown:
            package_text.append("  + ", style=w.MINT)
            package_text.append(attr, style=w.TEXT)
            package_text.append("\n")
        if len(attrs) > len(shown):
            package_text.append(f"  + {len(attrs) - len(shown)} more\n", style=w.FAINT)
        if self.plan.created_block:
            package_text.append(
                "\n  A new environment.systemPackages block will be created.\n",
                style=w.GOLD,
            )

        with Vertical(classes="modal", id="weave-prompt"):
            with Vertical(classes="modal-head"):
                yield Static("SYSTEM WEAVE", classes="eyebrow")
                yield Static("Add to your NixOS configuration?", classes="modal-title")
                yield Static(
                    Text(f"{self.plan.path}", style=w.FAINT),
                    classes="modal-subtitle",
                )
            with Vertical(classes="modal-body"):
                yield Static(package_text, id="weave-packages")
                note = Text()
                note.append("loom will back up the file, insert the packages into ")
                note.append("environment.systemPackages", style=f"bold {w.ICE}")
                note.append(", validate it, then run ")
                note.append("sudo nixos-rebuild switch", style=f"bold {w.ICE}")
                note.append(". Your profile copy stays as well.\n\n")
                if self.demo:
                    note.append(
                        "Demo mode will simulate every step. No file, profile, or "
                        "system state will be touched.",
                        style=w.GOLD,
                    )
                else:
                    note.append(
                        "This changes the system configuration for every user and "
                        "asks for your sudo password next.",
                        style=w.GOLD,
                    )
                yield Static(note, id="weave-note")
            with Horizontal(classes="modal-actions"):
                yield Button("Profile only", id="weave-skip")
                yield Button("Weave + rebuild", id="weave-go", variant="primary")

    def on_mount(self) -> None:
        self._apply_compact()
        self.query_one("#weave-go", Button).focus()

    def on_resize(self) -> None:
        self._apply_compact()

    def _apply_compact(self) -> None:
        compact = self.app.size.height < 28 or self.app.size.width < 90
        self.query_one("#weave-prompt").set_class(compact, "compact")

    def action_weave(self) -> None:
        self.dismiss(True)

    def action_skip(self) -> None:
        self.dismiss(False)

    @on(Button.Pressed, "#weave-go")
    def _weave_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_weave()

    @on(Button.Pressed, "#weave-skip")
    def _skip_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_skip()


class SudoPasswordModal(ModalScreen[str | None]):
    """Collect a sudo password without writing it anywhere."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, plan: WeavePlan) -> None:
        super().__init__()
        self.plan = plan

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal", id="sudo-modal"):
            with Vertical(classes="modal-head"):
                yield Static("ADMIN ACCESS", classes="eyebrow")
                yield Static("Authenticate to weave", classes="modal-title")
                yield Static(
                    Text(f"sudo · {self.plan.path}", style=w.FAINT),
                    classes="modal-subtitle",
                )
            with Vertical(classes="modal-body"):
                yield Input(
                    placeholder="sudo password",
                    password=True,
                    id="sudo-input",
                )
                yield Static("", id="sudo-error")
                yield Static(
                    Text(
                        "The password is sent directly to sudo on stdin and is never "
                        "logged, cached, or written to disk. It is cleared as soon as "
                        "the weave finishes.",
                        style=w.MUTED,
                    ),
                    id="sudo-note",
                )
            with Horizontal(classes="modal-actions"):
                yield Button("Cancel", id="sudo-cancel")
                yield Button("Continue", id="sudo-continue", variant="primary")

    def on_mount(self) -> None:
        self._apply_compact()
        self.query_one("#sudo-input", Input).focus()

    def on_resize(self) -> None:
        self._apply_compact()

    def _apply_compact(self) -> None:
        compact = self.app.size.height < 28 or self.app.size.width < 90
        self.query_one("#sudo-modal").set_class(compact, "compact")

    def action_cancel(self) -> None:
        self.dismiss(None)

    def _submit(self) -> None:
        field = self.query_one("#sudo-input", Input)
        value = field.value
        if not value:
            self.query_one("#sudo-error", Static).update(
                Text("Enter your sudo password, or cancel.", style=w.ROSE)
            )
            field.focus()
            return
        field.value = ""
        self.dismiss(value)

    @on(Input.Submitted, "#sudo-input")
    def _submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._submit()

    @on(Button.Pressed, "#sudo-continue")
    def _continue_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self._submit()

    @on(Button.Pressed, "#sudo-cancel")
    def _cancel_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_cancel()


class WeaveModal(ModalScreen[WeaveResult]):
    """Write the config and run nixos-rebuild with a simple progress bar."""

    BINDINGS = [
        ("escape", "close_or_stop", "Close"),
        ("c", "stop", "Stop"),
    ]

    def __init__(
        self,
        plan: WeavePlan,
        service: SystemConfigService,
        password: str,
        *,
        rebuild: bool = True,
        reduce_motion: bool = False,
    ) -> None:
        super().__init__()
        self.plan = plan
        self.service = service
        self.password = password
        self.rebuild = rebuild
        self.reduce_motion = reduce_motion
        self._running = False
        self._finished = False
        self._cancel_requested = False
        self._fraction = 0.05
        self._label = "preparing"
        self._result = WeaveResult()
        self._timer = None

    def compose(self) -> ComposeResult:
        noun = "package" if len(self.plan.added) == 1 else "packages"
        with Vertical(classes="modal", id="weave-modal"):
            with Vertical(classes="modal-head", id="weave-head"):
                yield Static("WEAVING INTO NIXOS", classes="eyebrow")
                yield Static(
                    f"Add {len(self.plan.added)} {noun} to the system",
                    classes="modal-title",
                )
                yield Static(
                    Text(str(self.plan.path), style=w.FAINT),
                    classes="modal-subtitle",
                )
            yield Static(id="weave-status")
            yield LoomMeter(id="weave-meter")
            yield RichLog(
                id="weave-log",
                classes="install-log",
                max_lines=400,
                markup=False,
                wrap=True,
                highlight=False,
                auto_scroll=True,
            )
            with Horizontal(id="weave-actions"):
                yield Button("Stop", id="weave-stop", variant="error")
                yield Button("Close", id="weave-close", variant="primary")

    def on_mount(self) -> None:
        self._apply_layout()
        self.query_one("#weave-status", Static).update(
            Text("Checking the edited configuration…", style=w.MUTED)
        )
        self.query_one("#weave-meter", LoomMeter).set_progress(0.05, "preparing")
        self.query_one("#weave-close", Button).display = False
        self.query_one("#weave-stop", Button).focus()
        if not self.reduce_motion:
            self._timer = self.set_interval(0.12, self._tick)
        self.run_weave()

    def on_resize(self) -> None:
        self._apply_layout()

    def _apply_layout(self) -> None:
        compact = self.app.size.width < 100 or self.app.size.height < 34
        self.query_one("#weave-modal", Vertical).set_class(compact, "compact")

    def _tick(self) -> None:
        if not self.is_mounted or not self._running:
            return
        if self._fraction < 0.9:
            self._fraction = min(self._fraction + 0.003, 0.9)
            self.query_one("#weave-meter", LoomMeter).set_progress(
                self._fraction, self._label
            )

    def _set_phase(self, label: str, fraction: float) -> None:
        self._label = label
        self._fraction = fraction
        self.query_one("#weave-status", Static).update(Text(label, style=w.MUTED))
        self.query_one("#weave-meter", LoomMeter).set_progress(fraction, label)

    def _log_line(self, line: str) -> None:
        try:
            log = self.query_one("#weave-log", RichLog)
        except Exception:
            return
        style = w.ROSE if any(word in line.lower() for word in ("error", "failed", "sorry")) else ""
        log.write(Text(line, style=style) if style else line)

    @work(exclusive=True, group="system-weave")
    async def run_weave(self) -> None:
        self._running = True
        result = WeaveResult(
            added=list(self.plan.added),
            path=str(self.plan.path),
        )
        log = self.query_one("#weave-log", RichLog)
        log.write(Text(f"◆ weaving {len(self.plan.added)} package(s)", style=f"bold {w.ICE}"))
        log.write(str(self.plan.path))
        try:
            ok, error = await self.service.validate(self.plan.updated)
            if not ok:
                result.failed = True
                result.messages.append(error)
                log.write(Text(error, style=w.ROSE))
                self._finish(result, "The edited configuration did not validate.")
                return

            self._set_phase("Writing the configuration with sudo…", 0.3)
            written = await self.service.write(self.plan, self.password, self._log_line)
            if self._cancel_requested or written.returncode == -2:
                result.cancelled = True
                self._finish(result, "Weave stopped before the rebuild.")
                return
            if not written.ok:
                message = written.error or "Could not write the system configuration."
                result.failed = True
                result.messages.append(message)
                log.write(Text(message, style=w.ROSE))
                self._finish(result, "The configuration was not changed.")
                return
            if self.plan.backup is not None:
                result.backup = str(self.plan.backup)
                log.write(Text(f"backup: {self.plan.backup}", style=w.FAINT))

            if not self.rebuild:
                self._finish(result, "Configuration updated. Rebuild when you are ready.")
                return

            self._set_phase("Rebuilding the system with sudo…", 0.62)
            rebuilt = await self.service.rebuild(self.password, self._log_line)
            if self._cancel_requested or rebuilt.returncode == -2:
                result.cancelled = True
                self._finish(result, "Rebuild stopped. The configuration file was updated.")
                return
            if not rebuilt.ok:
                message = rebuilt.error or "nixos-rebuild switch failed."
                result.failed = True
                result.messages.append(message)
                log.write(Text(message, style=w.ROSE))
                self._finish(
                    result,
                    "Configuration saved, but the rebuild needs attention.",
                )
                return
            result.rebuilt = True
            log.write(
                Text(
                    f"Woven into the system · {len(self.plan.added)} package(s)",
                    style=f"bold {w.MINT}",
                )
            )
            self._finish(result, "Woven into the system configuration.")
        except Exception as error:  # keep the modal readable if sudo does something odd
            result.failed = True
            result.messages.append(str(error))
            log.write(Text(f"Unexpected error: {error}", style=w.ROSE))
            self._finish(result, "The weave stopped unexpectedly.")

    def _finish(self, result: WeaveResult, message: str) -> None:
        self._running = False
        self._finished = True
        self._result = result
        self.password = ""
        if self._timer is not None:
            with contextlib.suppress(Exception):
                self._timer.stop()
            self._timer = None
        if result.cancelled:
            self.query_one("#weave-meter", LoomMeter).set_progress(
                self._fraction, "cancelled", failed=True
            )
            status = Text(
                "Weave stopped. Check the log; a completed write keeps its backup.",
                style=f"bold {w.ROSE}",
            )
        elif result.failed:
            self.query_one("#weave-meter", LoomMeter).set_progress(
                self._fraction, "needs attention", failed=True
            )
            status = Text(message, style=f"bold {w.ROSE}")
        else:
            self.query_one("#weave-meter", LoomMeter).set_progress(1.0, "complete")
            status = Text(message, style=f"bold {w.MINT}")
        self.query_one("#weave-status", Static).update(status)
        log = self.query_one("#weave-log", RichLog)
        log.write("")
        log.write(status)
        self.query_one("#weave-stop", Button).display = False
        close = self.query_one("#weave-close", Button)
        close.display = True
        close.focus()

    def action_close_or_stop(self) -> None:
        if self._running:
            self.action_stop()
            return
        self.dismiss(self._result)

    def action_stop(self) -> None:
        if not self._running:
            return
        self._cancel_requested = True
        self.query_one("#weave-status", Static).update(
            Text("Stopping… waiting for sudo to finish.", style=w.ROSE)
        )
        self.stop_operation()

    @work(exclusive=True, group="system-weave-cancel")
    async def stop_operation(self) -> None:
        await self.service.cancel()

    @on(Button.Pressed, "#weave-stop")
    def _stop_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_stop()

    @on(Button.Pressed, "#weave-close")
    def _close_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_close_or_stop()

    def on_unmount(self) -> None:
        self.password = ""
        if self._timer is not None:
            with contextlib.suppress(Exception):
                self._timer.stop()
            self._timer = None
        if self._running:
            with contextlib.suppress(RuntimeError):
                asyncio.get_running_loop().create_task(self.service.cancel())
