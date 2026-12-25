"""Website dialogs work on drafts, including when the input contains markup or very long URLs."""

from collections.abc import Iterator

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from iris.services.resource_links import Directory, ImportPreview, Link
from iris.services.resources import Resource
from iris.ui.resource_dialogs import ImportDialog, LinkEditor
from iris.ui.style import STYLE


BUILTIN = Link(Resource("手部练习", "https://example.org/", "人体动态", "观察手势"), favorite=True)
CUSTOM = Link(
    Resource("笔刷", "https://example.org/brushes", "CSP 素材", "线稿", "中文", "免费"),
    tags=("绘画",), note="已有备注", custom=True, pinned=True,
)
DIRECTORY = Directory((BUILTIN, CUSTOM), ())


@pytest.fixture
def parent() -> Iterator[QWidget]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    window = QWidget()
    window.setStyleSheet(STYLE)
    try:
        yield window
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_new_page_same_domain_and_duplicate_warning_keeps_draft(parent: QWidget) -> None:
    editor = LinkEditor(parent, DIRECTORY)
    editor.open()
    editor.name.setText("  色板  ")
    assert editor.category.findText("CSP 素材") >= 0
    editor.category.setEditText("自定义分类")
    editor.tags.setText("绘画, 练习，绘画")
    editor.note.setPlainText("<b>不解析</b>\n第二行")
    for invalid in ("file:///local.png", "https://user:pass@example.org", "javascript:foo", "https://example.org/%"):
        editor.url.setText(invalid)
        editor.confirm.click()
        assert editor.isVisible() and editor.error.isVisible() and editor.value is None
    for duplicate in ("https://EXAMPLE.ORG", CUSTOM.resource.url):
        editor.url.setText(duplicate)
        editor.confirm.click()
        assert editor.isVisible() and editor.value is None and "已在" in editor.error.text()
        assert editor.note.toPlainText().endswith("第二行")
    editor.url.setText("https://example.org/color")
    editor.confirm.click()
    assert editor.result() == QDialog.DialogCode.Accepted
    assert editor.value == Link(
        Resource("色板", "https://example.org/color", "自定义分类", ""),
        tags=("绘画", "练习"), note="<b>不解析</b>\n第二行", custom=True,
    )
    assert CUSTOM.note == "已有备注"


def test_edit_preserves_personal_flags_and_protects_catalog(parent: QWidget) -> None:
    editor = LinkEditor(parent, DIRECTORY, CUSTOM)
    editor.open()
    editor.name.setText("钢笔笔刷")
    editor.confirm.click()
    assert editor.value is not None and editor.value.pinned and editor.value.custom
    assert editor.value.resource.name == "钢笔笔刷"
    assert editor.value.resource.url == CUSTOM.resource.url and editor.value.note == CUSTOM.note
    assert editor.value.tags == CUSTOM.tags

    built_in = LinkEditor(parent, DIRECTORY, BUILTIN)
    built_in.open()
    assert built_in.name.isReadOnly() and built_in.url.isReadOnly()
    built_in.tags.setText("手部，速写")
    built_in.note.setPlainText("每天练习")
    built_in.confirm.click()
    assert built_in.value == Link(BUILTIN.resource, tags=("手部", "速写"), note="每天练习", favorite=True)

    dismissed = LinkEditor(parent, DIRECTORY, CUSTOM)
    dismissed.open()
    dismissed.note.setPlainText("未保存")
    QTest.keyClick(dismissed.note, Qt.Key.Key_Escape)
    assert not dismissed.isVisible() and dismissed.value is None and CUSTOM.note == "已有备注"


def test_import_preview_lists_skips_and_shows_full_selected_address(parent: QWidget) -> None:
    long = Link(Resource("<b>名称</b>" * 8, "https://example.org/" + "a" * 1000, "配色", ""), custom=True)
    preview = ImportPreview(additions=(long,), duplicates=(CUSTOM,))
    dialog = ImportDialog(parent, preview)
    dialog.resize(426, 310)
    dialog.open()
    QApplication.processEvents()
    assert dialog.width() == 426
    assert dialog.items.topLevelItemCount() == 2
    assert dialog.items.topLevelItem(0).text(1) == long.resource.name
    assert dialog.items.topLevelItem(1).text(0) == "跳过重复"
    assert dialog.address.text() == long.resource.url
    dialog.items.setCurrentItem(dialog.items.topLevelItem(1))
    assert dialog.address.text() == CUSTOM.resource.url
    assert dialog.confirm.isEnabled() and dialog.rect().contains(dialog.confirm.geometry())
    dialog.cancel.click()
    assert dialog.result() == QDialog.DialogCode.Rejected and preview.duplicates[0].note == "已有备注"
    duplicates = ImportDialog(parent, ImportPreview(additions=(), duplicates=(CUSTOM,)))
    duplicates.open()
    assert not duplicates.confirm.isEnabled() and duplicates.cancel.text() == "关闭"
    duplicates.cancel.click()
