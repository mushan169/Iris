"""Read-only lightness studies of upright sRGB images and selections."""

from bisect import bisect_right
from collections.abc import Iterator
from concurrent.futures import CancelledError
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise, product
from math import fsum
from threading import Event
from typing import Literal, NamedTuple

from PIL import Image

from iris.domain.colors import rgb_lightness

type LightnessMode = Literal["gray", "three", "five"]
_THIRDS = (100 / 3, 200 / 3)
_FIFTHS = (20, 40, 60, 80)
_BLOCK = 4096


class ToneAreas(NamedTuple):
    """Fractions of visible area, always classified by the three original L* bands."""

    dark: float
    mid: float
    light: float


@dataclass(frozen=True, slots=True)
class LightnessStats:
    """Unquantized means on a 0–100 scale. Empty cells or images have no value."""

    mean: float | None
    areas: ToneAreas | None
    grid: tuple[float | None, ...]  # Nine cells, row-major from top left.


def _gray_code(value: float) -> int:
    # Invert CIELAB L* to relative Y, then encode a neutral sRGB pixel.
    y = ((value + 16) / 116) ** 3 if value > 8 else value * (3 / 29) ** 3
    encoded = 12.92 * y if y <= 0.0031308 else 1.055 * y ** (1 / 2.4) - 0.055
    return round(255 * encoded)


_THREE_GRAY = tuple(map(_gray_code, (0, 50, 100)))
_FIVE_GRAY = tuple(map(_gray_code, (0, 25, 50, 75, 100)))


def _tone(value: float, mode: LightnessMode) -> tuple[int, int]:
    # Classify before display rounding. An exact boundary belongs to the brighter band.
    band = bisect_right(_THIRDS, value)
    if mode == "three":
        return band, _THREE_GRAY[band]
    if mode == "five":
        return band, _FIVE_GRAY[bisect_right(_FIFTHS, value)]
    return band, _gray_code(value)


def _thirds(length: int) -> Iterator[tuple[int, int]]:
    # Assign pixels by their centres so odd sizes and mirror images split symmetrically.
    side = (length + 1) // 3
    return pairwise((0, side, length - side, length))


def _spans(rows: tuple[int, int], cols: tuple[int, int]) -> Iterator[tuple[int, range]]:
    """Bound temporary sums and cancellation latency even for a single very wide row."""
    left, right = cols
    if left == right:
        return
    for y in range(*rows):
        for start in range(left, right, _BLOCK):
            yield y, range(start, min(start + _BLOCK, right))


def analyze_lightness(
    image: Image.Image, mode: LightnessMode = "gray", *, cancel: Event | None = None,
) -> tuple[Image.Image, LightnessStats]:
    """Return a new RGBA image and exact coverage statistics. The caller owns the result."""
    if mode not in ("gray", "three", "five"):
        raise ValueError("明度模式须为灰度、三阶或五阶。")
    if not image.width or not image.height:
        raise ValueError("无法分析空尺寸图片。")
    if cancel is not None and cancel.is_set():
        raise CancelledError
    if image.mode != "RGBA":
        with image.convert("RGBA") as rgba:
            return analyze_lightness(rgba, mode, cancel=cancel)

    @lru_cache(maxsize=4096)
    def sample(r: int, g: int, b: int) -> tuple[float, int, int]:
        value = rgb_lightness(r, g, b)
        band, code = _tone(value, mode)
        return value, band, code

    pixels = image.load()
    width, height = image.size
    gray = bytearray(width * height)
    masses = [0, 0, 0]
    grid: list[float | None] = []
    totals: list[float] = []
    for rows, cols in product(_thirds(height), _thirds(width)):
        weight = 0
        total = 0.0
        for y, columns in _spans(rows, cols):
            if cancel is not None and cancel.is_set():
                raise CancelledError
            offset = y * width
            terms = []
            for x in columns:
                r, g, b, alpha = pixels[x, y]
                if alpha:
                    value, band, code = sample(r, g, b)
                    gray[offset + x] = code
                    masses[band] += alpha
                    weight += alpha
                    terms.append(value * alpha)
            total += fsum(terms)
        totals.append(total)
        grid.append(total / weight if weight else None)

    if cancel is not None and cancel.is_set():
        raise CancelledError
    mass = sum(masses)
    areas = ToneAreas(*(n / mass for n in masses)) if mass else None
    stats = LightnessStats(fsum(totals) / mass if mass else None, areas, tuple(grid))
    with Image.frombuffer("L", image.size, gray, "raw", "L", 0, 1) as tone, image.getchannel("A") as alpha:
        return Image.merge("RGBA", (tone, tone, tone, alpha)), stats
