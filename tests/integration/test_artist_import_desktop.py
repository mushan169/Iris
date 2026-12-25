"""Exercise real filtering, selection and cancellation without writing personal data."""

import json
from pathlib import Path
from uuid import uuid4

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog

from iris.domain.library import Library
from iris.services.artists import ArtistService
from iris.ui.artist_import import ArtistImportDialog
from test_desktop import app, wait_for


def test_folder_preview_is_selective_and_cancel_is_read_only(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    library = Library(tmp_path / "test.irislib", uuid4(), "测试")
    service = ArtistService(tmp_path / "artists.json")
    data = {"format": "iris.following-review", "version": 1, "accounts": [
        {"handle": "Alpha", "name_suggestion": "甲", "category": "插画师"},
        {"handle": "Beta", "name_suggestion": "乙", "category": "待判断"},
        {"handle": "Gamma", "name_suggestion": "丙", "category": "插画师"},
    ]}
    (tmp_path / "画师资料.json").write_text(json.dumps(data), encoding="utf8")
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    dialog = ArtistImportDialog(library, service)
    dialog.show()
    dialog.choose.click()
    wait_for(lambda: not dialog.busy)
    assert dialog.model.rowCount() == 3 and not dialog.apply.isEnabled()
    dialog.category.setCurrentIndex(1)
    assert dialog.model.rowCount() == 2
    dialog.select_visible.click()
    assert dialog.model.checked == {0, 2}
    dialog.search.setText("@gamma")
    assert dialog.model.rowCount() == 1 and "筛选外 1" in dialog.summary.text()
    dialog.table.setFocus()
    QTest.keyClick(dialog.table, Qt.Key.Key_Space)
    assert dialog.model.checked == {0}
    dialog.open_folder(tmp_path / "不存在的资料夹")
    wait_for(lambda: not dialog.busy)
    assert dialog.plan is None and not dialog.model.checked
    assert dialog.model.rowCount() == 0 and not dialog.apply.isEnabled()
    dialog.reject()
    assert not (tmp_path / "artists.json").exists()

    dialog = ArtistImportDialog(library, service)
    dialog.show()
    dialog.open_folder(tmp_path)
    wait_for(lambda: not dialog.busy)
    dialog.with_avatar.setChecked(True)
    assert dialog.model.rowCount() == 0 and not dialog.select_visible.isEnabled()
    dialog.with_avatar.setChecked(False)
    dialog.search.setText("乙")
    dialog.select_visible.click()
    dialog.apply.click()
    wait_for(lambda: not dialog.busy)
    assert dialog.result() == QDialog.DialogCode.Accepted and dialog.total == 1
    artist, = service.load(library)
    assert artist.name == "乙" and (artist.id,) == dialog.imported_ids
