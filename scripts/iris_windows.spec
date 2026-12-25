"""PyInstaller onedir build for the base Qt Widgets application."""

from pathlib import Path

analysis = Analysis(
    [str(Path(SPECPATH) / "iris_windows_entry.py")],
    excludes=["tkinter", "torch", "transformers", "numpy", "PySide6.QtNetwork"],
)

# The default PySide6 hook includes PDF, QML and a virtual keyboard, even for
# plain Widgets apps. Iris uses Pillow for image decoding and draws its icons.
def required_binary(entry):
    path = Path(entry[0])
    if path.parts[0] != "PySide6":
        return True
    return path.name in {
        "QtCore.pyd", "QtGui.pyd", "QtSvg.pyd", "QtWidgets.pyd", "pyside6.abi3.dll",
        "Qt6Core.dll", "Qt6Gui.dll", "Qt6Svg.dll", "Qt6Widgets.dll",
        "qwindows.dll", "qoffscreen.dll", "qmodernwindowsstyle.dll",
    } or path.name.upper().startswith(("VCRUNTIME", "MSVCP"))


exe = EXE(
    PYZ(analysis.pure), analysis.scripts, [],
    name="Iris", exclude_binaries=True, console=False, icon="NONE", upx=False,
)
bundle = COLLECT(
    exe,
    [item for item in analysis.binaries if required_binary(item)],
    [item for item in analysis.datas if Path(item[0]).name in {
        "base_library.zip", "qtbase_zh_CN.qm",
    }],
    name="Iris", upx=False,
)
