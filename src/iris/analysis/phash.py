"""Versioned 64-bit perceptual hashes and bounded, exact Hamming-radius matching."""

import math
from collections import defaultdict, deque
from collections.abc import Callable
from heapq import merge
from itertools import batched, chain, islice
from statistics import median
from threading import Event
from uuid import UUID

from PIL import Image

from iris.domain.duplicates import DuplicatePair

_SIDE = 32
_STRUCTURED = 1 << 63
# First eight rows of the orthonormal DCT-II basis, applied in both dimensions.
_BASIS = tuple(
    tuple(
        math.cos(math.pi * frequency * (2 * x + 1) / (2 * _SIDE))
        * math.sqrt((2 if frequency else 1) / _SIDE)
        for x in range(_SIDE)
    )
    for frequency in range(8)
)


def _flat_hash(rgb: Image.Image) -> bytes:
    # Near-constant luminance has no reliable AC coefficients. Reserve a separate
    # family for it. Each channel gets 21 bits so nearby intensities stay close.
    with rgb.resize((1, 1), Image.Resampling.BOX) as average:
        result = 0
        for channel in average.getpixel((0, 0)):
            level = round(channel * 21 / 255)
            result = (result << 21) | ((1 << level) - 1)
    return result.to_bytes(8)


def phash(image: Image.Image) -> bytes:
    """Fingerprint EXIF-corrected pixels. Ignore hidden RGB by compositing on white."""
    if image.mode != "RGBA":
        with image.convert("RGBA") as rgba:
            return phash(rgba)
    with image.resize((_SIDE, _SIDE), Image.Resampling.LANCZOS) as small:
        with Image.new("RGB", small.size, "white") as rgb:
            rgb.paste(small, mask=small)
            gray = rgb.convert("L").tobytes()
            if max(gray) - min(gray) <= 3:
                return _flat_hash(rgb)

    rows = [tuple(math.sumprod(row, basis) for basis in _BASIS) for row in batched(gray, _SIDE)]
    columns = tuple(zip(*rows, strict=True))
    # Drop the DC term, and quantize weak coefficients to stabilize ties after
    # resizing or JPEG compression, especially in symmetric compositions.
    ac = [
        round(math.sumprod(column, basis))
        for y, basis in enumerate(_BASIS)
        for x, column in enumerate(columns) if x or y
    ]
    center = median(ac)
    return (_STRUCTURED | sum(1 << i for i, value in enumerate(ac) if value > center)).to_bytes(8)


def nearest_pairs(
    hashes: tuple[tuple[UUID, bytes], ...], threshold: int, limit: int, *,
    cancel: Event | None = None, on_progress: Callable[[int, int], None] | None = None,
) -> tuple[tuple[DuplicatePair, ...], int]:
    """Count every qualifying pair once. Retain only the first limit per distance."""
    groups: dict[int, deque[UUID]] = defaultdict(deque)
    ordered = sorted(hashes)
    for asset_id, digest in ordered:
        groups[int.from_bytes(digest)].append(asset_id)

    # With at most seven flipped bits, at least one of eight bytes is unchanged.
    # Wider radii use a direct scan of the remaining distinct fingerprints.
    index: list[dict[int, set[int]]] = []
    if threshold < 8:
        index = [defaultdict(set) for _ in range(8)]
        for value in groups:
            for band, byte in zip(index, value.to_bytes(8), strict=True):
                band[byte].add(value)

    best: list[list[DuplicatePair]] = [[] for _ in range(threshold + 1)]
    total = 0
    interval = max(1, len(ordered) // 200)
    for n, (left, digest) in enumerate(ordered, 1):
        if cancel is not None and cancel.is_set():
            return (), 0
        value = int.from_bytes(digest)
        groups[value].popleft()
        if not groups[value]:
            del groups[value]
            for band, byte in zip(index, digest):
                band[byte].remove(value)

        candidates = (
            set().union(*(band[byte] for band, byte in zip(index, digest, strict=True)))
            if index else groups.keys()
        )
        matches: dict[int, list[deque[UUID]]] = defaultdict(list)
        for other in candidates:
            delta = value ^ other
            distance = delta.bit_count()
            if distance <= threshold and not delta & _STRUCTURED:
                total += len(groups[other])
                if len(best[distance]) < limit:
                    matches[distance].append(groups[other])
        for distance, queues in matches.items():
            bucket = best[distance]
            for right in islice(merge(*queues), limit - len(bucket)):
                bucket.append(DuplicatePair(left, right, distance))
        if on_progress and (n % interval == 0 or n == len(ordered)):
            on_progress(n, len(ordered))
    return tuple(islice(chain.from_iterable(best), limit)), total
