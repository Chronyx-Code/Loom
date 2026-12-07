"""Operation modal for installs, removals, and upgrades."""

from __future__ import annotations

import contextlib

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, RichLog, Static

from ..models import InstallJob, OperationResult
from ..services.progress import ProgressTracker
from ..services.runner import OperationRunner, operation_summary
from . import widgets as w
from .widgets import LoomMeter


class OperationModal(ModalScreen[OperationResult]):
    """Runs one or more jobs sequentially, with streamed output and a progress bar."""

    BINDINGS = [
        ("escape", "close_or_cancel", "Close"),
        ("c", "cancel", "Cancel"),
    ]

    def __init__(
        self,
        jobs: list[InstallJob],
        runner: OperationRunner,
        *,
        reduce_motion: bool = False,
        verified_note: str = "",
    ) -> None:
        super().__init__()
        self.jobs = list(jobs)
        self.runner = runner
        self.reduce_motion = reduce_motion
        self.verified_note = verified_note
        self._tracker = ProgressTracker(self.jobs[0].kind if self.jobs else "install")
        self._current = 0
        self._running = False
        self._finished = False
        self._cancel_requested = False
        self._result = OperationResult()
        self._timer = None

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal", id="install-modal"):
            with Vertical(classes="modal-head", id="install-head"):
                yield Static("OPERATION", classes="eyebrow")
                yield Static(id="install-title", classes="modal-title")
                yield Static(id="install-subtitle", classes="modal-subtitle")
            yield Static(id="install-status")
            yield LoomMeter(id="install-meter")
            yield RichLog(
                id="install-log",
                classes="install-log",
                max_lines=300,
                markup=False,
                wrap=True,
                highlight=False,
                auto_scroll=True,
            )
            with Horizontal(id="install-actions"):
                yield Button("Cancel", id="install-cancel", variant="error")
                yield Button("Close", id="install-close", variant="primary")

    def on_mount(self) -> None:
        self._apply_layout()
        self._render_header()
        self.query_one("#install-status", Static).update(
            Text("Preparing the operation…", style=w.MUTED)
        )
        self._update_progress()
        if not self.reduce_motion:
            self._timer = self.set_interval(0.08, self._tick)
        self.query_one("#install-close", Button).display = False
        self.query_one("#install-cancel", Button).focus()
        if self.jobs:
            self.run_jobs()

    def on_resize(self) -> None:
        self._apply_layout()

    def _apply_layout(self) -> None:
        compact = self.app.size.width < 100 or self.app.size.height < 34
        self.query_one("#install-modal", Vertical).set_class(compact, "compact")

    # UI helpers --------------------------------------------------------------

    def _render_header(self) -> None:
        if not self.jobs:
            return
        job = self.jobs[self._current]
        total = len(self.jobs)
        title = job.title if total == 1 else f"{job.title}  ({self._current + 1} of {total})"
        self.query_one("#install-title", Static).update(title)
        subtitle = job.subtitle or "nix profile"
        self.query_one("#install-subtitle", Static).update(
            Text(w.shorten(subtitle, 96), style=w.FAINT)
        )

    def _update_progress(self) -> None:
        total = max(1, len(self.jobs))
        fraction = (self._current + self._tracker.fraction) / total
        self.query_one("#install-meter", LoomMeter).set_progress(fraction, self._tracker.label)

    def _tick(self) -> None:
        if not self.is_mounted or not self._running:
            return
        self._tracker.pulse()
        self._update_progress()

    def _status_line(self, line: str) -> None:
        color = w.ROSE if any(word in line.lower() for word in ("error", "failed")) else w.MUTED
        self.query_one("#install-status", Static).update(Text(w.shorten(line, 120), style=color))

    # Operation ---------------------------------------------------------------

    @work(exclusive=True, group="operation")
    async def run_jobs(self) -> None:
        self._running = True
        result = OperationResult(
            kind=self.jobs[0].kind if self.jobs else "install",
            jobs=len(self.jobs),
        )
        log = self.query_one("#install-log", RichLog)
        try:
            if self.verified_note:
                log.write(Text(f"✓ {self.verified_note}", style=w.MINT))
            for index, job in enumerate(self.jobs):
                if self._cancel_requested:
                    result.cancelled = True
                    break
                self._current = index
                self._tracker = ProgressTracker(job.kind)
                self._render_header()
                log.write(Text(f"◆ {job.title}", style=f"bold {w.ICE}"))
                self._update_progress()

                success = False
                cancelled = False
                failure = ""
                async for event in self.runner.stream(job):
                    if event.kind == "line":
                        log.write(event.text)
                        self._status_line(event.text)
                        if self._tracker.observe(event.text):
                            self._update_progress()
                    elif event.kind == "error":
                        log.write(Text(event.text, style=w.ROSE))
                        result.messages.append(event.text)
                        failure = event.text
                    elif event.kind == "done":
                        if event.cancelled or self._cancel_requested:
                            cancelled = True
                            self._tracker.fail()
                        elif event.returncode == 0:
                            success = True
                            self._tracker.complete()
                            result.succeeded += 1
                            if job.package is not None:
                                result.packages.append(job.package)
                            if job.element:
                                result.elements.append(job.element)
                        else:
                            failure = failure or f"{job.title} failed (exit code {event.returncode})."
                            result.messages.append(failure)
                        self._update_progress()

                if cancelled:
                    result.cancelled = True
                    log.write(Text("Operation cancelled by you.", style=w.ROSE))
                    break
                if not success:
                    result.failed += 1
                    if failure:
                        log.write(Text(failure, style=w.ROSE))
                if index < len(self.jobs) - 1:
                    log.write("")
        except Exception as error:  # keep the modal usable if something odd happens
            result.failed = max(1, result.failed)
            result.messages.append(str(error))
            log.write(Text(f"Unexpected error: {error}", style=w.ROSE))
        self._finish(result)

    def _finish(self, result: OperationResult) -> None:
        self._running = False
        self._finished = True
        self._result = result
        if self._timer is not None:
            with contextlib.suppress(Exception):
                self._timer.stop()
            self._timer = None

        if result.cancelled:
            status = Text("Cancelled. Your profile is unchanged by unfinished work.", style=f"bold {w.ROSE}")
            self.query_one("#install-meter", LoomMeter).set_progress(
                self._tracker.fraction, "cancelled", failed=True
            )
        elif result.failed:
            status = Text(
                f"{result.succeeded} succeeded · {result.failed} failed"
                + (f" · {result.messages[-1]}" if result.messages else ""),
                style=f"bold {w.ROSE}",
            )
            self.query_one("#install-meter", LoomMeter).set_progress(
                self._tracker.fraction, "needs attention", failed=True
            )
        else:
            status = Text(
                operation_summary(result),
                style=f"bold {w.MINT}",
            )
            self.query_one("#install-meter", LoomMeter).set_progress(1.0, "complete")

        self.query_one("#install-status", Static).update(status)
        self.query_one("#install-cancel", Button).display = False
        close_button = self.query_one("#install-close", Button)
        close_button.display = True
        close_button.focus()
        log = self.query_one("#install-log", RichLog)
        log.write("")
        log.write(status)

    # Actions -----------------------------------------------------------------

    def action_close_or_cancel(self) -> None:
        if self._running:
            self.cancel_operation()
            return
        self.dismiss(self._result)

    def action_cancel(self) -> None:
        if self._running:
            self.cancel_operation()

    @work(exclusive=True, group="cancel")
    async def cancel_operation(self) -> None:
        if not self._running:
            return
        self._cancel_requested = True
        self.query_one("#install-status", Static).update(
            Text("Cancelling… waiting for nix to stop.", style=w.ROSE)
        )
        await self.runner.cancel()

    @on(Button.Pressed, "#install-cancel")
    def _cancel_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_cancel()

    @on(Button.Pressed, "#install-close")
    def _close_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_close_or_cancel()

    def on_unmount(self) -> None:
        if self._timer is not None:
            with contextlib.suppress(Exception):
                self._timer.stop()
            self._timer = None
