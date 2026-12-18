"""Perceptual matching is exact within each 64-bit fingerprint family."""

from io import BytesIO
from itertools import combinations
from random import Random
from threading import Event
from uuid import UUID

import pytest
from PIL import Image, ImageDraw

from iris.analysis.phash import nearest_pairs, phash


def distance(a: bytes, b: bytes) -> int:
    return (int.from_bytes(a) ^ int.from_bytes(b)).bit_count()


def test_dct_handles_jpeg_and_resizing_but_separates_mirrored_layout() -> None:
    with Image.new("RGB", (300, 300), "white") as image:
        draw = ImageDraw.Draw(image)
        draw.rectangle((60, 86, 120, 196), "red")
        draw.ellipse((155, 160, 263, 290), "green")
        draw.polygon([(250, 5), (90, 10), (290, 110)], "blue")
        data = image.tobytes()
        digest = phash(image)
        assert len(digest) == 8 and digest[0] & 128
        assert digest == phash(image)
        assert image.mode == "RGB" and image.tobytes() == data
        assert distance(digest, phash(image.resize((80, 80)))) <= 6
        encoded = BytesIO()
        image.save(encoded, "JPEG", quality=70)
        with Image.open(encoded) as jpeg:
            assert distance(digest, phash(jpeg)) <= 6
        assert distance(digest, phash(image.transpose(Image.Transpose.FLIP_LEFT_RIGHT))) > 16


def test_alpha_and_flat_images_keep_color_information() -> None:
    red = phash(Image.new("RGBA", (1, 1), "red"))
    assert not red[0] & 128
    assert red == phash(Image.new("RGB", (240, 50), "#FE0000"))
    assert distance(red, phash(Image.new("RGB", (1, 1), "green"))) > 16
    white = phash(Image.new("RGB", (1, 1), "white"))
    with Image.new("RGBA", (96, 96), (0, 0, 255, 0)) as hidden:
        assert phash(hidden) == white
        hidden.paste("black", (25, 25, 50, 88))
        with Image.new("RGB", hidden.size, "white") as visible:
            visible.paste("black", (25, 25, 50, 88))
            assert phash(hidden) == phash(visible)


@pytest.mark.parametrize("threshold", [0, 1, 6, 7, 8, 16])
def test_nearest_matches_exhaustive_oracle_at_both_sides_of_index_cutoff(threshold: int) -> None:
    rng = Random(42)
    rows = []
    for _ in range(12):
        base = rng.getrandbits(63)
        # Include ties, cross-family lookalikes, and changes in every byte.
        for diff in (0, 0, 1, 7, 8, 16, 17):
            mask = sum(1 << i for i in rng.sample(range(63), diff))
            rows.append((UUID(int=len(rows)), (base ^ mask).to_bytes(8)))
        rows.append((UUID(int=len(rows)), (base | 1 << 63).to_bytes(8)))
        rows.append((UUID(int=len(rows)), (base ^ 0x0101010101010101).to_bytes(8)))
    expected = sorted(
        (distance(a, b), left, right)
        for (left, a), (right, b) in combinations(rows, 2)
        if not (a[0] ^ b[0]) & 128 and distance(a, b) <= threshold
    )
    rng.shuffle(rows)
    for limit in (5, 1000):
        pairs, total = nearest_pairs(tuple(rows), threshold, limit)
        assert total == len(expected)
        assert [(p.distance, p.left, p.right) for p in pairs] == expected[:limit]


def test_dense_collisions_keep_only_requested_pairs_and_cancellation_discards_results() -> None:
    rows = tuple((UUID(int=i), b"\xff" * 8) for i in range(10_000))
    pairs, total = nearest_pairs(rows, 6, 5)
    assert total == 49_995_000
    assert [(p.left.int, p.right.int) for p in pairs] == [(0, i) for i in range(1, 6)]
    stop = Event()
    assert nearest_pairs(
        rows, 6, 5, cancel=stop, on_progress=lambda done, count: stop.set(),
    ) == ((), 0)
