"""Perceptual color coordinates for palettes and inclusive ΔE76 filters."""

import math
import re
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from iris.domain.library import LibraryError

MAX_COLORS = 5
Lab = tuple[float, float, float]


class InvalidPaletteError(LibraryError):
    """A derived palette needs to be recomputed from the original."""


def _normalize(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch("#[0-9a-fA-F]{6}", value):
        raise ValueError("颜色须采用 #RRGGBB 格式。")
    return value.upper()


def _linear(code: int) -> float:
    v = code / 255
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _lab_component(value: float) -> float:
    delta = 6 / 29
    return math.cbrt(value) if value > delta**3 else value / (3 * delta**2) + 4 / 29


def hex_to_lab(hex: str) -> Lab:
    """Convert 8-bit sRGB via linear RGB and XYZ, relative to D65 white."""
    rgb = bytes.fromhex(_normalize(hex)[1:])
    r, g, b = map(_linear, rgb)
    x = _lab_component((0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047)
    y = _lab_component(0.2126729 * r + 0.7151522 * g + 0.0721749 * b)
    z = _lab_component((0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883)
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


@dataclass(frozen=True, slots=True)
class ColorSwatch:
    hex: str
    lab: Lab
    weight: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "hex", _normalize(self.hex))
        if type(self.weight) not in (float, int) or not 0 < self.weight <= 1:
            raise ValueError("颜色占比须大于 0 且不超过 1。")
        if (
            not isinstance(self.lab, tuple) or len(self.lab) != 3
            or any(type(v) not in (int, float) or not -128 <= v <= 128 for v in self.lab)
            or math.dist(self.lab, hex_to_lab(self.hex)) > 1e-6
        ):
            raise ValueError("色板的 Lab 坐标与颜色不符。")


@dataclass(frozen=True, slots=True)
class ColorFilter:
    hex: str
    tolerance: float = 15.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "hex", _normalize(self.hex))
        if type(self.tolerance) not in (float, int) or not 0 <= self.tolerance <= 100:
            raise ValueError("颜色容差须在 0 到 100 之间。")

    @property
    def lab(self) -> Lab:
        return hex_to_lab(self.hex)


class PaletteRepository(Protocol):
    def get(self, asset_id: UUID) -> tuple[ColorSwatch, ...] | None: ...

    def save(self, asset_id: UUID, colors: tuple[ColorSwatch, ...]) -> None: ...

    def pending(self) -> tuple[UUID, ...]: ...

    def counts(self) -> tuple[int, int]: ...
