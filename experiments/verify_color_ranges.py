"""Verify M7-02 against exhaustive ordered swatch assignments in a temporary library."""

import math
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import UUID

from PIL import Image

from iris.domain.library import Library
from iris.services import (
    AssetQuery, AssetService, ColorFilter, ColorRange, ColorSwatch, ImportService,
    LibraryService, PaletteService,
)

BLUE, ORANGE, WHITE, VIOLET, GREEN = "#173A62", "#EE8940", "#FFFFFF", "#91216D", "#51AE4E"
SHADES = (BLUE, "#183B63", "#193C64", "#1A3D65", "#1B3E66")
SAMPLES = (
    ((BLUE, 80), (ORANGE, 20)),
    ((BLUE, 20), (ORANGE, 80)),
    ((BLUE, 100),),
    ((BLUE, 75), (ORANGE, 20), (WHITE, 5)),
    ((BLUE, 65), (ORANGE, 20), (WHITE, 10), (VIOLET, 5)),
    ((BLUE, 60), (ORANGE, 20), (WHITE, 10), (VIOLET, 5), (GREEN, 5)),
    ((BLUE, 40), (ORANGE, 20), (WHITE, 20), (VIOLET, 10), (GREEN, 10)),
    tuple(zip(SHADES, (40, 30, 15, 10, 5), strict=True)),
    tuple(zip((*SHADES[:4], WHITE), (40, 30, 15, 10, 5), strict=True)),
    tuple((shade, 20) for shade in SHADES),
    (("#00000000", 100),),
    ((BLUE, 70), (ORANGE, 30)),  # Leave this group unindexed.
)

type Palette = tuple[ColorSwatch, ...]


def populate(library: Library) -> dict[UUID, Palette | None]:
    importer, palettes = ImportService(library), PaletteService(library)
    # Zero-padded names make insertion order the expected name order, independent of SQL.
    data: dict[UUID, Palette | None] = {}
    for group, stripes in enumerate(SAMPLES):
        for height in range(1, 13):
            path = library.root.parent / f"{group:02d}-{height:02d}.png"
            with Image.new("RGBA", (100, height)) as image:
                left = 0
                for code, width in stripes:
                    image.paste(code, (left, 0, left + width, height))
                    left += width
                image.save(path)
            result = importer.import_file(path)
            if result.status != "imported" or result.operation is None:
                raise RuntimeError(f"Import failed for {path.name}")
            key = result.operation.asset.id
            data[key] = None if group == len(SAMPLES) - 1 else palettes.extract(key)
    return data


def accepts(condition: ColorRange, swatch: ColorSwatch) -> bool:
    return (
        condition.min_weight <= swatch.weight <= condition.max_weight
        and math.dist(condition.color.lab, swatch.lab) <= condition.color.tolerance
    )


def verify(
    service: AssetService, data: dict[UUID, Palette | None], name: str, *conditions: ColorRange,
) -> None:
    query = AssetQuery(color_ranges=conditions)
    expected: list[tuple[UUID, Palette]] = []
    assignments = 0
    for key, palette in data.items():
        valid = [
            choice for choice in permutations(palette or (), len(conditions))
            if all(accepts(c, s) for c, s in zip(conditions, choice, strict=True))
        ]
        if valid:
            assignments += len(valid)
            expected.append((key, valid[0]))
    pending = sum(p is None for p in data.values())

    def check(offset: int, limit: int) -> float:
        start = perf_counter()
        page = service.list_assets(query=query, order="name", offset=offset, limit=limit)
        elapsed = (perf_counter() - start) * 1000
        actual = [(asset.id, asset.matched_colors) for asset in page.items]
        if (
            page.total != len(expected) or page.pending != pending
            or actual != expected[offset:offset + limit]
        ):
            raise RuntimeError(f"{name} disagrees with enumeration at offset {offset}, limit {limit}")
        return elapsed

    for offset in [*range(0, len(expected), 7), len(expected)]:
        check(offset, 7)
    check(0, 96)
    elapsed = sorted(check(0, 96) for _ in range(100))
    print(
        f"{name} colors={len(conditions)} hits={len(expected)} assignments={assignments} "
        f"p50={elapsed[49]:.3f} ms p95={elapsed[94]:.3f} ms"
    )


def main() -> None:
    with TemporaryDirectory() as tmp:
        library = LibraryService().create(Path(tmp) / "多色.irislib")
        data = populate(library)
        print(
            f"visible={len(data)} pending={sum(p is None for p in data.values())} "
            f"nonempty={sum(map(bool, data.values()))}"
        )
        service = AssetService(library)
        blue = ColorRange(ColorFilter(BLUE, 0), 0.6, 0.8)
        orange = ColorRange(ColorFilter(ORANGE, 0), 0.1, 0.3)
        white = ColorRange(ColorFilter(WHITE, 0), 0.05, 0.1)
        violet = ColorRange(ColorFilter(VIOLET, 0))
        green = ColorRange(ColorFilter(GREEN, 0))
        broad = ColorRange(ColorFilter(BLUE, 10))
        verify(service, data, "pair", blue, orange)
        verify(service, data, "triple", blue, orange, white)
        verify(service, data, "four", violet, blue, orange, white)
        verify(service, data, "five", green, violet, blue, orange, white)
        verify(service, data, "overlap", *(broad,) * 5)
        verify(service, data, "constrained", *(broad,) * 4, ColorRange(ColorFilter(BLUE, 0)))
        verify(service, data, "absent", green, violet, ColorRange(ColorFilter(BLUE, 0), 0.9))


if __name__ == "__main__":
    main()
