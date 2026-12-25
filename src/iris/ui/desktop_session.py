"""Local desktop preferences and the last successful library selection."""

from dataclasses import dataclass
from pathlib import Path
import re
from uuid import UUID

from PySide6.QtCore import QSettings, QStandardPaths

from iris.domain.library import Library, LibraryError


@dataclass(frozen=True, slots=True)
class DesktopPreferences:
    include_subfolders: bool = True
    reopen_last_library: bool = True
    light_theme: bool = False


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

    def preferences(self) -> DesktopPreferences:
        settings = QSettings(str(self.path), QSettings.Format.IniFormat)
        return DesktopPreferences(
            include_subfolders=settings.value("preferences/include_subfolders", True, type=bool),
            reopen_last_library=settings.value("preferences/reopen_last_library", True, type=bool),
            light_theme=settings.value("preferences/theme", "dark") == "light",
        )

    def remember_preferences(self, preferences: DesktopPreferences) -> bool:
        settings = QSettings(str(self.path), QSettings.Format.IniFormat)
        settings.setValue("preferences/include_subfolders", preferences.include_subfolders)
        settings.setValue("preferences/reopen_last_library", preferences.reopen_last_library)
        settings.setValue("preferences/theme", "light" if preferences.light_theme else "dark")
        settings.sync()
        return settings.status() == QSettings.Status.NoError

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

    def last_palette(self, library_id: UUID) -> UUID | None:
        settings = QSettings(str(self.path), QSettings.Format.IniFormat)
        value = settings.value(f"palettes/{library_id}")
        try:
            return UUID(value) if isinstance(value, str) else None
        except ValueError:
            return None

    def remember_palette(self, library_id: UUID, palette_id: UUID) -> bool:
        settings = QSettings(str(self.path), QSettings.Format.IniFormat)
        settings.setValue(f"palettes/{library_id}", str(palette_id))
        settings.sync()
        return settings.status() == QSettings.Status.NoError

    def forget(self) -> None:
        settings = self._settings()
        settings.remove("")
        settings.sync()

    def chrome_grant(self, library_id: UUID) -> str:
        settings = QSettings(str(self.path), QSettings.Format.IniFormat)
        value = settings.value(f"chrome/{library_id}")
        if (settings.status() == QSettings.Status.NoError and isinstance(value, str)
                and re.fullmatch(r"[a-p]{32}\.[0-9a-f]{64}", value)):
            return value
        return ""

    def remember_chrome_grant(self, library_id: UUID, grant: str) -> bool:
        settings = QSettings(str(self.path), QSettings.Format.IniFormat)
        if grant:
            settings.setValue(f"chrome/{library_id}", grant)
        else:
            settings.remove(f"chrome/{library_id}")
        settings.sync()
        return settings.status() == QSettings.Status.NoError
