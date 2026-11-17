"""Diálogos: encabezado del archivo y exportación de figura."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from softradar.core.model import Radargram, epsr_from_velocity, velocity_from_epsr
from softradar.io.dzt import header_summary
from softradar.ui.widgets import LocaleDoubleSpinBox


def _buttons(dlg: QDialog, ok_text: str = "Aceptar") -> QDialogButtonBox:
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    bb.button(QDialogButtonBox.StandardButton.Ok).setText(ok_text)
    bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    return bb


class HeaderDialog(QDialog):
    """Muestra el encabezado y permite corregir los parámetros de adquisición."""

    def __init__(self, rg: Radargram, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Encabezado del archivo")
        self.resize(560, 680)
        lay = QVBoxLayout(self)
        rows = header_summary(rg) if rg.header else [("Archivo", rg.source_path)]
        table = QTableWidget(len(rows), 2)
        table.setHorizontalHeaderLabels(["Campo", "Valor"])
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for i, (k, v) in enumerate(rows):
            table.setItem(i, 0, QTableWidgetItem(k))
            table.setItem(i, 1, QTableWidgetItem(v))
        table.resizeColumnToContents(0)
        lay.addWidget(table, 1)

        box = QGroupBox("Parámetros de adquisición (corregibles)")
        form = QFormLayout(box)
        self.epsr = LocaleDoubleSpinBox()
        self.epsr.setRange(1.0, 81.0)
        self.epsr.setDecimals(2)
        self.epsr.setValue(rg.epsr)
        self.epsr.setToolTip("Constante dieléctrica relativa del medio. Aire 1; arena seca 3–5; "
                             "suelo húmedo 10–30; concreto 6–10; agua 81.")
        self.vel = LocaleDoubleSpinBox()
        self.vel.setRange(0.01, 0.2998)
        self.vel.setDecimals(4)
        self.vel.setSingleStep(0.001)
        self.vel.setSuffix(" m/ns")
        self.vel.setValue(rg.v_m_ns)
        self.vel.setToolTip("Velocidad de propagación v = c/√εr, usada para el eje de profundidad.")
        self.epsr.valueChanged.connect(self._from_epsr)
        self.vel.valueChanged.connect(self._from_vel)
        self.freq = LocaleDoubleSpinBox()
        self.freq.setRange(0, 10000)
        self.freq.setDecimals(0)
        self.freq.setSuffix(" MHz")
        self.freq.setValue(rg.antenna_mhz or 0)
        self.freq.setToolTip("Frecuencia central de la antena. Se usa para sugerir parámetros de filtros.")
        self.spm = LocaleDoubleSpinBox()
        self.spm.setRange(0, 10000)
        self.spm.setDecimals(3)
        self.spm.setSuffix(" trazas/m")
        spm0 = (1.0 / (rg.x_m[1] - rg.x_m[0])) if rg.distance_calibrated and rg.n_traces > 1 else 0.0
        self.spm.setValue(spm0)
        self.spm.setToolTip("Trazas por metro (rueda odométrica). 0 = sin calibrar: el eje "
                            "horizontal se muestra en número de traza.")
        form.addRow("Constante dieléctrica (εr):", self.epsr)
        form.addRow("Velocidad:", self.vel)
        form.addRow("Frecuencia de antena:", self.freq)
        form.addRow("Trazas por metro:", self.spm)
        lay.addWidget(box)
        lay.addWidget(_buttons(self, "Aplicar"))
        self._sync = False

    def _from_epsr(self, e: float) -> None:
        if self._sync:
            return
        self._sync = True
        self.vel.setValue(velocity_from_epsr(e))
        self._sync = False

    def _from_vel(self, v: float) -> None:
        if self._sync:
            return
        self._sync = True
        self.epsr.setValue(epsr_from_velocity(v))
        self._sync = False

    def values(self) -> dict:
        return {
            "v_m_ns": self.vel.value(),
            "antenna_mhz": self.freq.value() or None,
            "spm": self.spm.value(),
        }


class ExportDialog(QDialog):
    def __init__(self, default_title: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Exportar figura")
        form = QFormLayout(self)
        self.title = QLineEdit(default_title)
        self.title.setToolTip("Título que aparece en la parte superior de la figura.")
        self.width = LocaleDoubleSpinBox()
        self.width.setRange(5, 120)
        self.width.setDecimals(1)
        self.width.setSuffix(" cm")
        self.width.setValue(25)
        self.height = LocaleDoubleSpinBox()
        self.height.setRange(3, 80)
        self.height.setDecimals(1)
        self.height.setSuffix(" cm")
        self.height.setValue(12)
        self.dpi = QComboBox()
        for d in (150, 300, 600):
            self.dpi.addItem(f"{d} dpi", d)
        self.dpi.setCurrentIndex(1)
        self.dpi.setToolTip("Resolución. 300 dpi es el estándar para informes impresos.")
        form.addRow("Título:", self.title)
        form.addRow("Ancho del radargrama:", self.width)
        form.addRow("Alto del radargrama:", self.height)
        form.addRow("Resolución:", self.dpi)
        form.addRow(QLabel("La figura incluye ejes de distancia, tiempo y profundidad, barra de "
                           "color, barra de escala, nombre del archivo y el flujo aplicado."))
        form.addRow(_buttons(self, "Exportar…"))
