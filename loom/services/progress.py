"""Heuristics that turn Nix output into friendly progress phases."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Phase:
    key: str
    label: str
    fraction: float


PHASES: dict[str, tuple[Phase, ...]] = {
    "install": (
        Phase("resolve", "Resolving package", 0.08),
        Phase("fetch", "Fetching from cache.nixos.org", 0.28),
        Phase("build", "Building", 0.62),
        Phase("link", "Weaving into your profile", 0.88),
        Phase("done", "Woven in", 1.0),
    ),
    "remove": (
        Phase("resolve", "Finding profile element", 0.15),
        Phase("remove", "Unweaving", 0.55),
        Phase("link", "Updating profile", 0.86),
        Phase("done", "Removed", 1.0),
    ),
    "upgrade": (
        Phase("resolve", "Checking profile packages", 0.12),
        Phase("fetch", "Fetching updates", 0.35),
        Phase("build", "Building updates", 0.65),
        Phase("link", "Reweaving profile", 0.9),
        Phase("done", "Profile upgraded", 1.0),
    ),
}

RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"deprecated alias|warning:", re.IGNORECASE), "warning"),
    (re.compile(r"error|failed|cannot|not found", re.IGNORECASE), "error"),
    (re.compile(r"evaluating|resolving|fetching the flake", re.IGNORECASE), "resolve"),
    (re.compile(r"will be fetched|downloading|copying path|fetching", re.IGNORECASE), "fetch"),
    (re.compile(r"building|unpacking|compiling", re.IGNORECASE), "build"),
    (re.compile(r"adding|installing|removing|upgrading|linking|profile updated", re.IGNORECASE), "link"),
)


@dataclass(slots=True)
class ProgressTracker:
    kind: str
    phase_index: int = 0
    fraction: float = 0.0
    label: str = ""
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        phases = PHASES.get(self.kind, PHASES["install"])
        self.label = phases[0].label
        self.fraction = phases[0].fraction

    @property
    def phases(self) -> tuple[Phase, ...]:
        return PHASES.get(self.kind, PHASES["install"])

    def observe(self, line: str) -> bool:
        """Update progress from an output line. Returns True if phase changed."""

        lowered = line.lower()
        if "error" in lowered or "failed" in lowered:
            self.errors.append(line)
        elif "warning" in lowered:
            self.warnings.append(line)
        kind = ""
        for pattern, name in RULES:
            if pattern.search(line):
                kind = name
                break
        if kind in ("warning", "error") or not kind:
            return False
        phases = self.phases
        target = next((index for index, phase in enumerate(phases) if phase.key == kind), None)
        if target is None:
            return False
        changed = False
        if target > self.phase_index:
            self.phase_index = target
            self.fraction = max(self.fraction, phases[target].fraction - 0.08)
            self.label = phases[target].label
            changed = True
        elif phases[target].fraction > self.fraction:
            self.fraction = max(self.fraction, min(phases[target].fraction - 0.08, 0.92))
            changed = True
        return changed

    def complete(self) -> None:
        phases = self.phases
        self.phase_index = len(phases) - 1
        self.fraction = 1.0
        self.label = phases[-1].label

    def fail(self) -> None:
        self.label = "Something went wrong"

    def pulse(self) -> float:
        """Increment the bar slightly while work continues without new phases."""

        if 0.1 < self.fraction < 0.9:
            self.fraction = min(self.fraction + 0.003, 0.92)
        return self.fraction
