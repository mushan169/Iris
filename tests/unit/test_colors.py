"""Palettes use visible coverage, a fixed D65 white point and reproducible samples."""

import math
from random import Random

import pytest
from PIL import Image

from iris.analysis.colors import extract_palette
from iris.domain.colors import MAX_COLORS, ColorFilter, ColorSwatch, hex_to_lab


def test_srgb_d65_reference_values_and_extremes() -> None:
    assert hex_to_lab("#000000") == (0, 0, 0)
    assert hex_to_lab("#FFFFFF") == (100, 0, 0)
    assert hex_to_lab("#FF0000") == pytest.approx((53.241, 80.092, 67.203), abs=0.001)
    assert hex_to_lab("#00FF00") == pytest.approx((87.735, -86.183, 83.179), abs=0.001)
    assert hex_to_lab("#0000FF") == pytest.approx((32.297, 79.188, -107.860), abs=0.001)
    assert hex_to_lab("#010101") == pytest.approx((0.274, 0, 0), abs=0.001)


def test_color_filter_validation_and_normalization() -> None:
    color = ColorFilter("#aBc08F")
    assert color.hex == "#ABC08F"
    assert color.lab == hex_to_lab("#ABC08F")
    assert color.tolerance == 15.0
    for limit in (0, 100):
        assert ColorFilter(color.hex, limit).tolerance == limit
    for code in ("", "FF0000", "#123", "#12345678", "#00000g", "#000000 ", "#000000\n", None):
        with pytest.raises(ValueError):
            ColorFilter(code)
    for limit in (-1, 100.1, math.inf, math.nan, "1", None, True):
        with pytest.raises(ValueError):
            ColorFilter(color.hex, limit)


def test_swatch_rejects_inconsistent_coordinates_or_weight() -> None:
    for values in ((100, 0, 0), (math.nan, 0, 0), (0, 0), [0, 0, 0], (False, 0, 0)):
        with pytest.raises(ValueError):
            ColorSwatch("#000000", values, 1)
    for weight in (0, -0.01, 1.001, math.inf, math.nan, True):
        with pytest.raises(ValueError):
            ColorSwatch("#000000", (0, 0, 0), weight)


def test_uniform_image_and_fully_transparent_pixels() -> None:
    with Image.new("RGB", (1, 1), "#Ac83F0") as image:
        assert extract_palette(image) == (ColorSwatch("#AC83F0", hex_to_lab("#AC83F0"), 1),)
        assert image.mode == "RGB"
    with Image.new("RGBA", (32, 32), (255, 0, 0, 0)) as transparent:
        assert extract_palette(transparent) == ()


def test_opacity_weights_combine_same_rgb_ignore_hidden_rgb_and_preserve_input() -> None:
    with Image.new("RGBA", (4, 1)) as image:
        image.putdata([(255, 0, 0, 255), (0, 0, 255, 128), (0, 255, 0, 0), (255, 0, 0, 129)])
        before = image.tobytes()
        palette = extract_palette(image)
        assert image.tobytes() == before
        assert [(s.hex, s.weight) for s in palette] == [("#FF0000", 0.75), ("#0000FF", 0.25)]


def test_large_flat_illustration_has_exact_fractions_and_stable_ties() -> None:
    with Image.new("RGBA", (1024, 1200), "white") as image:
        image.paste("red", (0, 0, 256, 1200))
        image.paste("blue", (512, 0, 768, 1200))
        assert [(s.hex, s.weight) for s in extract_palette(image)] == [
            ("#FFFFFF", 0.5), ("#0000FF", 0.25), ("#FF0000", 0.25),
        ]


def test_lab_clustering_merges_near_red_shades_and_keeps_saturated_accents() -> None:
    with Image.new("RGB", (60, 1)) as image:
        for i, color in enumerate(("#FF0000", "#FF0100", "#0000FF", "#00FF00", "#000000", "#FFFFFF")):
            image.paste(color, (i * 10, 0, (i + 1) * 10, 1))
        palette = extract_palette(image)
    assert palette[0].hex in {"#FF0000", "#FF0100"}
    assert palette[0].weight == pytest.approx(1 / 3)
    assert {s.hex for s in palette[1:]} == {"#0000FF", "#00FF00", "#000000", "#FFFFFF"}
    assert all(s.weight == pytest.approx(1 / 6) for s in palette[1:])


def test_high_color_count_is_repeatable_and_swatches_are_sampled_pixels() -> None:
    data = Random(37).randbytes(160 * 120 * 3)
    with Image.frombytes("RGB", (160, 120), data) as image:
        palette = extract_palette(image)
        assert extract_palette(image) == palette
        assert len({s.hex for s in palette}) == len(palette) == MAX_COLORS
        assert sum(s.weight for s in palette) == pytest.approx(1)
        assert [s.weight for s in palette] == sorted((s.weight for s in palette), reverse=True)
        pixels = {data[i:i + 3] for i in range(0, len(data), 3)}
        for swatch in palette:
            assert bytes.fromhex(swatch.hex[1:]) in pixels
            assert swatch.lab == ColorFilter(swatch.hex, 0).lab


def test_sparse_visible_strokes_in_a_noisy_transparent_background() -> None:
    with Image.frombytes("RGB", (512, 512), Random(17).randbytes(512 * 512 * 3)) as image:
        image.putalpha(0)
        assert extract_palette(image) == ()
        image.putpixel((0, 0), (255, 0, 255, 1))
        image.putpixel((511, 511), (255, 0, 255, 1))
        assert extract_palette(image) == (ColorSwatch("#FF00FF", hex_to_lab("#FF00FF"), 1),)
