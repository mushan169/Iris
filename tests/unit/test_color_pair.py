"""Invalid M7-01 inputs are rejected before opening a library."""

import math
from pathlib import Path
from unittest.mock import create_autospec
from uuid import uuid4

import pytest

from iris.domain.colors import PaletteRepository
from iris.domain.library import Library
from iris.services import ColorFilter, ColorPairPage, ColorRange, PaletteService

BLUE = ColorFilter("#173a62", 0)
ORANGE = ColorFilter("#ee8940", 0)


def test_color_range_requires_a_filter_and_closed_fraction_interval() -> None:
    assert ColorRange(BLUE) == ColorRange(BLUE, 0, 1)
    assert ColorRange(ORANGE, 0, 0).max_weight == 0
    assert ColorRange(ORANGE, 1, 1).min_weight == 1
    with pytest.raises(ValueError):
        ColorRange(ORANGE.hex)
    with pytest.raises(ValueError):
        ColorRange(BLUE, 0.7, 0.69)
    for invalid in (False, True, "0.5", None, math.inf, -math.inf, math.nan, -0.001, 1.001):
        with pytest.raises(ValueError):
            ColorRange(BLUE, invalid, 1)
        with pytest.raises(ValueError):
            ColorRange(BLUE, 0, invalid)


def test_pair_validation_and_pagination_before_repository_access(tmp_path: Path) -> None:
    repository = create_autospec(PaletteRepository, instance=True)
    service = PaletteService(Library(tmp_path, uuid4(), "测试"), repository)
    first, second = ColorRange(BLUE, 0.8), ColorRange(ORANGE, 0.2)
    with pytest.raises(ValueError, match="100%"):
        service.search_pair(first, ColorRange(ORANGE, 0.201))
    for incorrect in (None, ORANGE, ORANGE.hex):
        with pytest.raises(ValueError):
            service.search_pair(first, incorrect)
        with pytest.raises(ValueError):
            service.search_pair(incorrect, second)
    for offset, limit in ((-1, 10), (2**63, 10), (0, 0), (0, 501), (0.5, 2), (False, True)):
        with pytest.raises(ValueError):
            service.search_pair(first, second, offset=offset, limit=limit)
    repository.search_pair.assert_not_called()

    repository.search_pair.return_value = ColorPairPage((), 0, 2)
    assert service.search_pair(first, second).pending == 2
    repository.search_pair.assert_called_once_with(first, second, offset=0, limit=100)
