"""Panel de parámetros generado a partir de ParamSpec, con ayuda en español y tooltips."""

from __future__ import annotations

import copy
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from softradar.core.fmt import fmt_num
from softradar.core.model import Radargram
from softradar.core.params import ParamSpec
from softradar.processing.base import StepDef
from softradar.ui.gain_editor import GainCurveDialog
from softradar.ui.widgets import LocaleDoubleSpinBox


def _tooltip(p: ParamSpec) -> str:
    tip = f"<b>{p.label}</b>"
    if p.unit:
        tip += f" ({p.unit})"
    tip += f"<br>{p.tooltip}"
    if p.typical:
        tip += f"<br><i>Típico: {p.typical}</i>"
    return tip


class ParamPanel(QWidget):
    paramsChanged = Signal(dict)
    helpRequested = Signal(str)  # id del paso

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.step: StepDef | None = None
        self.params: dict[str, Any] = {}
        self.rg: Radargram | None = None
        self._editors: dict[str, tuple[QWidget, QLabel]] = {}
        self._building = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.help = QTextBrowser()
        self.help.setOpenExternalLinks(False)
        self.help.setMinimumHeight(140)
        lay.addWidget(self.help, 1)
        self.form_host = QWidget()
        self.form = QFormLayout(self.form_host)
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        lay.addWidget(self.form_host)
        row = QHBoxLayout()
        self.btn_suggest = QPushButton("Valores sugeridos")
        self.btn_suggest.setToolTip(
            "Restablece los valores recomendados según los datos (frecuencia de antena, rango)."
        )
        self.btn_suggest.clicked.connect(self._on_suggest)
        self.btn_help = QPushButton("Ayuda del paso")
        self.btn_help.setToolTip("Abre el manual en la sección de este paso (F1).")
        self.btn_help.clicked.connect(lambda: self.step and self.helpRequested.emit(self.step.id))
        row.addWidget(self.btn_help)
        row.addStretch(1)
        row.addWidget(self.btn_suggest)
        lay.addLayout(row)
        self.clear()

    def set_radargram(self, rg: Radargram | None) -> None:
        self.rg = rg

    def clear(self) -> None:
        self.step = None
        self._clear_form()
        self.help.setHtml(
            "<h3>Parámetros</h3><p>Seleccione un paso del flujo para ver su ayuda y editar sus "
            "parámetros. Agregue pasos con el botón <b>Agregar paso</b> o el menú "
            "<b>Procesamiento</b>.</p>"
        )
        self.btn_suggest.setEnabled(False)
        self.btn_help.setEnabled(False)

    def _clear_form(self) -> None:
        while self.form.rowCount():
            self.form.removeRow(0)
        self._editors.clear()

    def set_step(self, step: StepDef, params: dict[str, Any]) -> None:
        self._building = True
        self.step = step
        self.params = copy.deepcopy(params)
        self._clear_form()
        self.help.setHtml(step.help_html())
        for p in step.params:
            w = self._make_editor(p, self.params[p.name])
            w.setToolTip(_tooltip(p))
            label = QLabel(f"{p.label}{f' ({p.unit})' if p.unit and p.kind != 'points' else ''}:")
            label.setToolTip(_tooltip(p))
            self.form.addRow(label, w)
            self._editors[p.name] = (w, label)
        self._update_visibility()
        self.btn_suggest.setEnabled(True)
        self.btn_help.setEnabled(True)
        self._building = False

    def _make_editor(self, p: ParamSpec, value: Any) -> QWidget:
        if p.kind == "float":
            w = LocaleDoubleSpinBox()
            w.setDecimals(p.decimals)
            w.setRange(p.minimum if p.minimum is not None else -1e9, p.maximum if p.maximum is not None else 1e9)
            w.setSingleStep(p.step)
            if p.unit:
                w.setSuffix(f" {p.unit}")
            w.setValue(float(value))
            w.valueChanged.connect(lambda v, n=p.name: self._set(n, float(v)))
        elif p.kind == "int":
            w = QSpinBox()
            lo = int(p.minimum) if p.minimum is not None else -(10**9)
            hi = int(p.maximum) if p.maximum is not None else 10**9
            w.setRange(lo, hi)
            w.setSingleStep(int(p.step))
            w.setKeyboardTracking(False)
            if p.unit:
                w.setSuffix(f" {p.unit}")
            w.setValue(int(value))
            w.valueChanged.connect(lambda v, n=p.name: self._set(n, int(v)))
        elif p.kind == "bool":
            w = QCheckBox()
            w.setChecked(bool(value))
            w.toggled.connect(lambda v, n=p.name: self._set(n, bool(v)))
        elif p.kind == "choice":
            w = QComboBox()
            for val, lab in p.choices:
                w.addItem(lab, val)
            w.setCurrentIndex(max(0, w.findData(value)))
            w.currentIndexChanged.connect(lambda _i, n=p.name, cb=w: self._set(n, cb.currentData()))
        elif p.kind == "points":
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            lbl = QLabel(self._points_text(value, p))
            lbl.setWordWrap(True)
            btn = QPushButton("Editar tabla…" if p.editor == "table" else "Editar curva…")
            btn.clicked.connect(lambda _=False, n=p.name, lb=lbl: self._edit_points(n, lb))
            h.addWidget(lbl, 1)
            h.addWidget(btn)
        else:  # pragma: no cover
            raise ValueError(p.kind)
        return w

    @staticmethod
    def _points_text(pts, spec: ParamSpec | None = None) -> str:
        if spec is not None and spec.editor == "table":
            u = [x.strip() for x in spec.unit.split(",")] + ["", ""]
            d0, d1 = spec.point_decimals
            return " · ".join(f"{fmt_num(a, d0)} {u[0]}: {fmt_num(b, d1)} {u[1]}" for a, b in pts)
        return " · ".join(f"{fmt_num(t, 1)} ns: {fmt_num(g, 1)} dB" for t, g in pts)

    def _edit_points(self, name: str, label: QLabel) -> None:
        spec = self.step.spec(name)
        if spec.editor == "table":
            from softradar.ui.table_editor import PointsTableDialog

            dlg = PointsTableDialog(spec, self.params[name], self)
            if dlg.exec():
                pts = dlg.points()
                label.setText(self._points_text(pts, spec))
                self._set(name, pts)
            return
        dlg = GainCurveDialog(self.params[name], self.rg, self)
        if dlg.exec():
            pts = dlg.points()
            if len(pts) >= 2:
                label.setText(self._points_text(pts))
                self._set(name, pts)

    def _set(self, name: str, value: Any) -> None:
        if self._building or self.step is None:
            return
        self.params[name] = value
        self._update_visibility()
        self.paramsChanged.emit(copy.deepcopy(self.params))

    def _update_visibility(self) -> None:
        if self.step is None:
            return
        for p in self.step.params:
            w, lab = self._editors[p.name]
            vis = p.is_active(self.params)
            w.setVisible(vis)
            lab.setVisible(vis)

    def _on_suggest(self) -> None:
        if self.step is None:
            return
        params = self.step.defaults(self.rg)
        self.set_step(self.step, params)
        self.paramsChanged.emit(copy.deepcopy(params))
