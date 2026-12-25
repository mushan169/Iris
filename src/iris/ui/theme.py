"""Shared theme for Qt stylesheets and custom-painted controls, never image pixels."""

import re
from functools import cache

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QWidget


# Original dark tokens shared across navigation, inputs, captions and toolbars.
_LIGHT = {
    "#101115": "#eceef5", "#14151a": "#f4f5fa", "#33353f": "#c9ccdc",
    "#17181d": "#f6f7fb", "#1e1f25": "#ffffff", "#202126": "#fdfdff",
    "#17171f": "#ffffff", "#16171b": "#f7f8fc", "#191a20": "#f8f9fc",
    "#22212c": "#f0edfc", "#22232a": "#ffffff", "#23242b": "#f9f8fe",
    "#24252c": "#f4f5fa", "#292a32": "#ffffff", "#303138": "#dedfe9",
    "#303139": "#eef0f7", "#3c3d48": "#e1e4ef", "#484955": "#d4d7e7",
    "#3c3753": "#e9e3ff", "#47405f": "#ded5ff", "#48425e": "#e6dfff",
    "#f3f3f7": "#232536", "#d6d6e2": "#393c50", "#a6a8b5": "#60647b",
    "#81838e": "#83869a", "#b9a7ff": "#6546cb", "#c9bbff": "#5538b6",
    "#aa94ff": "#45299d", "#201b33": "#ffffff", "#211b34": "#ffffff",
    "#ffaea5": "#ad3040", "#99ddc1": "#147353", "#ffffff": "#17182a",
}


@cache
def _light(code: str) -> str:
    if code in _LIGHT:
        return _LIGHT[code]
    # Group the other local QSS shades by role, retaining accent and warning hues.
    color = QColor(code)
    hue, saturation, value, _ = color.getHsv()
    if saturation < 60:
        if value < 60:
            return "#f5f6fa"
        if value < 105:
            return "#d3d6e4"
        return "#65697e" if value < 195 else "#34374b"
    if value < 126:
        return "#fbe6e8" if hue < 35 or hue > 320 else "#e7e2fa"
    if hue < 35 or hue > 320:
        return "#ac3141"
    if 100 <= hue < 190:
        return "#137358"
    return "#5939b5"


def is_light() -> bool:
    return bool(QApplication.instance().property("irisLight"))


def ui_color(code: str) -> QColor:
    return QColor(_light(code) if is_light() and code.startswith("#") else code)


def themed_style(widget: QWidget, template: str) -> None:
    """Register only chrome styles, leaving dynamic swatches and artwork intact."""
    widget.setProperty("irisStyle", template)
    if is_light():
        template = re.sub(r"#[a-fA-F0-9]{6}\b", lambda m: _light(m[0].lower()), template)
        template = template.replace("rgba(34, 35, 42, 247)", "rgba(255, 255, 255, 247)")
    widget.setStyleSheet(template)


def set_light(enabled: bool) -> None:
    QApplication.instance().setProperty("irisLight", enabled)
    for widget in QApplication.allWidgets():
        if template := widget.property("irisStyle"):
            themed_style(widget, template)
        widget.update()
