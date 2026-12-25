"""Lightness, display tones and coverage must agree across the three analysis modes."""

from concurrent.futures import CancelledError
from math import inf, nextafter
from threading import Event

import pytest
from PIL import Image

from iris.analysis import lightness
from iris.analysis.lightness import LightnessMode, LightnessStats, ToneAreas, analyze_lightness
from iris.domain.colors import hex_to_lab, rgb_lightness


@pytest.mark.parametrize("mode, expected", [
    ("gray", bytes(range(256))),
    ("three", bytes(79) + bytes([119]) * 84 + bytes([255]) * 93),
    ("five", bytes(49) + bytes([59]) * 46 + bytes([119]) * 50 + bytes([185]) * 54 + bytes([255]) * 57),
])
def test_neutral_ramp_is_monotonic(mode: LightnessMode, expected: bytes) -> None:
    with Image.frombytes("L", (256, 1), bytes(range(256))) as ramp:
        output, stats = analyze_lightness(ramp, mode)
        assert ramp.mode == "L" and ramp.tobytes() == bytes(range(256))
    with output:
        assert output.mode == "RGBA" and output.size == (256, 1)
        assert output.tobytes() == b"".join(bytes((v, v, v, 255)) for v in expected)
    assert stats.areas == ToneAreas(79 / 256, 84 / 256, 93 / 256)
    assert stats.grid[:3] == stats.grid[6:] == (None,) * 3
    assert stats.grid[3] < stats.grid[4] < stats.grid[5]


@pytest.mark.parametrize("mode, edge, before, after", [
    ("three", 100 / 3, 0, 119), ("three", 200 / 3, 119, 255),
    ("five", 20, 0, 59), ("five", 40, 59, 119), ("five", 60, 119, 185), ("five", 80, 185, 255),
])
def test_boundary_is_in_brighter_interval(mode: LightnessMode, edge: float, before: int, after: int) -> None:
    assert lightness._tone(nextafter(edge, -inf), mode)[1] == before
    assert lightness._tone(edge, mode)[1] == lightness._tone(nextafter(edge, inf), mode)[1] == after


def test_rgb_uses_palette_lightness_and_not_a_rounded_grayscale_intermediate() -> None:
    # The blues round to gray codes 48 and 78, *below* the respective band boundaries.
    colors = ["#FF0000", "#00FF00", "#0000FF", "#0008A8", "#001EF8"]
    rgb = [bytes.fromhex(code[1:]) for code in colors]
    levels = [hex_to_lab(code)[0] for code in colors]
    assert levels == [rgb_lightness(*pixel) for pixel in rgb]
    with Image.frombytes("RGB", (5, 1), b"".join(rgb)) as image:
        for mode, codes in (
            ("gray", [127, 220, 76, 48, 78]),
            ("three", [119, 255, 0, 0, 119]),
            ("five", [119, 255, 59, 59, 59]),
        ):
            output, stats = analyze_lightness(image, mode)
            with output:
                assert output.tobytes() == b"".join(bytes((v, v, v, 255)) for v in codes)
            assert stats.mean == pytest.approx(sum(levels) / 5)
            assert stats.areas == ToneAreas(2 / 5, 2 / 5, 1 / 5)


def test_transparency_changes_area_not_lightness_and_empty_cells_are_not_black() -> None:
    with Image.new("RGBA", (9, 3), (130, 90, 80, 0)) as image:
        image.putpixel((0, 0), (255, 255, 255, 128))
        image.putpixel((1, 0), (0, 0, 0, 64))
        image.putpixel((4, 1), (255, 0, 0, 255))
        image.putpixel((8, 2), (0, 0, 0, 1))
        original = image.tobytes()
        red = hex_to_lab("#FF0000")[0]
        for mode in ("gray", "three", "five"):
            output, stats = analyze_lightness(image, mode)
            with output:
                assert output.getpixel((2, 0)) == (0, 0, 0, 0)
                assert output.getpixel((0, 0)) == (255, 255, 255, 128)
                assert output.tobytes()[3::4] == original[3::4]
            assert stats.areas == ToneAreas(65 / 448, 255 / 448, 128 / 448)
            assert stats.mean == pytest.approx((12800 + red * 255) / 448)
            assert stats.grid == (12800 / 192, None, None, None, red, None, None, None, 0)
        assert image.tobytes() == original


@pytest.mark.parametrize("size", [(1, 1), (1, 2), (2, 2), (4, 5), (7, 8), (11, 10)])
def test_grid_assigns_each_pixel_centre_symmetrically(size: tuple[int, int]) -> None:
    width, height = size
    with Image.new("L", size) as source:
        source.putdata(range(width * height))
        sums = [[] for _ in range(9)]
        for y in range(height):
            for x in range(width):
                col, row = int((x + .5) * 3 / width), int((y + .5) * 3 / height)
                v = source.getpixel((x, y))
                sums[row * 3 + col].append(rgb_lightness(v, v, v))
        expected = tuple(sum(v) / len(v) if v else None for v in sums)
        with source.transpose(Image.Transpose.FLIP_LEFT_RIGHT) as copy:
            left, stats = analyze_lightness(source)
            right, flipped = analyze_lightness(copy)
        with left, right, left.transpose(Image.Transpose.FLIP_LEFT_RIGHT) as mirror:
            assert mirror.tobytes() == right.tobytes()
        assert stats.grid == pytest.approx(expected)
        assert flipped.grid == pytest.approx(tuple(expected[i] for i in (2, 1, 0, 5, 4, 3, 8, 7, 6)))
        assert stats.mean == pytest.approx(flipped.mean)
        assert stats.areas == flipped.areas


def test_clear_image_and_single_faint_pixel_past_a_scan_block() -> None:
    with Image.new("RGBA", (13001, 1), (255, 0, 0, 0)) as source:
        clear, stats = analyze_lightness(source)
        with clear:
            assert clear.tobytes() == bytes(13001 * 4)
        assert stats == LightnessStats(None, None, (None,) * 9)
        source.putpixel((13000, 0), (255, 255, 255, 1))
        result, stats = analyze_lightness(source)
        with result:
            assert result.getpixel((13000, 0)) == (255, 255, 255, 1)
        assert stats == LightnessStats(100, ToneAreas(0, 0, 1), (None,) * 5 + (100,) + (None,) * 3)


@pytest.mark.parametrize("size", [(36, 12), (1, 1)])
def test_cancel_while_scanning_never_returns_partial_statistics(
    size: tuple[int, int], monkeypatch: pytest.MonkeyPatch,
) -> None:
    stop = Event()

    def interrupt(r: int, g: int, b: int) -> float:
        stop.set()
        return rgb_lightness(r, g, b)

    monkeypatch.setattr(lightness, "rgb_lightness", interrupt)
    with Image.new("RGBA", size, "white") as source:
        with pytest.raises(CancelledError):
            analyze_lightness(source, cancel=stop)
        assert source.getpixel((0, 0)) == (255, 255, 255, 255)


def test_invalid_mode_or_dimensions() -> None:
    with Image.new("RGBA", (1, 1)) as source:
        with pytest.raises(ValueError, match="明度模式"):
            analyze_lightness(source, "four")
    with Image.new("L", (0, 1)) as empty:
        with pytest.raises(ValueError, match="空尺寸"):
            analyze_lightness(empty)
