"""Qt exercises for the review table, worker delivery, and persistent work order."""

from pathlib import Path
from threading import get_ident
from uuid import uuid4

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from iris.services.artist_matching import review_matches
from iris.services.artists import Artist, ArtistService, linked_works
from iris.ui import artist_matching
from iris.ui.artist_matching import ArtistMatchingDialog
from iris.ui.artist_works import ArtistWorks
from test_artist_matching import library, new_work
from test_desktop import app, wait_for


def test_match_selection_scope_and_confirm(
    app: QApplication, library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "artists.json"
    service = ArtistService(path)
    first = new_work(library, 10, "https://x.com/sea/status/467")
    second = new_work(library, 11, "https://twitter.com/sea/status/468")
    unknown = new_work(library, 12)
    artist = Artist(uuid4(), "海", ("https://x.com/SEA",))
    service.save(library, artist, new=True)
    workers = []

    def trace(*args):
        workers.append(get_ident())
        return review_matches(*args)

    monkeypatch.setattr(artist_matching, "review_matches", trace)
    dialog = ArtistMatchingDialog(library, service, (first, unknown))
    dialog.resize(720, 460)
    dialog.show()
    wait_for(lambda: not dialog.busy and dialog.model.rowCount() == 1)
    assert workers and get_ident() not in workers
    assert dialog.width() <= 720
    assert dialog.model.rows[0].work.id == first
    assert not dialog.apply.isEnabled()
    QTest.keyClick(dialog.table, Qt.Key.Key_Space)
    assert dialog.model.checked == {first}
    assert dialog.apply.isEnabled()
    dialog.scope.setCurrentIndex(1)
    wait_for(lambda: not dialog.busy and dialog.model.rowCount() == 2)
    assert not dialog.model.checked
    dialog.state.setCurrentIndex(0)
    assert dialog.model.rowCount() == 3
    dialog.toggle.click()
    assert dialog.model.checked == {first, second}
    dialog.search.setText("468")
    assert dialog.model.checked == {second}
    assert service.snapshot(library) == (artist,)
    dialog.apply.click()
    wait_for(lambda: dialog.result() == QDialog.DialogCode.Accepted)
    assert dialog.linked_count == 1
    assert dialog.artists[0].asset_ids == (second,)
    assert ArtistService(path).load(library) == dialog.artists
    wait_for(lambda: not dialog.thumbs.pool.activeThreadCount())
    dialog.deleteLater()
    app.processEvents()


def test_cancel_preserves_profiles_and_cover_persists(app: QApplication, library, tmp_path: Path) -> None:
    service = ArtistService(tmp_path / "artists.json")
    ids = tuple(new_work(library, 10 + i, f"https://x.com/sea/status/{10 + i}") for i in range(3))
    artist = Artist(uuid4(), "海", ("https://x.com/SEA",))
    service.save(library, artist, new=True)
    dialog = ArtistMatchingDialog(library, service, ())
    dialog.show()
    wait_for(lambda: not dialog.busy)
    dialog.toggle.click()
    assert len(dialog.model.checked) == 3
    dialog.reject()
    wait_for(lambda: not dialog.thumbs.pool.activeThreadCount())
    assert service.snapshot(library) == (artist,)
    dialog.deleteLater()
    works = ArtistWorks(library, ids)
    works.resize(550, 350)
    works.set_ids(ids)
    works.show()
    wait_for(lambda: works.model.total == 3)
    works.grid.setCurrentIndex(works.model.index(0))
    assert not works.cover.isEnabled()
    works.grid.setCurrentIndex(works.model.index(2))
    assert works.cover.isEnabled()
    works.cover.click()
    wait_for(lambda: works.model.total == 3)
    assert works.ids == (ids[2], ids[0], ids[1])
    assert works.model.asset(0).id == ids[2]
    saved, = service.save(library, Artist(artist.id, artist.name, artist.urls, asset_ids=works.ids), new=False)
    assert linked_works(library, saved.asset_ids).items[0].id == ids[2]
    works.pick.click()
    assert not works.cover.isVisible()
    works.model.load(None)
    wait_for(lambda: not works.model.tasks.pool.activeThreadCount())
    works.close()
    works.deleteLater()
    app.processEvents()
