"""Widgets auxiliares y configuración regional."""

from __future__ import annotations

import os

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QLocale, QSettings, Qt
from PySide6.QtGui import QKeySequence, QValidator
from PySide6.QtWidgets import QDoubleSpinBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from softradar.core.fmt import fmt_num, parse_num

LOCALE_CO = QLocale(QLocale.Language.Spanish, QLocale.Country.Colombia)


def app_settings() -> QSettings:
    """Preferencias de la app. Con SOFTRADAR_DATA_DIR (pruebas, instalaciones portables) se usan
    en un .ini dentro de esa carpeta en lugar de las preferencias del sistema."""
    d = os.environ.get("SOFTRADAR_DATA_DIR")
    if d:
        os.makedirs(d, exist_ok=True)
        return QSettings(os.path.join(d, "preferencias.ini"), QSettings.Format.IniFormat)
    return QSettings("SoftRadar", "SoftRadar")


def setup_locale_and_pyqtgraph() -> None:
    QLocale.setDefault(LOCALE_CO)
    pg.setConfigOptions(imageAxisOrder="row-major", antialias=False, background="w", foreground="k")


class LocaleDoubleSpinBox(QDoubleSpinBox):
    """Muestra coma decimal y acepta coma o punto al escribir."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setLocale(LOCALE_CO)
        self.setKeyboardTracking(False)
        self.setGroupSeparatorShown(False)

    def textFromValue(self, value: float) -> str:  # noqa: N802 (API Qt)
        return fmt_num(value, self.decimals())

    def valueFromText(self, text: str) -> float:  # noqa: N802
        t = text.replace(self.suffix(), "").replace(self.prefix(), "").strip()
        try:
            return parse_num(t)
        except ValueError:
            return self.value()

    def validate(self, text: str, pos: int):  # noqa: D401
        t = text.replace(self.suffix(), "").replace(self.prefix(), "").strip()
        if t in ("", "-", ",", ".", "-,", "-."):
            return QValidator.State.Intermediate, text, pos
        try:
            v = parse_num(t)
        except ValueError:
            return QValidator.State.Invalid, text, pos
        if v < self.minimum() or v > self.maximum():
            return QValidator.State.Intermediate, text, pos
        return QValidator.State.Acceptable, text, pos


class CommaAxis(pg.AxisItem):
    """Eje con coma decimal."""

    def tickStrings(self, values, scale, spacing):  # noqa: N802
        if spacing <= 0:
            return [""] * len(values)
        step = spacing * scale
        dec = max(0, int(-np.floor(np.log10(step)))) if step < 1 else 0
        return [fmt_num(v * scale, dec) for v in values]


class DepthAxis(pg.AxisItem):
    """Eje de profundidad (m) ligado a un eje de tiempo (ns): z = v · (t) / 2."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.v_m_ns = 0.1

    def set_velocity(self, v: float) -> None:
        self.v_m_ns = v
        self.picture = None
        self.update()

    def tickValues(self, minVal, maxVal, size):  # noqa: N802
        f = self.v_m_ns / 2.0
        levels = super().tickValues(minVal * f, maxVal * f, size)
        return [(spacing / f, [v / f for v in vals]) for spacing, vals in levels]

    def tickStrings(self, values, scale, spacing):  # noqa: N802
        f = self.v_m_ns / 2.0
        d_spacing = spacing * f
        dec = 0 if d_spacing >= 1 else (1 if d_spacing >= 0.1 else 2)
        return [fmt_num(v * f, dec) for v in values]


class EmptyState(QWidget):
    """Página que se muestra mientras no hay un radargrama abierto."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("emptyState")
        title = QLabel("Abra un radargrama")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        f = title.font()
        f.setPointSizeF(f.pointSizeF() * 1.8)
        f.setBold(True)
        title.setFont(f)
        shortcut = QKeySequence(QKeySequence.StandardKey.Open).toString(QKeySequence.SequenceFormat.NativeText)
        hint = QLabel(
            f"Archivo → Abrir radargrama… ({shortcut})\n"
            "Formatos: GSSI .DZT. Si no tiene datos a mano, cree el archivo de demostración."
        )
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("color: palette(placeholder-text);")
        self.btn_open = QPushButton("Abrir radargrama…")
        self.btn_open.setDefault(True)
        self.btn_demo = QPushButton("Abrir demostración…")
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.btn_open)
        buttons.addWidget(self.btn_demo)
        buttons.addStretch(1)
        lay = QVBoxLayout(self)
        lay.addStretch(1)
        lay.addWidget(title)
        lay.addSpacing(8)
        lay.addWidget(hint)
        lay.addSpacing(16)
        lay.addLayout(buttons)
        lay.addStretch(1)
