"""Mapa del recorrido del perfil (CTM12) con los picks y las marcas."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout

from softradar.analysis.picks import records
from softradar.core.fmt import fmt_num
from softradar.core.model import Radargram
from softradar.export.crs import crs_name, to_crs
from softradar.ui.widgets import CommaAxis


class TrackMapDialog(QDialog):
    def __init__(self, rg: Radargram, picks=None, hyps=(), layer_colors=None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Mapa del recorrido")
        self.resize(760, 640)
        lay = QVBoxLayout(self)
        e, n, epsg, _ = to_crs(rg.gps.lon, rg.gps.lat, "ctm12")
        length = float(np.sum(np.hypot(np.diff(e), np.diff(n))))
        lay.addWidget(QLabel(f"{crs_name(epsg)} · longitud recorrida {fmt_num(length, 2)} m · "
                             f"{rg.n_traces} trazas"))
        self.plot = pg.PlotWidget(axisItems={"left": CommaAxis("left"), "bottom": CommaAxis("bottom")})
        self.plot.setAspectLocked(True)
        self.plot.showGrid(x=True, y=True, alpha=0.3)
        self.plot.setLabel("bottom", "Este (m)")
        self.plot.setLabel("left", "Norte (m)")
        self.plot.addLegend(offset=(10, 10))
        e0, n0 = float(e[0]), float(n[0])  # coordenadas relativas para no perder precisión en el dibujo
        self.plot.setTitle(f"Origen del dibujo: E {fmt_num(e0, 2)} · N {fmt_num(n0, 2)}")
        self.plot.plot(e - e0, n - n0, pen=pg.mkPen((255, 140, 0), width=3), name="Perfil")
        self.plot.plot([0], [0], pen=None, symbol="o", symbolBrush=(0, 160, 0), symbolSize=11, name="Inicio")
        self.plot.plot([e[-1] - e0], [n[-1] - n0], pen=None, symbol="s", symbolBrush=(200, 0, 0), symbolSize=10,
                       name="Fin")
        if len(rg.marks):
            m = np.asarray(rg.marks, dtype=int)
            m = m[(m >= 0) & (m < rg.n_traces)]
            self.plot.plot(e[m] - e0, n[m] - n0, pen=None, symbol="t", symbolBrush=(230, 160, 0), symbolSize=9,
                           name="Marcas")
        if picks is not None:
            recs = [r for r in records(picks, rg, hyps) if r.lon is not None]
            by: dict[str, list] = {}
            for r in recs:
                by.setdefault(r.layer, []).append(r)
            for name, rs in by.items():
                pe, pn, _, _ = to_crs([r.lon for r in rs], [r.lat for r in rs], "ctm12")
                col = (layer_colors or {}).get(name, "#000000")
                self.plot.plot(pe - e0, pn - n0, pen=None, symbol="o", symbolBrush=col, symbolSize=8, name=name)
        lay.addWidget(self.plot, 1)
