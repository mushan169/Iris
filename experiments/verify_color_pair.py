"""Compare the M7-01 service with all distinct swatch assignments in a disposable library."""

import math
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import UUID

from PIL import Image

from iris.domain.library import Library
from iris.services import (
    AssetService, ColorFilter, ColorPairHit, ColorRange, ColorSwatch, ImportService,
    LibraryService, PaletteService,
)

BLUE = "#173A62"
ORANGE = "#EE8940"
SAMPLES = (
    ((BLUE, 80), (ORANGE, 20)),
    ((BLUE, 20), (ORANGE, 80)),
    ((BLUE, 100),),
    ((BLUE, 75), (ORANGE, 20), ("#FFFFFF", 5)),
    ((BLUE, 60), ("#183B63", 40)),
    ((BLUE, 20), ("#193C64", 20), ("#1A3D65", 20), ("#1B3E66", 20), ("#1C3F67", 20)),
    (("#00000000", 100),),
    ((BLUE, 70), (ORANGE, 30)),  # Deliberately leave this group unindexed.
)


def populate(library: Library) -> dict[UUID, tuple[ColorSwatch, ...] | None]:
    importer = ImportService(library)
    palettes = PaletteService(library)
    data = {}
    for group, stripes in enumerate(SAMPLES):
        for height in range(1, 25):
            path = library.root.parent / f"{group}-{height}.png"
            with Image.new("RGBA", (100, height)) as image:
                x = 0
                for code, width in stripes:
                    image.paste(code, (x, 0, x + width, height))
                    x += width
                image.save(path)
            result = importer.import_file(path)
            if result.status != "imported" or result.operation is None:
                raise RuntimeError(f"Import failed for {path.name}")
            key = result.operation.asset.id
            data[key] = None if group == len(SAMPLES) - 1 else palettes.extract(key)
    ordered = AssetService(library).list_assets(order="newest", limit=500)
    if len(ordered.items) != len(data):
        raise RuntimeError("Unexpected candidate count")
    return {asset.id: data[asset.id] for asset in ordered.items}


def accepts(condition: ColorRange, swatch: ColorSwatch) -> bool:
    return (
        condition.min_weight <= swatch.weight <= condition.max_weight
        and math.dist(condition.color.lab, swatch.lab) <= condition.color.tolerance
    )


def verify(
    service: PaletteService, data: dict[UUID, tuple[ColorSwatch, ...] | None],
    name: str, first: ColorRange, second: ColorRange,
) -> None:
    expected = []
    for key, palette in data.items():
        pairs = [
            (a, b) for a, b in permutations(palette or (), 2)
            if accepts(first, a) and accepts(second, b)
        ]
        if pairs:
            expected.append(ColorPairHit(key, *pairs[0]))
    pending = sum(palette is None for palette in data.values())
    for offset in [*range(0, len(expected), 7), len(expected)]:
        page = service.search_pair(first, second, offset=offset, limit=7)
        if (
            page.total != len(expected) or page.pending != pending
            or page.items != tuple(expected[offset:offset + 7])
        ):
            raise RuntimeError(f"{name} disagrees with enumeration at offset {offset}")
    elapsed = []
    for _ in range(100):
        started = perf_counter()
        page = service.search_pair(first, second)
        elapsed.append((perf_counter() - started) * 1000)
        if page.items != tuple(expected[:100]) or page.total != len(expected):
            raise RuntimeError(f"Unstable result for {name}")
    elapsed.sort()
    print(f"{name}: hits={len(expected)} p50={elapsed[49]:.3f} ms p95={elapsed[94]:.3f} ms")


def main() -> None:
    with TemporaryDirectory() as tmp:
        library = LibraryService().create(Path(tmp) / "双色.irislib")
        service = PaletteService(library)
        data = populate(library)
        print(f"visible={len(data)} indexed={service.counts()[0]} nonempty={sum(map(bool, data.values()))}")
        blue, orange = ColorFilter(BLUE, 0), ColorFilter(ORANGE, 0)
        broad = ColorRange(ColorFilter(BLUE, 10))
        verify(service, data, "80/20", ColorRange(blue, .7, .9), ColorRange(orange, .1, .3))
        verify(service, data, "20/80", ColorRange(blue, .1, .3), ColorRange(orange, .7, .9))
        verify(service, data, "overlap", broad, broad)
        verify(service, data, "constrained", broad, ColorRange(blue))
        verify(service, data, "no match", ColorRange(blue, .95), ColorRange(orange))


if __name__ == "__main__":
    main()
