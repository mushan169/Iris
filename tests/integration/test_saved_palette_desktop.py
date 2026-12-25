"""Collect from real Qt selections, with isolated settings and synthetic images."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Event, get_ident
from uuid import UUID

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from iris.domain.library import Library, LibraryError
from iris.domain.saved_palettes import CollectionResult, NewPalette
from iris.infrastructure.database.library import transaction
from iris.services import ColorSwatch, ImportService, LibraryService, PaletteService, SavedPaletteService
from iris.ui.desktop_session import DesktopSession
from iris.ui.main_window import MainWindow
from iris.ui.saved_palettes import PaletteCollector

A = ("#BB4464", "#F2C471", "#362339", "#2379BB", "#F3FFEE")
B = ("#362339", "#5511AA", "#236644")
LEFT = Qt.MouseButton.LeftButton


def wait_for(ready: Callable[[], bool]) -> None:
    loop = QEventLoop()
    poll = QTimer(loop)
    poll.timeout.connect(lambda: loop.quit() if ready() else None)
    poll.start(10)
    QTimer.singleShot(6000, loop, loop.quit)
    loop.exec()
    poll.stop()
    assert ready()


@pytest.fixture
def library(tmp_path: Path) -> Library:
    library = LibraryService().create(tmp_path / "图集")
    for name, values in (("落日.归帆", A), ("暮色", B), ("透明", ())):
        width = sum(range(1, len(values) + 1)) or 1
        path = tmp_path / f"{name}.png"
        with Image.new("RGBA", (width, 30)) as image:
            x = 0
            for i, color in enumerate(values):
                end = x + len(values) - i
                image.paste(color, (x, 0, end, 30))
                x = end
            image.save(path)
        assert ImportService(library).import_file(path).status == "imported"
    return library


@contextmanager
def desktop(library: Library, session: DesktopSession | None = None) -> Iterator[MainWindow]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    window = MainWindow(session=session)
    window.show()
    try:
        wait_for(lambda: not window._busy)
        if window.model.library != library:
            window.open_library(library.root)
        wait_for(lambda: window.model.rowCount() == 3 and not window.details.collector.pending)
        yield window
    finally:
        window.close()
        wait_for(lambda: not window.isVisible())
        window.deleteLater()
        app.processEvents()


def select(window: MainWindow, name: str) -> UUID:
    row = next(i for i in range(3) if window.model.asset(i).image.name == name + ".png")
    window.grid.setCurrentIndex(window.model.index(row))
    return window.model.asset(row).id


def expand_collector(c: PaletteCollector) -> None:
    assert c.toggle.isVisible() and not c.toggle.isChecked()
    assert min(c.toggle.width(), c.toggle.height()) >= 32
    QTest.mouseClick(c.toggle, LEFT)
    assert c.toggle.isChecked() and c.rows[0].pick.isVisible()
    assert c.target.isVisible() and c.save.isVisible() and c.create.isVisible()


def test_color_inspection_and_expansion_do_not_collect(
    library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = DesktopSession(tmp_path / "session.ini")
    with desktop(library, session) as win:
        c = win.details.collector
        copied = []
        monkeypatch.setattr(QApplication.clipboard(), "setText", copied.append)
        select(win, "落日.归帆")
        wait_for(c.isVisible)
        assert not c.toggle.text() and not c.toggle.icon().isNull()
        assert "加入调色盘" in c.toggle.accessibleName()
        chips = win.details.swatches
        assert all(chip.isVisible() and min(chip.width(), chip.height()) >= 32 for chip in chips)
        assert len({chip.width() for chip in chips}) == 1
        assert [chip.property("hex") for chip in chips] == list(A)
        row_controls = [control for row in c.rows for control in (row.pick, row.saved, row.copy)]
        assert not any(control.isVisible() for control in row_controls)
        controls = (c.destination, c.destinations, c.editor, c.clear, c.save, c.create, c.undo, c.status)
        assert not any(control.isVisible() for control in controls)
        QTest.mouseClick(chips[2], Qt.MouseButton.RightButton)
        assert copied == [A[2]] and not c.toggle.isChecked()

        expand_collector(c)
        assert all(row.copy.isVisible() and value in row.copy.text() for row, value in zip(c.rows, A))
        QTest.mouseClick(c.rows[0].copy, LEFT)
        assert copied == [A[2], A[0]] and not c.rows[0].pick.isChecked()
        QTest.mouseClick(c.rows[2].pick, LEFT)
        assert c.clear.isVisible()
        QTest.mouseClick(c.toggle, LEFT)
        assert not c.toggle.isChecked() and not any(control.isVisible() for control in controls)
        assert not any(control.isVisible() for control in row_controls)
        assert all(chip.isVisible() for chip in chips) and not c.save.isEnabled()
        c.name.returnPressed.emit()
        assert not c.pending
        expand_collector(c)
        assert c.rows[2].pick.isChecked() and c.clear.isVisible()
        assert not c.pending and session.last_palette(library.id) is None
        assert not SavedPaletteService(library).catalog().targets

        other = LibraryService().create(tmp_path / "其他图集")
        original = SavedPaletteService(other).create_palette(NewPalette("新库目标"))
        assert session.remember_palette(other.id, original.current.id)
        assert ImportService(other).import_file(tmp_path / "落日.归帆.png").status == "imported"
        win.open_library(other.root)
        wait_for(lambda: win.model.library == other and win.model.rowCount() == 1 and not c.pending)
        win.grid.setCurrentIndex(win.model.index(0))
        wait_for(c.isVisible)
        assert not any(control.isVisible() for control in controls)
        expand_collector(c)
        assert not any(row.pick.isChecked() for row in c.rows)
        assert c.catalog == original and not c.pending
        assert SavedPaletteService(other).catalog() == original


def test_three_picks_then_append_undo_and_double_click(library: Library) -> None:
    with desktop(library) as win:
        c = win.details.collector
        a = select(win, "落日.归帆")
        assert not c.isVisible() and not c.save.isEnabled()
        wait_for(c.isVisible)
        expand_collector(c)
        assert c.target.accessibleName() == "存入 未分组 / 落日.归帆（新盘）"
        for i in (3, 0, 2):
            pick = c.rows[i].pick
            assert pick.height() >= 32 and pick.width() >= 64
            QTest.mouseClick(pick, LEFT, pos=QPoint(12 if i == 0 else 55, 17))
        assert c.save.text() == "新建并收藏 3 色"
        QTest.mouseClick(c.save, LEFT)
        wait_for(lambda: not c.pending)
        assert c.toggle.isChecked() and c.save.isVisible() and c.undo.isVisible()
        QTest.mouseDClick(c.save, LEFT)
        assert not c.pending
        assert [s.hex for s in c.catalog.swatches] == [A[0], A[2], A[3]]
        assert all(s.asset_id == a for s in c.catalog.swatches)
        original = c.catalog
        assert len(original.targets) == 1 and not c.clear.isVisible()
        c.rows[1].pick.click()
        b = select(win, "暮色")
        wait_for(c.isVisible)
        assert not c.target.isVisible() and not c.save.isVisible() and not c.undo.isVisible()
        assert all(not row.pick.isChecked() for row in c.rows)
        expand_collector(c)
        assert not c.clear.isVisible() and c.save.text() == "收藏全部 3 色"
        assert c.rows[0].saved.text() == "已存"
        assert c.catalog.current == original.current
        QTest.mouseClick(c.save, LEFT)
        wait_for(lambda: not c.pending)
        assert c.status.text() == "已加 2 色，跳过 1 个重复色"
        assert [s.asset_id for s in c.catalog.swatches] == [a, a, a, b, b]
        c.save.click()
        wait_for(lambda: not c.pending)
        assert c.status.text() == "已全部收藏" and c.undo.isVisible()
        c.undo.click()
        wait_for(lambda: not c.pending)
        assert c.catalog.swatches == original.swatches and not c.undo.isVisible()
        assert SavedPaletteService(library).catalog() == c.catalog


def test_quick_create_cancel_search_and_session_restart(library: Library, tmp_path: Path) -> None:
    session = DesktopSession(tmp_path / "session.ini")
    other = LibraryService().create(tmp_path / "空库")
    with desktop(library, session) as win:
        c = win.details.collector
        select(win, "落日.归帆")
        wait_for(c.isVisible)
        expand_collector(c)
        c.save.click()
        wait_for(lambda: not c.pending)
        original = c.catalog
        assert tuple(s.hex for s in original.swatches) == A
        c.rows[0].pick.click()
        c.create.click()
        assert c.name.text() == "落日.归帆 (2)"
        QTest.keyClick(c.name, Qt.Key.Key_Escape)
        assert not c.editor.isVisible() and c.rows[0].pick.isChecked() and c.catalog == original
        c.create.click()
        c.group.setEditText("海岸")
        assert c.name.text() == "落日.归帆"
        c.name.setText("云层" * 50)
        QTest.keyClick(c.name, Qt.Key.Key_Return)
        wait_for(lambda: not c.pending)
        assert c.catalog.current.group == "海岸"
        assert len(c.catalog.swatches) == 1
        assert len(c.catalog.targets) == 2 and "…" in c.target.text()
        assert session.last_palette(library.id) == c.catalog.current.id
        c.target.click()
        c.destinations.search.setText("无结果")
        assert c.destinations.empty.isVisible() and not c.destinations.items.isVisible()
        c.destinations.search.setText("未分")
        QTest.keyClick(c.destinations.search, Qt.Key.Key_Return)
        wait_for(lambda: not c.pending)
        assert c.catalog.current == original.current
        assert session.last_palette(library.id) == original.current.id
        assert session.last_palette(other.id) is None
    with desktop(library, session) as restarted:
        c = restarted.details.collector
        assert c.catalog.current == original.current and c.catalog.swatches == original.swatches
        assert not c.undo.isVisible()
        select(restarted, "暮色")
        wait_for(c.isVisible)
        assert not c.target.isVisible() and not c.rows[0].saved.isVisible()
        expand_collector(c)
        assert not c.undo.isVisible() and c.rows[0].saved.text() == "已存"


def test_failed_save_retains_draft_and_stale_destination_never_redirects(library: Library) -> None:
    with desktop(library) as win:
        c = win.details.collector
        select(win, "落日.归帆")
        wait_for(c.isVisible)
        expand_collector(c)
        c.rows[2].pick.click()
        c.create.click()
        c.name.setText("夜色")
        with transaction(library.root / "library.db", write=True) as db:
            db.execute("""
                CREATE TRIGGER fail BEFORE INSERT ON saved_swatches BEGIN SELECT RAISE(ABORT, 'fail'); END
            """)
        c.save.click()
        wait_for(lambda: not c.pending)
        assert c.editor.isVisible() and c.name.text() == "夜色" and c.rows[2].pick.isChecked()
        assert "无法" in c.status.text() and not SavedPaletteService(library).catalog().targets
        with transaction(library.root / "library.db", write=True) as db:
            db.execute("DROP TRIGGER fail")
        c.save.click()
        wait_for(lambda: not c.pending)
        original = c.catalog.current
        c.create.click()
        c.save.click()
        wait_for(lambda: not c.pending)
        with transaction(library.root / "library.db", write=True) as db:
            db.execute("DELETE FROM saved_palettes WHERE id = ?", (str(c.catalog.current.id),))
        c.save.click()
        wait_for(lambda: not c.pending)
        assert c.catalog.current is None and not c.save.isEnabled()
        assert "重新选择" in c.status.text() and c.catalog.targets == (original,)
        assert len(SavedPaletteService(library).catalog().swatches) == 1


def test_failed_extraction_retry_transparent_multi_and_narrow_layout(
    library: Library, monkeypatch: pytest.MonkeyPatch,
) -> None:
    ensure = PaletteService.ensure

    def fail(service: PaletteService, key: UUID) -> tuple[ColorSwatch, ...]:
        raise LibraryError("提取失败")

    with desktop(library) as win:
        p = win.details
        c = p.collector
        win.resize(840, 520)
        win.footer.inspector.setChecked(True)
        monkeypatch.setattr(PaletteService, "ensure", fail)
        select(win, "落日.归帆")
        wait_for(p.retry.isVisible)
        assert not c.isVisible() and not c.toggle.isVisible() and "失败" in p.hint.text()
        monkeypatch.setattr(PaletteService, "ensure", ensure)
        p.retry.click()
        wait_for(c.isVisible)
        assert not p.retry.isVisible()
        assert p.scroll.horizontalScrollBar().maximum() == 0
        expand_collector(c)
        wait_for(lambda: p.scroll.verticalScrollBar().value() > 0)
        assert p.scroll.verticalScrollBar().value() <= c.y()
        c.rows[0].pick.click()
        c.clear.click()
        assert not c.rows[0].pick.isChecked() and c.save.text() == "新建并收藏 5 色"
        c.create.click()
        c.group.setEditText("写生" * 50)
        c.name.setText("黄昏" * 50)
        wait_for(c.name.isVisible)
        assert p.scroll.horizontalScrollBar().maximum() == 0
        assert c.save.width() >= c.save.sizeHint().width()
        assert c.rows[4].saved.geometry().right() < c.rows[4].width()
        select(win, "透明")
        wait_for(lambda: "完全透明" in p.hint.text())
        assert not c.isVisible() and not p.retry.isVisible() and not c.save.isEnabled()
        assert not c.toggle.isVisible() and not c.toggle.isChecked()
        win.grid.selectAll()
        assert "单选查看主色" in p.summary.text()
        assert not SavedPaletteService(library).catalog().targets


@pytest.mark.parametrize("switch", [True, False])
def test_submitted_save_is_pinned_while_browsing_then_switching_or_exiting(
    library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, switch: bool,
) -> None:
    session = DesktopSession(tmp_path / "session.ini")
    other = LibraryService().create(tmp_path / "新库")
    started, release = Event(), Event()
    collect = SavedPaletteService.collect
    owner = get_ident()

    def blocked(
        service: SavedPaletteService, asset: UUID, values: tuple[str, ...], target: UUID | NewPalette,
    ) -> CollectionResult:
        assert get_ident() != owner
        started.set()
        assert release.wait(6)
        return collect(service, asset, values, target)

    monkeypatch.setattr(SavedPaletteService, "collect", blocked)
    with desktop(library, session) as win:
        c = win.details.collector
        a = select(win, "落日.归帆")
        wait_for(c.isVisible)
        expand_collector(c)
        c.rows[0].pick.click()
        c.save.click()
        try:
            wait_for(started.is_set)
            assert not c.save.isEnabled()
            select(win, "暮色")
            wait_for(c.isVisible)
            assert not c.toggle.isChecked() and not c.save.isVisible()
            assert c.rows[0].pick.color.name().upper() == B[0]
            if switch:
                win.open_library(other.root)
                assert win.model.library == library and win._busy
            else:
                win.close()
                assert win.isVisible()
        finally:
            release.set()
        if switch:
            wait_for(lambda: win.model.library == other and not c.pending)
            assert not c.toggle.isChecked() and not c.toggle.isVisible()
            assert not c.catalog.targets and session.last_palette(other.id) is None
        else:
            wait_for(lambda: not win.isVisible())
        saved = SavedPaletteService(library).catalog()
        assert session.last_palette(library.id) == saved.current.id
        assert [(s.hex, s.asset_id) for s in saved.swatches] == [(A[0], a)]


def test_inline_preview_escape_mouse_destination_and_stale_undo(library: Library) -> None:
    with desktop(library) as win:
        c = win.details.collector
        asset = select(win, "落日.归帆")
        win.preview.show_row(win.grid.currentIndex().row())
        wait_for(lambda: c.isVisible() and win.preview.actual.isEnabled())
        expand_collector(c)
        c.rows[1].pick.click()
        c.target.click()
        assert c.editor.isVisible()
        QTest.keyClick(c.name, Qt.Key.Key_Escape)
        assert not c.editor.isVisible() and win.preview.isVisible() and c.rows[1].pick.isChecked()
        assert c.toggle.isChecked() and c.save.isVisible()
        QTest.keyClick(c.rows[1].pick, Qt.Key.Key_Escape)
        assert win.preview.isVisible() and not c.save.isVisible()
        expand_collector(c)
        assert c.rows[1].pick.isChecked()
        c.save.click()
        wait_for(lambda: not c.pending)
        first = c.catalog.current
        c.create.click()
        c.save.click()
        wait_for(lambda: not c.pending)
        c.target.click()
        items = c.destinations.items
        wait_for(items.isVisible)
        QTest.keyClick(c.destinations.search, Qt.Key.Key_Escape)
        assert not c.destinations.isVisible() and c.save.isVisible() and win.preview.isVisible()
        c.target.click()
        wait_for(items.isVisible)
        QTest.mouseClick(items.viewport(), LEFT, pos=items.visualItemRect(items.item(1)).center())
        wait_for(lambda: not c.pending and c.catalog.current == first)
        c.rows[0].pick.click()
        c.save.click()
        wait_for(lambda: not c.pending)
        updated = SavedPaletteService(library).collect(asset, A[2:], first.id)
        c.undo.click()
        wait_for(lambda: not c.pending)
        assert "无法撤销" in c.status.text() and not c.undo.isVisible()
        assert c.catalog == updated.catalog


def test_settings_write_failure_does_not_retry_committed_save(
    library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = DesktopSession(tmp_path / "settings.ini")
    monkeypatch.setattr(DesktopSession, "remember_palette", lambda *args: False)
    with desktop(library, session) as win:
        c = win.details.collector
        select(win, "落日.归帆")
        wait_for(c.isVisible)
        expand_collector(c)
        c.save.click()
        wait_for(lambda: not c.pending)
        assert "已加 5 色" in c.status.text() and "未能记住" in c.status.text()
        assert len(c.catalog.targets) == 1 and c.undo.isVisible()
        assert SavedPaletteService(library).catalog() == c.catalog
