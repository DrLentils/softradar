"""Editor de tabla para parámetros de tipo «puntos» con ``editor="table"`` (p. ej. capas de velocidad)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from softradar.core.fmt import fmt_num, parse_num
from softradar.core.params import ParamSpec


class PointsTableDialog(QDialog):
    def __init__(self, spec: ParamSpec, rows: list[list[float]], parent=None) -> None:
        super().__init__(parent)
        self.spec = spec
        self.setWindowTitle(spec.label)
        self.resize(460, 380)
        lay = QVBoxLayout(self)
        hint = QLabel(spec.tooltip + "\nSe acepta coma o punto decimal.")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(list(spec.columns))
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for r in rows:
            self._add_row(r)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        b_add, b_del = QPushButton("Agregar fila"), QPushButton("Quitar fila")
        b_add.clicked.connect(lambda: self._add_row(self._next_row()))
        b_del.clicked.connect(self._remove_row)
        row.addWidget(b_add)
        row.addWidget(b_del)
        row.addStretch(1)
        lay.addLayout(row)
        self.error = QLabel("")
        self.error.setStyleSheet("color:#b00")
        lay.addWidget(self.error)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Aceptar")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _add_row(self, vals) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, v in enumerate(vals):
            self.table.setItem(r, c, QTableWidgetItem(fmt_num(v, self.spec.point_decimals[c])))

    def _remove_row(self) -> None:
        if self.table.rowCount() > 1:
            self.table.removeRow(max(0, self.table.currentRow()))

    def _next_row(self) -> list[float]:
        try:
            last = self.points()[-1]
            return [last[0] + 10.0, last[1]]
        except (ValueError, IndexError):
            return [0.0, 0.1]

    def points(self) -> list[list[float]]:
        out = []
        for r in range(self.table.rowCount()):
            vals = []
            for c in range(2):
                it = self.table.item(r, c)
                vals.append(parse_num(it.text() if it else ""))
            out.append(vals)
        return self.spec.validate(out)

    def _accept(self) -> None:
        try:
            self.points()
        except (TypeError, ValueError) as exc:
            self.error.setText(f"Revise la tabla: {exc}")
            return
        self.accept()
