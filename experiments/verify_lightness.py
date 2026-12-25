"""Check M7-06 on synthetic images using direct sRGB arithmetic and exhaustive pixel counts."""

from bisect import bisect_right
from collections.abc import Iterator
from math import fsum, isfinite
from random import Random
from struct import iter_unpack
from time import perf_counter
from typing import NamedTuple

from PIL import Image

_MODES = ("gray", "three", "five")
_THREE = (0, 119, 255)
_FIVE = (0, 59, 119, 185, 255)


class Reference(NamedTuple):
    images: tuple[bytearray, ...]
    mean: float | None
    areas: tuple[float, ...] | None
    grid: tuple[float | None, ...]


def samples() -> Iterator[tuple[str, Image.Image]]:
    yield "ramp", Image.frombytes("L", (256, 1), bytes(range(256))).convert("RGBA")
    stripes = bytes(g for g in (20, 68, 119, 170, 230) for _ in range(7))
    yield "five-bars", Image.frombytes("L", (35, 9), stripes * 9).convert("RGBA")
    with Image.new("RGBA", (14, 11), "black") as halves:
        halves.paste("white", (0, 0, 7, 11))
        yield "white-left", halves.copy()
        yield "white-right", halves.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    yield "empty", Image.new("RGBA", (7, 5), (255, 60, 90, 0))
    yield "one-pixel", Image.new("RGBA", (1, 1), (0, 0, 255, 1))
    sparse = Image.new("RGBA", (7, 5), (100, 255, 100, 0))
    sparse.putpixel((0, 0), (255, 0, 0, 255))
    sparse.putpixel((1, 1), (0, 255, 0, 128))
    sparse.putpixel((6, 4), (0, 0, 255, 64))
    yield "sparse", sparse
    yield "noise", Image.frombytes("RGBA", (641, 359), Random(706).randbytes(641 * 359 * 4))


def _linear(code: int) -> float:
    return code / (255 * 12.92) if code <= 10 else ((code + 14.025) / 269.025) ** 2.4


def _cuts(steps: int) -> list[float]:
    # Invert L* at the interior thresholds, all above the linear toe, and compare Y directly.
    return [((100 * i / steps + 16) / 116) ** 3 for i in range(1, steps)]


def reference(image: Image.Image) -> Reference:
    images = tuple(bytearray() for _ in _MODES)
    three, five = _cuts(3), _cuts(5)
    # Rounding the two boundary coordinates to the nearest pixel edge is symmetric.
    cols = [round(i * image.width / 3) for i in (1, 2)]
    rows = [round(i * image.height / 3) for i in (1, 2)]
    terms: list[list[float]] = [[] for _ in range(9)]
    masses, bands = [0] * 9, [0] * 3
    for index, (r, g, b, alpha) in enumerate(iter_unpack("4B", image.tobytes())):
        if not alpha:
            for out in images:
                out.extend(bytes(4))
            continue
        y = fsum((2126729 * _linear(r), 7151522 * _linear(g), 721749 * _linear(b))) / 10_000_000
        level = 24389 * y / 27 if y <= 216 / 24389 else 116 * y ** (1 / 3) - 16
        gray = round(255 * (12.92 * y if y <= 0.0031308 else 1.055 * y ** (1 / 2.4) - 0.055))
        band = bisect_right(three, y)
        for out, code in zip(images, (gray, _THREE[band], _FIVE[bisect_right(five, y)]), strict=True):
            out.extend((code, code, code, alpha))
        row, col = divmod(index, image.width)
        cell = 3 * bisect_right(rows, row) + bisect_right(cols, col)
        terms[cell].append(alpha * level)
        masses[cell] += alpha
        bands[band] += alpha
    total = sum(masses)
    sums = list(map(fsum, terms))
    grid = tuple(s / m if m else None for s, m in zip(sums, masses, strict=True))
    areas = tuple(b / total for b in bands) if total else None
    return Reference(images, fsum(sums) / total if total else None, areas, grid)


def _difference(actual: float | None, expected: float | None) -> float:
    if actual is None or expected is None:
        return 0.0 if actual == expected else float("inf")
    return abs(actual - expected) if isfinite(actual) else float("inf")


def verify(name: str, image: Image.Image) -> None:
    from iris.analysis.lightness import analyze_lightness

    original = image.tobytes()
    expected = reference(image)
    times = []
    largest = 0.0
    for mode, pixels in zip(_MODES, expected.images, strict=True):
        start = perf_counter()
        result, stats = analyze_lightness(image, mode)
        with result:
            times.append(round(1000 * (perf_counter() - start), 2))
            if result.size != image.size or result.mode != "RGBA" or result.tobytes() != pixels:
                raise RuntimeError(f"{name} {mode} RGBA output differs from the independent conversion")
        if image.tobytes() != original:
            raise RuntimeError(f"{name} {mode} modified its input")
        if stats.areas != expected.areas:
            raise RuntimeError(f"{name} {mode} area shares {stats.areas} differ from {expected.areas}")
        largest = max(largest, _difference(stats.mean, expected.mean), *(
            _difference(a, e) for a, e in zip(stats.grid, expected.grid, strict=True)
        ))
        if largest > 1e-9:
            raise RuntimeError(f"{name} {mode} mean or grid error {largest}")
    print(f"{name} {image.size} max_L_error={largest:.3g} areas={expected.areas} ms={times}")
    if name in ("white-left", "white-right", "sparse"):
        print("  grid", expected.grid)


def main() -> None:
    print("Modes", _MODES)
    for name, image in samples():
        with image:
            verify(name, image)


if __name__ == "__main__":
    main()
