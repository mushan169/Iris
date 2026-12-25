"""Desktop commands and local preferences for the library browser."""

from typing import TYPE_CHECKING

from PySide6.QtGui import QAction, QActionGroup, QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractButton, QMenu, QMessageBox

from iris import __version__

if TYPE_CHECKING:
    from iris.ui.main_window import MainWindow


class AppMenu(QMenu):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.setObjectName("appMenu")
        self.browser = window
        self._buttons: list[tuple[QAction, QAbstractButton]] = []
        header, folders, search, footer = window.header, window.folders, window.search, window.footer

        self.library = self._section("素材库")
        self.library.addActions(header.library.menu().actions())
        self.library.addSeparator()
        self._button(self.library, "刷新素材库\tF5", header.reload)

        self.file = self._section("文件")
        self._button(self.file, "导入图片…\tCtrl+I", header.files)
        self._button(self.file, "导入文件夹…", header.folder)
        self.chrome_drop = self.file.addAction("Chrome 拖放…", window.chrome_drop.show)
        self.file.addSeparator()
        self._button(self.file, "打开参考板", folders.boards)
        self._button(self.file, "打开调色盘", folders.palettes)
        self._button(self.file, "资源导航", folders.resources)

        self.edit = self._section("编辑")
        self._button(self.edit, "编辑素材信息\tCtrl+E", folders.edit_info)
        self._button(self.edit, "添加到文件夹…\tCtrl+Shift+J", folders.add)
        self._button(self.edit, "从当前文件夹移出", folders.remove)
        self.edit.addSeparator()
        self._button(self.edit, "移至回收站（所有文件夹）", folders.move_to_trash)
        self._button(self.edit, "恢复素材", folders.restore)

        self.find = self._section("查找")
        self.find.addAction("搜索关键词\tCtrl+F", window._focus_search)
        self._button(self.find, "清除搜索和筛选", search.clear)
        self.find.addSeparator()
        self._button(self.find, "全部素材", folders.all_assets)
        self._button(self.find, "回收站", folders.trash)

        self.organize = self._section("整理")
        self._button(self.organize, "新建顶层文件夹…", folders.create)
        self._button(self.organize, "新建智能文件夹…", folders.smart_new)
        self.organize.addSeparator()
        self._button(self.organize, "查找重复图片…", header.duplicates)

        self.view = self._section("显示")
        self.inspector = self._button(self.view, "素材详情", footer.inspector)
        self.palette = self._button(self.view, "颜色", search.palette_button)
        self.ai = self._button(self.view, "AI 搜图", search.ai)
        self.view.addSeparator()
        self._button(self.view, "放大缩略图", footer.large)
        self._button(self.view, "缩小缩略图", footer.small)

        self.theme = self._section("主题")
        self.theme_group = QActionGroup(self)
        self.dark = self.theme.addAction("深色")
        self.light = self.theme.addAction("浅色")
        for action in (self.dark, self.light):
            action.setCheckable(True)
            self.theme_group.addAction(action)
        self.theme_group.triggered.connect(lambda action: window.set_light_theme(action is self.light))

        self.help_menu = self._section("帮助")
        self.help_menu.addAction("键盘快捷键", self._shortcuts)
        self.help_menu.addAction("文件夹与归类", self._folder_help)
        self.addSeparator()
        self.preferences = self._section("偏好设置\tCtrl+,")
        QShortcut(QKeySequence("Ctrl+,"), header.menu_button, activated=self._show_preferences)
        self.reopen_last_library = self.preferences.addAction("启动时打开上次的素材库")
        self.reopen_last_library.setCheckable(True)
        self.reopen_last_library.triggered.connect(window.set_reopen_last_library)
        self.include_subfolders = self.preferences.addAction("在父文件夹中显示子文件夹图片")
        self.include_subfolders.setCheckable(True)
        self.include_subfolders.triggered.connect(window.set_include_subfolders)
        self.addAction("关于 Iris", self._about)
        self.addSeparator()
        self.addAction("退出\tAlt+F4", window.close)
        self.aboutToShow.connect(self.sync)
        self.sync()

    def _section(self, name: str) -> QMenu:
        menu = self.addMenu(name)
        menu.setObjectName("appMenu")
        return menu

    def _button(self, menu: QMenu, name: str, button: QAbstractButton) -> QAction:
        # Keep the existing shortcut contexts and route commands through the same controls.
        action = menu.addAction(name, button.click)
        if button.isCheckable():
            action.setCheckable(True)
            button.toggled.connect(action.setChecked)
        self._buttons.append((action, button))
        return action

    def sync(self) -> None:
        window = self.browser
        opened = window.model.library is not None and not window._busy
        self.chrome_drop.setText(f"Chrome 拖放 · {window.chrome_drop.status}…")
        self.library.setEnabled(not window._busy)
        self.preferences.setEnabled(not window._busy)
        self.theme.setEnabled(not window._busy)
        self.light.setChecked(window.preferences.light_theme)
        self.dark.setChecked(not window.preferences.light_theme)
        for menu in (self.file, self.edit, self.find, self.organize, self.view):
            menu.setEnabled(opened)
        for action, button in self._buttons:
            action.setEnabled(opened and button.isEnabled() and not button.isHidden())
            if action.isCheckable():
                action.setChecked(button.isChecked())
        self.reopen_last_library.setChecked(window.preferences.reopen_last_library)
        self.include_subfolders.setChecked(window.preferences.include_subfolders)

    def _show_preferences(self) -> None:
        button = self.browser.header.menu_button
        if button.isVisible() and button.isEnabled():
            self.sync()
            self.preferences.popup(button.mapToGlobal(button.rect().bottomLeft()))

    def _shortcuts(self) -> None:
        QMessageBox.information(
            self.browser, "键盘快捷键",
            "Ctrl+N　新建素材库\nCtrl+O　打开素材库\nCtrl+I　导入图片\nF5　刷新素材库\n\n"
            "Ctrl+,　偏好设置\nCtrl+F　搜索关键词\nCtrl+E　编辑选中素材\nCtrl+Shift+J　将选中素材添加到文件夹\n\n"
            "空格　查看原图\n← / →　切换图片\nEsc　返回网格",
        )

    def _folder_help(self) -> None:
        QMessageBox.information(
            self.browser, "文件夹与归类",
            "父文件夹默认显示各级子文件夹的图片，同一张素材只显示一次。"
            "在「偏好设置」中可改为只看直接归入的图片。\n\n"
            "在普通文件夹按 Delete 只解除当前的直接归类。要移动或移出子文件夹中的图片，"
            "请在「素材详情」里点击所属文件夹，再操作。\n\n"
            "按住 Ctrl 拖入其他文件夹可保留已有归类。在全部素材或智能文件夹按 Delete "
            "会将图片移至回收站，影响所有文件夹。",
        )

    def _about(self) -> None:
        QMessageBox.about(
            self.browser, "关于 Iris",
            f"Iris  {__version__}\n\n面向绘画与插画创作的本地素材管理工具。",
        )
