"""Espectro de amplitud medio: original vs. procesado, con cortes del pasabanda."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg

from softradar.ui.widgets import CommaAxis


class SpectrumView(pg.PlotWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent, axisItems={"left": CommaAxis("left"), "bottom": CommaAxis("bottom")})
        self.setLabel("bottom", "Frecuencia (MHz)")
        self.setLabel("left", "Amplitud (dB)")
        self.setMenuEnabled(False)
        self.showGrid(x=True, y=True, alpha=0.25)
        self.addLegend(offset=(-10, 10))
        self.raw_curve = self.plot(pen=pg.mkPen((150, 150, 150), width=1.5), name="Original")
        self.proc_curve = self.plot(pen=pg.mkPen((20, 90, 200), width=2), name="Procesado")
        pen = pg.mkPen((210, 40, 40), width=1, style=pg.QtCore.Qt.PenStyle.DashLine)
        self.low_line = pg.InfiniteLine(angle=90, pen=pen, movable=False)
        self.high_line = pg.InfiniteLine(angle=90, pen=pen, movable=False)
        self.ant_line = pg.InfiniteLine(
            angle=90, pen=pg.mkPen((0, 150, 0), width=1, style=pg.QtCore.Qt.PenStyle.DotLine),
            label="antena", labelOpts={"position": 0.9, "color": (0, 120, 0)},
        )
        for ln in (self.low_line, self.high_line, self.ant_line):
            ln.hide()
            self.addItem(ln)
        self.setYRange(-60, 2)

    def set_raw(self, f: np.ndarray, a_db: np.ndarray) -> None:
        self.raw_curve.setData(f, a_db)
        self.setXRange(0, float(f[-1]) * 0.5)

    def set_processed(self, f: np.ndarray, a_db: np.ndarray) -> None:
        self.proc_curve.setData(f, a_db)

    def set_band(self, low: float | None, high: float | None) -> None:
        for ln, v in ((self.low_line, low), (self.high_line, high)):
            if v:
                ln.setValue(v)
                ln.show()
            else:
                ln.hide()

    def set_antenna(self, f_mhz: float | None) -> None:
        if f_mhz:
            self.ant_line.setValue(f_mhz)
            self.ant_line.show()
            self.setXRange(0, f_mhz * 4)
        else:
            self.ant_line.hide()
