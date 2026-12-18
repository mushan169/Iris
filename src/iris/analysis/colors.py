"""Deterministic, opacity-weighted palette extraction in CIELAB."""

import math
from collections import defaultdict
from random import Random
from typing import NamedTuple

from PIL import Image

from iris.domain.colors import MAX_COLORS, ColorSwatch, Lab, hex_to_lab

_SAMPLE_LIMIT = 4096
_MAX_ITERATIONS = 6


class _Sample(NamedTuple):
    hex: str
    lab: Lab
    mass: int


def _histogram(image: Image.Image) -> dict[str, int]:
    # Flat illustrations can be counted exactly, regardless of their resolution.
    counts = image.getcolors(_SAMPLE_LIMIT)
    if counts is None:
        box = image.getbbox(alpha_only=True)
        if box is None:
            return {}
        left, top, right, bottom = box
        width = right - left
        area = width * (bottom - top)
        size = min(_SAMPLE_LIMIT, area)
        # One actual pixel per stratum avoids creating mixed colors at edges
        # or repeatedly picking the same phase of a stripe pattern.
        rng = Random(0)
        pixels = image.load()
        counts = []
        for index in range(size):
            offset = rng.randrange(index * area // size, (index + 1) * area // size)
            y, x = divmod(offset, width)
            counts.append((1, pixels[left + x, top + y]))
        if not any(rgba[3] for _, rgba in counts):
            # Very sparse strokes can miss every sample. The first row of
            # the alpha bounds is guaranteed to contain a visible pixel.
            with image.crop((left, top, right, top + 1)) as row:
                x = row.getbbox(alpha_only=True)[0]
                counts = [(1, row.getpixel((x, 0)))]

    masses: dict[str, int] = defaultdict(int)
    for count, (r, g, b, alpha) in counts:
        if alpha:
            masses[f"#{r:02X}{g:02X}{b:02X}"] += count * alpha
    return masses


def _centroid(group: list[_Sample]) -> Lab:
    mass = sum(s.mass for s in group)
    return (
        sum(s.lab[0] * s.mass for s in group) / mass,
        sum(s.lab[1] * s.mass for s in group) / mass,
        sum(s.lab[2] * s.mass for s in group) / mass,
    )


def _cluster(samples: list[_Sample]) -> list[_Sample]:
    if len(samples) <= MAX_COLORS:
        return samples

    # Start with the most visible color, then the largest remaining
    # contribution to squared error. Input order resolves ties by hex.
    centers = [max(samples, key=lambda s: s.mass).lab]
    while len(centers) < MAX_COLORS:
        seed = max(samples, key=lambda s: s.mass * min(math.dist(s.lab, c) for c in centers) ** 2)
        centers.append(seed.lab)

    for _ in range(_MAX_ITERATIONS):
        buckets: dict[Lab, list[_Sample]] = defaultdict(list)
        for sample in samples:
            nearest = min(centers, key=lambda c: math.dist(c, sample.lab))
            buckets[nearest].append(sample)
        groups = list(buckets.values())
        updated = [_centroid(group) for group in groups]
        if updated == centers:
            break
        centers = updated

    # Pick an observed sRGB value closest to each centroid so a swatch's
    # displayed hex value also matches the stored coordinates at tolerance 0.
    result = []
    for center, group in zip(centers, groups, strict=True):
        representative = min(group, key=lambda s: math.dist(s.lab, center))
        result.append(_Sample(representative.hex, representative.lab, sum(s.mass for s in group)))
    return result


def extract_palette(image: Image.Image) -> tuple[ColorSwatch, ...]:
    """Return up to five dominant colors by coverage, or () for a transparent image."""
    if image.mode != "RGBA":
        with image.convert("RGBA") as rgba:
            return extract_palette(rgba)
    histogram = _histogram(image)
    samples = [_Sample(code, hex_to_lab(code), mass) for code, mass in sorted(histogram.items())]
    palette = sorted(_cluster(samples), key=lambda s: (-s.mass, s.hex))
    total = sum(histogram.values())
    return tuple(ColorSwatch(s.hex, s.lab, s.mass / total) for s in palette)
