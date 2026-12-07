"""loom's Nocturne palette: warm charcoal, bone text, amber thread.

The interface is built from a small set of semantic colours. ``widgets.py``
uses them for Rich text, while ``LoomApp`` registers the same values as a
Textual theme for CSS. Keeping both in one place means the stylesheet can
never drift from the rendered package rows.
"""

from __future__ import annotations

from dataclasses import dataclass

from textual.theme import Theme

THEME_NAME = "loom"


def _rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _hex(rgb: tuple[float, float, float]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, round(c))) for c in rgb))


def blend(start: str, end: str, position: float) -> str:
    """Mix two hex colours, ``position`` being the weight of ``end``."""

    position = max(0.0, min(1.0, position))
    a = _rgb(start)
    b = _rgb(end)
    return _hex(tuple(a[i] + (b[i] - a[i]) * position for i in range(3)))


@dataclass(frozen=True, slots=True)
class Palette:
    """One coherent set of semantic colours."""

    bg: str
    chrome: str
    sidebar: str
    surface: str
    surface_alt: str
    text: str
    bright: str
    muted: str
    faint: str
    ghost: str
    accent: str
    accent_bright: str
    secondary: str
    secondary_bright: str
    success: str
    warning: str
    error: str
    border: str
    border_strong: str
    selection: str
    selection_focus: str
    track: str
    input_bg: str

    def tokens(self) -> dict[str, str]:
        """CSS variables shared by the theme and its widgets."""

        return {
            "loom-bg": self.bg,
            "loom-chrome": self.chrome,
            "loom-sidebar": self.sidebar,
            "loom-surface": self.surface,
            "loom-surface-alt": self.surface_alt,
            "loom-text": self.text,
            "loom-bright": self.bright,
            "loom-muted": self.muted,
            "loom-faint": self.faint,
            "loom-ghost": self.ghost,
            "loom-accent": self.accent,
            "loom-accent-bright": self.accent_bright,
            "loom-secondary": self.secondary,
            "loom-secondary-bright": self.secondary_bright,
            "loom-success": self.success,
            "loom-warning": self.warning,
            "loom-error": self.error,
            "loom-border": self.border,
            "loom-border-strong": self.border_strong,
            "loom-selection": self.selection,
            "loom-selection-focus": self.selection_focus,
            "loom-track": self.track,
            "loom-input-bg": self.input_bg,
            "loom-chip-bg": blend(self.surface, self.accent, 0.16),
            "loom-chip-text": self.accent_bright,
            "loom-success-bg": blend(self.surface, self.success, 0.18),
            "loom-warning-bg": blend(self.surface, self.warning, 0.18),
            "loom-error-bg": blend(self.surface, self.error, 0.18),
            "loom-button-bg": self.surface_alt,
            "loom-button-border": self.border_strong,
            "loom-button-hover": blend(self.surface_alt, self.accent, 0.10),
            "loom-primary-bg": blend(self.surface, self.accent, 0.24),
            "loom-primary-border": self.accent,
            "loom-primary-text": self.bright,
            "loom-scrollbar-bg": blend(self.bg, self.surface, 0.45),
            "loom-scrollbar": self.border_strong,
            "loom-scrollbar-hover": self.accent,
        }

    def theme(self) -> Theme:
        return Theme(
            name=THEME_NAME,
            primary=self.accent,
            secondary=self.secondary,
            warning=self.warning,
            error=self.error,
            success=self.success,
            accent=self.accent,
            foreground=self.text,
            background=self.bg,
            surface=self.surface,
            panel=self.surface,
            dark=True,
            variables=self.tokens(),
        )


PALETTE = Palette(
    bg="#0b0c0f",
    chrome="#0d0f13",
    sidebar="#090a0d",
    surface="#121419",
    surface_alt="#191c22",
    text="#d9d4c7",
    bright="#f3ecdd",
    muted="#a09a8e",
    faint="#756f65",
    ghost="#4b4740",
    accent="#e0a458",
    accent_bright="#f6c177",
    secondary="#9db8a8",
    secondary_bright="#c1d8ca",
    success="#7fb99a",
    warning="#e0a458",
    error="#d97b70",
    border="#2a2d34",
    border_strong="#454a54",
    selection="#262218",
    selection_focus="#332a1a",
    track="#272a31",
    input_bg="#0e1014",
)

__all__ = ["PALETTE", "Palette", "THEME_NAME", "blend"]
