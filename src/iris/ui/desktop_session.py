"""The desktop's last successful library selection stays outside portable libraries."""

from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from PySide6.QtCore import QSettings, QStandardPaths

from iris.domain.library import Library, LibraryError


@dataclass(frozen=True, slots=True)
class DesktopSession:
    path: Path

    @classmethod
    def local(cls) -> "DesktopSession | None":
        base = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation))
        return cls(base / "Iris" / "session.ini") if base.is_absolute() else None

    def _settings(self) -> QSettings:
        # Each call runs on a worker and owns its Qt object on that thread.
        settings = QSettings(str(self.path), QSettings.Format.IniFormat)
        settings.beginGroup("startup")
        return settings

    def last_library(self) -> tuple[Path, UUID] | None:
        settings = self._settings()
        path, identity = settings.value("path"), settings.value("id")
        if settings.status() != QSettings.Status.NoError:
            raise LibraryError("无法读取本机启动设置。")
        if path is None and identity is None:
            return None
        if isinstance(path, str) and isinstance(identity, str):
            root = Path(path)
            if root.is_absolute() and ".." not in root.parts and "\x00" not in path:
                try:
                    return root, UUID(identity)
                except ValueError:
                    pass
        raise LibraryError("本机保存的素材库信息无效。")

    def remember(self, library: Library) -> bool:
        settings = self._settings()
        settings.setValue("path", str(library.root))
        settings.setValue("id", str(library.id))
        settings.sync()
        return settings.status() == QSettings.Status.NoError

    def forget(self) -> None:
        settings = self._settings()
        settings.remove("")
        settings.sync()
