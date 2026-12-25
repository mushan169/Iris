"""M7-08. Exercise the desktop workflow in a disposable library, with or without local weights."""

import argparse
import hashlib
from collections.abc import Iterator
from contextlib import chdir, contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from PIL import Image, ImageOps
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from experiments.m7_scenes import BLUE, ORANGE, SLEEVE, make_scenes
from experiments.verify_lightness import Reference, reference
from iris.analysis.colors import extract_palette
from iris.domain.library import Library
from iris.services import (
    AssetService, Board, BoardService, ColorFilter, ColorRange, EmbeddingService, ImportService,
    LibraryService, LightnessStats, PaletteService, RegionQuery,
)
from iris.ui.boards import BoardDialog
from iris.ui.main_window import MainWindow
from scripts._m1_desktop import wait_for

LEFT = Qt.MouseButton.LeftButton
RANGES = (ColorRange(ColorFilter(BLUE, 0), .15, .70), ColorRange(ColorFilter(ORANGE, 0), .10, .50))


@contextmanager
def timed(step: str) -> Iterator[None]:
    start = perf_counter()
    yield
    print(f"{step}: {1000 * (perf_counter() - start):.1f} ms")


@contextmanager
def desktop(library: Library) -> Iterator[MainWindow]:
    window = MainWindow()  # Never open or change the user's desktop session.
    window.resize(1240, 830)
    window.show()
    try:
        window.footer.inspector.setChecked(False)
        window.open_library(library.root)
        wait_for(lambda: window.model.library == library and window.grid.isVisible(), "open library")
        yield window
    finally:
        if window.board_source:
            window.board_source.reject()
            wait_for(lambda: window.board_source is None, "close original")
        if window.boards:
            window.boards._dirty = False  # Never leave a modal prompt on failed assertions.
        window.close()
        wait_for(lambda: not window.isVisible(), "shutdown", 120)
        window.deleteLater()
        QApplication.processEvents()


def capture(output: Path | None, name: str, widget: QWidget) -> None:
    if output:
        QTest.qWait(80)
        if not widget.isVisible() or not widget.grab().save(str(output / f"m7-08-{name}.png")):
            raise RuntimeError(f"Failed to capture {name}")


def prepare(window: MainWindow, mode: str, device: str, total: int) -> None:
    window.search.palette_button.click()
    colors = window.search.colors
    wait_for(colors.index.isEnabled, "palette controls")
    with timed("extract all palettes"):
        colors.index.click()
        wait_for(lambda: not window._busy, "palettes")
    assert PaletteService(window.model.library).counts() == (total, total)
    if mode != "offline":
        ai = window.ai
        ai.model.setCurrentIndex(ai.model.findData(mode))
        ai.device.setCurrentIndex(ai.device.findData(device))
        window.search.ai.click()
        wait_for(lambda: not ai._action, "model status")
        assert ai.index.isEnabled(), ai.status.text()
        with timed(f"load and index {total} images ({mode}, {device})"):
            ai.index.click()
            wait_for(lambda: not ai._action, "local image index", 180)
        assert ai._counts and ai._counts.completed == total, ai.status.text()
        assert ai._device == device, ai.status.text()
        print(ai.status.text())


def check_colors(window: MainWindow, paths: tuple[Path, ...], output: Path | None) -> None:
    model = window.model
    window.search.colors.multi.click()
    editor = window.color_dialog
    assert editor is not None
    for row, condition in zip(editor.rows, RANGES, strict=True):
        row.value.setText(condition.color.hex)
        row.tolerance.setText("0")
        row.minimum.setText(str(round(100 * condition.min_weight)))
        row.maximum.setText(str(round(100 * condition.max_weight)))
    capture(output, "filter", editor)
    with timed("color query"):
        editor.confirm.click()
        wait_for(lambda: model.query.color_ranges == RANGES and not model._loading, "blue and orange")
    assert model.total == model.rowCount() == 3 and model.pending_colors == 0
    assert {model.asset(i).image.name for i in range(3)} == {p.name for p in paths[:3]}
    for row in range(3):
        asset = model.asset(row)
        print(asset.image.name, [(c.hex, round(c.weight, 5)) for c in asset.matched_colors])
        for swatch, condition in zip(asset.matched_colors, RANGES, strict=True):
            assert swatch.hex == condition.color.hex
            assert condition.min_weight <= swatch.weight <= condition.max_weight
    wait_for(lambda: len(model._cache) == 3, "color thumbnails")
    capture(output, "colors", window)


def compare(label: str, actual: LightnessStats, expected: Reference) -> None:
    assert actual.areas == expected.areas
    for seen, check in zip((actual.mean, *actual.grid), (expected.mean, *expected.grid), strict=True):
        assert seen is not None and check is not None and abs(seen - check) < 1e-9
    print(label, actual)


def select_sleeve(window: MainWindow, source: Path, output: Path | None) -> None:
    view, model = window.preview, window.model
    row = next(i for i in range(model.rowCount()) if model.asset(i).image.name == source.name)
    window.grid.setCurrentIndex(model.index(row))
    QTest.keyClick(window.grid, Qt.Key.Key_Space)
    wait_for(view.actual.isEnabled, "original")
    view.inspector.setChecked(False)
    QApplication.processEvents()
    view.fit.click()
    with timed("whole image lightness"):
        view.analysis_button.click()
        wait_for(lambda: view.analysis.stats is not None, "whole image statistics")
    view.analysis.grid_button.click()
    capture(output, "whole", window)
    with Image.open(source) as raw, ImageOps.exif_transpose(raw) as upright, upright.convert("RGBA") as image:
        assert image.size == (960, 640) and raw.getexif()[274] == 6
        compare("whole", view.analysis.stats, reference(image))
        with image.crop(SLEEVE.box_for(image.size)) as crop:
            expected = extract_palette(crop)
    view.region_button.click()
    wait_for(view.region_bar.isVisible, "rectangle controls")
    canvas, region = view.canvas, view.region_bar
    # Align scene and logical pixels even on scaled displays.
    canvas.zoom(canvas.devicePixelRatioF())
    canvas.centerOn(480, 320)
    a = canvas.mapFromScene(QPointF(SLEEVE.left, SLEEVE.top))
    b = canvas.mapFromScene(QPointF(SLEEVE.right, SLEEVE.bottom))
    assert all(canvas.viewport().rect().contains(p) for p in (a, b))
    QTest.mousePress(canvas.viewport(), LEFT, pos=a)
    QTest.mouseMove(canvas.viewport(), b)
    with timed("release to crop palette"):
        QTest.mouseRelease(canvas.viewport(), LEFT, pos=b)
        wait_for(region.search.isEnabled, "crop colors")
    assert view._region == SLEEVE and region.palette == expected
    assert BLUE not in {c.hex for c in region.palette}
    print("sleeve", [(c.hex, round(c.weight, 5)) for c in region.palette])
    capture(output, "sleeve", window)


def wait_images(board: BoardDialog, count: int) -> None:
    wait_for(
        lambda: not board.busy and len(board.canvas.pieces) == count
        and all(piece.has_image() for piece in board.canvas.ordered()),
        f"load {count} board items",
    )


def study(window: MainWindow, source: Path, mode: str, output: Path | None) -> Board:
    model, view, ai = window.model, window.preview, window.ai
    region = view.region_bar
    original = model.asset(view.row)
    matches = {model.asset(i).id: model.asset(i).matched_colors for i in range(model.rowCount())}
    del matches[original.id]
    with timed("region query"):
        region.search.click()
        wait_for(lambda: not ai._action, "region query", 120)
    assert model.query.color_ranges == RANGES
    if mode == "offline":
        print(region.search_notice.text())
        assert region.search_notice.isVisible() and "模型" in region.search_notice.text()
        assert not model.ranked and view._region == SLEEVE and region.palette and model.total == 3
        capture(output, "offline", window)
        control = region.board
    else:
        assert model.ranked and ai.source == RegionQuery(original.id, SLEEVE), ai.status.text()
        assert model.rowCount() == model.total == 2
        assert {model.asset(i).id: model.asset(i).matched_colors for i in range(2)} == matches
        scores = [model.index(i).data(model.SCORE_ROLE) for i in range(2)]
        assert 1.00001 >= scores[0] >= scores[1] >= -1.00001
        print([(model.asset(i).image.name, score) for i, score in enumerate(scores)])
        window.grid.setCurrentIndex(model.index(0))
        wait_for(lambda: len(model._cache) == 2, "ranked thumbnails")
        capture(output, "results", window)
        control = ai.region_board
    assert control.isVisible() and control.isEnabled()
    with timed("place original selection"):
        control.click()
        board = window.boards
        assert board is not None
        wait_images(board, 1)
    sleeve, = board.canvas.ordered()
    assert sleeve.item.region == SLEEVE and sleeve.item.asset_id == original.id
    if mode == "offline":
        view.back.click()
        row = next(i for i in range(3) if model.asset(i).image.name == "花枝绣袖.png")
        window.grid.setCurrentIndex(model.index(row))
    assert len(board.selected) == 1 and board.selected[0] in matches and board.add.isEnabled()
    board.resize(1000, 680)
    board.activateWindow()
    board.canvas.setFocus()
    wait_for(board.canvas.hasFocus, "canvas focus")
    QTest.keyClick(board.canvas, Qt.Key.Key_Tab)
    assert board.add.isVisible()
    board.name.setText("蓝橙 · 衣袖明度练习")
    board.add.click()
    wait_images(board, 2)
    QTest.keyClick(board.canvas, Qt.Key.Key_Tab)
    QApplication.processEvents()
    sleeve, hit = board.canvas.ordered()
    assert hit.item.region is None and hit.item.asset_id == board.selected[0]
    canvas, panel = board.canvas, board.analysis
    sleeve.setPos(132, 0)
    sleeve.setRotation(-5)
    hit.setPos(-125, 0)
    canvas.fit()
    canvas.centerOn(0, 20)
    canvas.scene().clearSelection()
    sleeve.setSelected(True)
    assert canvas.hasFocus() and not board.header.isVisible()
    with timed("selection lightness"):
        QTest.keyClick(canvas, Qt.Key.Key_L)
        wait_for(lambda: panel.stats is not None, "selection gray")
    stats = panel.stats
    with timed("switch to three tones"):
        panel.modes["three"].click()
        wait_for(lambda: not panel.image.isNull(), "selection three tones")
    panel.grid_button.click()
    assert panel.stats == stats and panel.grid
    with Image.open(source) as raw, ImageOps.exif_transpose(raw) as upright, upright.convert("RGBA") as image:
        with image.crop(SLEEVE.box_for(image.size)) as crop:
            compare("selection", stats, reference(crop))
    capture(output, "board", board)
    panel.close_button.click()
    expected = tuple(p.snapshot() for p in canvas.ordered())
    with timed("save layout"):
        QTest.keyClick(canvas, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
        wait_for(lambda: not board.busy, "save layout")
    assert board.board.revision == 1 and board.board.items == expected and not board._dirty
    return board.board


def reopen(window: MainWindow, source: Path, saved: Board, output: Path | None) -> None:
    model = window.model
    window.search.text.setText("帆")
    wait_for(lambda: model.query.text == "帆" and model.rowCount() == 2, "exclude original")
    assert all(model.asset(i).image.name != source.name for i in range(2))
    window.grid.clearSelection()
    with timed("reopen layout"):
        window.folders.boards.click()
        board = window.boards
        assert board is not None
        wait_images(board, 2)
    assert board.board == saved
    canvas = board.canvas
    board.resize(1140, 680)
    board.activateWindow()
    canvas.setFocus()
    wait_for(canvas.hasFocus, "reopened canvas")
    QTest.keyClick(canvas, Qt.Key.Key_Tab)
    QApplication.processEvents()
    canvas.fit()
    assert board.name.text() == saved.name and board.header.isVisible()
    capture(output, "reopened", board)
    transform = canvas.viewportTransform()
    sleeve, _ = canvas.ordered()
    point = canvas.mapFromScene(sleeve.pos())
    with timed("locate selection in original"):
        QTest.mouseDClick(canvas.viewport(), LEFT, pos=point)
        QTest.mouseRelease(canvas.viewport(), LEFT, pos=point)
        wait_for(lambda: window.board_source is not None and window.board_source.focus_region.isEnabled(),
                 "locate original")
    dialog = window.board_source
    dialog.resize(1050, 760)
    QApplication.processEvents()
    view = dialog.preview
    view.fit.click()
    box = QRectF(416, 368, 256, 224)
    assert view.canvas._box == box and view.canvas.sceneRect() == QRectF(0, 0, 960, 640)
    assert view.title.text() == source.name
    capture(output, "source", dialog)
    scale = view.canvas.pixel_scale()
    dialog.focus_region.click()
    assert view.canvas.pixel_scale() > scale and view.canvas._box == box
    assert view.canvas.viewport().rect().contains(view.canvas.mapFromScene(box.center()))
    view.back.click()
    wait_for(lambda: window.board_source is None, "back to board")
    assert model.query.text == "帆" and model.total == 2 and not window.grid.selectedIndexes()
    assert not board._dirty and canvas.viewportTransform() == transform
    assert tuple(p.snapshot() for p in canvas.ordered()) == saved.items


def snapshot(library: Library, mode: str) -> tuple:
    assets = AssetService(library).list_assets(order="name").items
    palettes, vectors = PaletteService(library), EmbeddingService(library)
    models = vectors.list_models()
    assert len(assets) == 6 and len(models) == (0 if mode == "offline" else 1)
    return tuple(
        (
            asset.id, hashlib.sha256((library.root / asset.image.relative_path).read_bytes()).hexdigest(),
            palettes.get(asset.id), tuple((vectors.get(asset.id, m), vectors.job(asset.id, m)) for m in models),
        )
        for asset in assets
    )


def main() -> None:
    if not __debug__:
        raise RuntimeError("Run without -O to enable acceptance checks")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("offline", "chinese", "clip"), default="offline")
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--output", type=Path, help="New directory for PNG captures")
    args = parser.parse_args()
    output = args.output.resolve() if args.output else None
    if output:
        output.mkdir(parents=True, exist_ok=False)
    app = QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    for filename in ("msyh.ttc", "msyhbd.ttc", "segoeui.ttf"):
        font = Path("C:/Windows/Fonts") / filename
        if font.exists():
            QFontDatabase.addApplicationFont(str(font))
    with TemporaryDirectory() as directory:
        root = Path(directory)
        paths = make_scenes(root / "输入")
        library = LibraryService().create(root / "海风习作.irislib")
        importer = ImportService(library)
        for path in reversed(paths):
            result = importer.import_file(path)
            assert result.status == "imported", result
        # The session resolves models relative to its working directory.
        with chdir(root) if args.mode == "offline" else nullcontext():
            with desktop(library) as window:
                prepare(window, args.mode, args.device, len(paths))
                before = snapshot(library, args.mode)
                check_colors(window, paths, output)
                select_sleeve(window, paths[0], output)
                saved = study(window, paths[0], args.mode, output)
            with desktop(library) as window:
                reopen(window, paths[0], saved, output)
            assert BoardService(library).get(saved.id) == saved
            assert snapshot(library, args.mode) == before
    print(f"M7-08 {args.mode} passed")


if __name__ == "__main__":
    main()
