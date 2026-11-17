"""Editor gráfico de la curva de ganancia por puntos (tiempo ↓, ganancia en dB →)."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QVBoxLayout

from softradar.core.model import Radargram
from softradar.ui.widgets import CommaAxis


class GainCurveDialog(QDialog):
    def __init__(self, points: list[list[float]], rg: Radargram | None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Curva de ganancia por puntos")
        self.resize(520, 640)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(
            "Arrastre los puntos para ajustar la curva. Clic sobre un tramo agrega un punto; "
            "clic derecho sobre un punto permite eliminarlo.\n"
            "Eje vertical: tiempo (ns). Eje horizontal: ganancia (dB). En gris: amplitud media "
            "del radargrama actual (dB relativos), como guía."
        ))
        self.plotw = pg.PlotWidget(axisItems={"left": CommaAxis("left"), "bottom": CommaAxis("bottom")})
        self.plotw.invertY(True)
        self.plotw.setLabel("left", "Tiempo (ns)")
        self.plotw.setLabel("bottom", "Ganancia (dB)")
        self.plotw.showGrid(x=True, y=True, alpha=0.3)
        lay.addWidget(self.plotw, 1)

        t_end = float(rg.t_ns[-1]) if rg is not None else max(p[0] for p in points)
        t_start = float(rg.t_ns[0]) if rg is not None else 0.0
        if rg is not None:
            env = np.mean(np.abs(rg.data), axis=1)
            env_db = 20 * np.log10(env / (env.max() or 1) + 1e-6)
            env_db = np.clip(env_db + 60, 0, None)  # 0 – 60 dB para que quepa en la gráfica
            self.plotw.plot(env_db, rg.t_ns, pen=pg.mkPen((170, 170, 170)))
        pos = [(g, t) for t, g in points]
        self.roi = pg.PolyLineROI(pos, closed=False, pen=pg.mkPen((200, 30, 30), width=2))
        self.plotw.addItem(self.roi)
        self.plotw.setXRange(-10, max(80, max(g for _, g in points) + 10))
        self.plotw.setYRange(t_start, t_end)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Aceptar")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def points(self) -> list[list[float]]:
        pts = []
        for _name, p in self.roi.getLocalHandlePositions():
            sp = self.roi.mapToParent(p)
            pts.append([float(sp.y()), float(sp.x())])  # (t, dB)
        pts.sort()
        return pts
