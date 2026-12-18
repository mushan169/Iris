"""Explicit, additive confirmation of a single asset's local tag suggestions."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from iris.domain.assets import Asset
from iris.services import Raster, TagSuggestion
from iris.ui.controls import button
from iris.ui.style import icon
from iris.ui.tasks import pixmap


class TagDialog(QDialog):
    requested = Signal(object)

    def __init__(
        self, parent: QWidget, asset: Asset, tags: tuple[TagSuggestion, ...],
        thumbnail: Raster, model: str,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("AI 标签建议")
        self.asset_id = asset.id
        self.added = 0
        self.choices: dict[str, QPushButton] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        title = QLabel("选择要添加的标签")
        title.setObjectName("editTitle")
        layout.addWidget(title)
        description = QLabel(f"{model}    ·    分数表示图文相似度。请按画面核对，已有标签会保留。")
        description.setObjectName("muted")
        layout.addWidget(description)
        body = QHBoxLayout()
        body.setSpacing(16)
        preview = QLabel()
        preview.setObjectName("suggestImage")
        preview.setFixedSize(214, 214)
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        edge = round(210 * self.devicePixelRatioF())
        image = pixmap(thumbnail).scaled(
            edge, edge, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
        )
        image.setDevicePixelRatio(self.devicePixelRatioF())
        preview.setPixmap(image)
        body.addWidget(preview)
        grid = QGridLayout()
        grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        grid.setSpacing(9)
        for i, tag in enumerate(tags):
            choice = button(tag.name, "plus", "suggestChoice")
            choice.setMinimumWidth(142)
            choice.setAccessibleName(f"{tag.name}，相似度 {tag.score:.3f}")
            choice.setCheckable(True)
            choice.toggled.connect(self._update)
            score = QLabel(f"{tag.score:.3f}")
            score.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            score.setObjectName("muted")
            line = QHBoxLayout(choice)
            line.setContentsMargins(0, 0, 12, 0)
            line.addWidget(score, 0, Qt.AlignmentFlag.AlignRight)
            self.choices[tag.name] = choice
            grid.addWidget(choice, i // 2, i % 2)
        body.addLayout(grid, 1)
        layout.addLayout(body)
        name = QLabel()
        name.setTextFormat(Qt.TextFormat.PlainText)
        name.setText(name.fontMetrics().elidedText(asset.image.name, Qt.TextElideMode.ElideMiddle, 500))
        name.setObjectName("muted")
        layout.addWidget(name)
        self.error = QLabel()
        self.error.setObjectName("editError")
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        actions.addStretch()
        self.cancel = QPushButton("取消")
        self.cancel.clicked.connect(self.reject)
        self.save = button("添加所选标签", "check", "primary")
        self.save.clicked.connect(self._submit)
        actions.addWidget(self.cancel)
        actions.addWidget(self.save)
        layout.addLayout(actions)
        for control in self.findChildren(QPushButton):
            control.setAutoDefault(False)
        self._update()

    def _selected(self) -> tuple[str, ...]:
        return tuple(name for name, choice in self.choices.items() if choice.isChecked())

    def _update(self) -> None:
        for choice in self.choices.values():
            choice.setIcon(icon("check", "#e4dcff") if choice.isChecked() else icon("plus", "#b3b5c6"))
        count = len(self._selected())
        self.save.setText(f"添加 {count} 个标签" if count else "添加所选标签")
        self.save.setEnabled(bool(count))

    def _submit(self) -> None:
        names = self._selected()
        if names and self.isEnabled():
            self.error.hide()
            self.setEnabled(False)
            self.requested.emit(names)

    def reject(self) -> None:
        if self.isEnabled():
            super().reject()
