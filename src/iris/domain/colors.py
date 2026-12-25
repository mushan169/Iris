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


def normalize_hex(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch("#[0-9a-fA-F]{6}", value):
        raise ValueError("颜色须采用 #RRGGBB 格式。")
    return value.upper()


def _linear(code: int) -> float:
    v = code / 255
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


_LINEAR = tuple(_linear(code) for code in range(256))


def _lab_component(value: float) -> float:
    delta = 6 / 29
    return math.cbrt(value) if value > delta**3 else value / (3 * delta**2) + 4 / 29


def _lab_y(r: float, g: float, b: float) -> float:
    return _lab_component(0.2126729 * r + 0.7151522 * g + 0.0721749 * b)


def rgb_lightness(red: int, green: int, blue: int) -> float:
    """CIELAB L* for an 8-bit sRGB pixel, using the same D65 white as the palette."""
    return 116 * _lab_y(_LINEAR[red], _LINEAR[green], _LINEAR[blue]) - 16


def hex_to_lab(hex: str) -> Lab:
    """Convert 8-bit sRGB via linear RGB and XYZ, relative to D65 white."""
    rgb = bytes.fromhex(normalize_hex(hex)[1:])
    r, g, b = (_LINEAR[channel] for channel in rgb)
    x = _lab_component((0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047)
    y = _lab_y(r, g, b)
    z = _lab_component((0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883)
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


@dataclass(frozen=True, slots=True)
class ColorSwatch:
    hex: str
    lab: Lab
    weight: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "hex", normalize_hex(self.hex))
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
        object.__setattr__(self, "hex", normalize_hex(self.hex))
        if type(self.tolerance) not in (float, int) or not 0 <= self.tolerance <= 100:
            raise ValueError("颜色容差须在 0 到 100 之间。")

    @property
    def lab(self) -> Lab:
        return hex_to_lab(self.hex)


@dataclass(frozen=True, slots=True)
class ColorRange:
    """A color filter with inclusive bounds on its share of the whole visible image."""

    color: ColorFilter
    min_weight: float = 0.0
    max_weight: float = 1.0

    def __post_init__(self) -> None:
        if not isinstance(self.color, ColorFilter):
            raise ValueError("请指定有效的颜色和容差。")
        if (
            type(self.min_weight) not in (float, int)
            or type(self.max_weight) not in (float, int)
            or not 0 <= self.min_weight <= self.max_weight <= 1
        ):
            raise ValueError("占比必须在 0 到 1 之间，且下限不能超过上限。")


def validate_color_ranges(ranges: tuple[ColorRange, ...]) -> None:
    """An empty tuple means no combination. Each condition needs its own swatch."""
    if not isinstance(ranges, tuple) or (ranges and not 2 <= len(ranges) <= MAX_COLORS):
        raise ValueError("多色检索请选择 2 到 5 种颜色。")
    if any(not isinstance(item, ColorRange) for item in ranges):
        raise ValueError("请为每种颜色指定有效的占比条件。")
    if math.fsum(item.min_weight for item in ranges) > 1:
        raise ValueError("各颜色的占比下限之和不能超过 100%。")


@dataclass(frozen=True, slots=True)
class ColorPairHit:
    asset_id: UUID
    first: ColorSwatch
    second: ColorSwatch


@dataclass(frozen=True, slots=True)
class ColorPairPage:
    items: tuple[ColorPairHit, ...]
    total: int
    pending: int


class PaletteRepository(Protocol):
    def get(self, asset_id: UUID) -> tuple[ColorSwatch, ...] | None: ...

    def save(self, asset_id: UUID, colors: tuple[ColorSwatch, ...]) -> None: ...

    def pending(self) -> tuple[UUID, ...]: ...

    def counts(self) -> tuple[int, int]: ...

    def search_pair(
        self, first: ColorRange, second: ColorRange, *, offset: int, limit: int,
    ) -> ColorPairPage: ...
