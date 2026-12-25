"""Group consecutive images into rows close to the requested display height."""

from collections.abc import Iterable

from PySide6.QtCore import QSize

GAP = 12
CAPTION = 46


def gallery_sizes(
    dimensions: Iterable[tuple[int, int]], width: int, target: int, *, caption: int = CAPTION,
) -> list[QSize]:
    """Return Qt item sizes, including gutters. Only image dimensions are needed."""
    cells: list[QSize] = []
    ratios: list[float] = []
    total = 0.0

    def finish_row(*, last: bool = False) -> None:
        # Leave a sparse final row at its natural size. Round cumulative
        # boundaries, so fractional pixels cannot push one item onto a new row.
        available = max(1, width - GAP * len(ratios))
        height = available / total
        if last and height > target * 1.12:
            height = target
        row_height = round(min(target * 1.4, max(38, height))) + GAP + caption
        position = 0.0
        for ratio in ratios:
            end = position + ratio * height
            cells.append(QSize(min(width, round(end) - round(position) + GAP), row_height))
            position = end
        ratios.clear()

    for w, h in dimensions:
        # Keep even a very tall strip selectable. Painting always uses the
        # actual aspect ratio, including for panoramas that occupy a row alone.
        ratio = max(56 / target, w / h)
        space = width - GAP * len(ratios)
        together = (space - GAP) / (total + ratio)
        if ratios and together < target:
            # Choose the smaller proportional change from the target height.
            separate = space / total
            if separate * together < target * target:
                finish_row()
                total = 0
        total += ratio
        ratios.append(ratio)
        if total * target + GAP * len(ratios) >= width:
            finish_row()
            total = 0
    if ratios:
        finish_row(last=True)
    return cells
