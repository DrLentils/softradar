"""Visor de radargrama (B-scan) con pyqtgraph: zoom/pan fluido, ejes duales tiempo/profundidad."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPen
from PySide6.QtWidgets import QGraphicsPathItem

from softradar.core.display import COLORMAPS, DisplaySettings, clip_limits, wiggle_indices, wiggle_offsets
from softradar.core.model import Radargram
from softradar.ui.widgets import CommaAxis, DepthAxis


class RadargramView(pg.GraphicsLayoutWidget):
    # x (m), t (ns), profundidad (m), índice de traza, amplitud
    sigCursor = Signal(float, float, float, int, float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.depth_axis = DepthAxis("right")
        self.plot: pg.PlotItem = self.addPlot(
            axisItems={"left": CommaAxis("left"), "bottom": CommaAxis("bottom"), "right": self.depth_axis}
        )
        self.plot.showAxis("right")
        self.plot.invertY(True)
        self.plot.setMenuEnabled(False)
        self.plot.getViewBox().setDefaultPadding(0.0)
        self.image = pg.ImageItem(autoDownsample=True)
        self.plot.addItem(self.image)
        self.plot.setLabel("left", "Tiempo doble de viaje (ns)")
        self.plot.setLabel("bottom", "Distancia (m)")
        self.plot.setLabel("right", "Profundidad (m)")
        self._mark_lines: list[pg.InfiniteLine] = []
        self.show_marks = True
        self.rg: Radargram | None = None
        self.display = DisplaySettings()
        self.scene().sigMouseMoved.connect(self._on_mouse)
        # wiggle: líneas (una curva con cortes NaN) y relleno del semiciclo positivo
        self.wiggle_line = pg.PlotCurveItem(pen=pg.mkPen((0, 0, 0), width=0.8), connect="finite")
        self.wiggle_fill = QGraphicsPathItem()
        self.wiggle_fill.setPen(QPen(Qt.PenStyle.NoPen))
        for it, z in ((self.wiggle_fill, 5), (self.wiggle_line, 6)):
            it.setZValue(z)
            self.plot.addItem(it)
            it.setVisible(False)
        self._lim = 1.0
        self._wiggle_timer = QTimer(self)
        self._wiggle_timer.setSingleShot(True)
        self._wiggle_timer.setInterval(40)
        self._wiggle_timer.timeout.connect(self._update_wiggles)
        self.plot.getViewBox().sigRangeChanged.connect(lambda *_: self._schedule_wiggles())

    # --- datos ---
    def set_radargram(self, rg: Radargram, reset_view: bool = False) -> None:
        geometry_changed = (
            self.rg is None
            or self.rg.data.shape != rg.data.shape  # p. ej. el tiempo cero cambia el n.º de muestras
            or abs(self.rg.t_ns[0] - rg.t_ns[0]) > 1e-9
            or self.rg.x_m[-1] != rg.x_m[-1]
        )
        self.rg = rg
        x, t = rg.x_m, rg.t_ns
        dx = (x[-1] - x[0]) / max(rg.n_traces - 1, 1) if rg.n_traces > 1 else 1.0
        self.image.setImage(rg.data, autoLevels=False)
        self.image.setRect(
            QRectF(x[0] - dx / 2, t[0] - rg.dt_ns / 2, (x[-1] - x[0]) + dx, rg.n_samples * rg.dt_ns)
        )
        self.plot.setLabel("bottom", "Distancia (m)" if rg.distance_calibrated else "Traza (n.º)")
        self.depth_axis.set_velocity(rg.v_m_ns)
        self.plot.setLabel(
            "right", f"Profundidad (m) · v = {rg.v_m_ns:.3f} m/ns".replace(".", ",")
        )
        self.apply_display(self.display)
        self._draw_marks()
        if reset_view or geometry_changed:
            self.reset_view()

    def apply_display(self, display: DisplaySettings) -> None:
        self.display = display
        cmap = pg.colormap.get(COLORMAPS.get(display.colormap, "gray"), source="matplotlib")
        self.image.setLookupTable(cmap.getLookupTable(nPts=256))
        if self.rg is not None:
            self._lim = clip_limits(self.rg.data, display.clip_pct, display.gain_display)[1]
            self.image.setLevels((-self._lim, self._lim))
        self.plot.showAxis("right", display.show_depth)
        self.image.setVisible(display.view_mode != "wiggle")
        self._update_wiggles()

    # --- wiggle ---
    def _schedule_wiggles(self) -> None:
        if self.display.view_mode != "image":
            self._wiggle_timer.start()

    def _update_wiggles(self) -> None:
        on = self.rg is not None and self.display.view_mode in ("wiggle", "both")
        self.wiggle_line.setVisible(on)
        self.wiggle_fill.setVisible(on)
        if not on:
            return
        rg = self.rg
        x = np.asarray(rg.x_m, dtype=np.float64)
        (x0, x1), _ = self.plot.getViewBox().viewRange()
        i0 = int(np.searchsorted(x, x0, side="left")) - 1
        i1 = int(np.searchsorted(x, x1, side="right")) + 1
        idx = wiggle_indices(max(0, i0), min(rg.n_traces, i1), self.display.wiggle_max_traces)
        if idx.size == 0:
            return
        spacing = float(x[idx[1]] - x[idx[0]]) if idx.size > 1 else (
            float(x[1] - x[0]) if rg.n_traces > 1 else 1.0)
        off = wiggle_offsets(rg.data, idx, self._lim, spacing)  # (ns, n)
        t = rg.t_ns
        nan = np.full((1, idx.size), np.nan)
        xl = np.vstack([x[idx] + off, nan]).T.ravel()
        yl = np.vstack([np.repeat(t[:, None], idx.size, axis=1), nan]).T.ravel()
        self.wiggle_line.setData(xl, yl)
        base = x[idx][None, :]
        pos = base + np.clip(off, 0, None)
        xf = np.vstack([base, pos, base, nan]).T.ravel()
        tt = np.concatenate([[t[0]], t, [t[-1]], [np.nan]])
        yf = np.tile(tt, idx.size)
        path = pg.arrayToQPath(xf, yf, connect="finite")
        self.wiggle_fill.setPath(path)
        dark = self.display.view_mode == "wiggle"
        self.wiggle_fill.setBrush(QBrush(QColor(0, 0, 0, 255 if dark else 170)))
        self.wiggle_line.setPen(pg.mkPen((0, 0, 0), width=0.8 if dark else 0.6))

    def reset_view(self) -> None:
        if self.rg is None:
            return
        x, t = self.rg.x_m, self.rg.t_ns
        self.plot.getViewBox().setRange(xRange=(x[0], x[-1]), yRange=(t[0], t[-1]), padding=0)

    def set_show_marks(self, on: bool) -> None:
        self.show_marks = on
        self._draw_marks()

    def _draw_marks(self) -> None:
        for ln in self._mark_lines:
            self.plot.removeItem(ln)
        self._mark_lines.clear()
        if not self.show_marks or self.rg is None or len(self.rg.marks) == 0:
            return
        pen = pg.mkPen((230, 160, 0), width=1, style=pg.QtCore.Qt.PenStyle.DashLine)
        for i, m in enumerate(self.rg.marks):
            if 0 <= m < self.rg.n_traces:
                ln = pg.InfiniteLine(pos=float(self.rg.x_m[m]), angle=90, pen=pen, movable=False,
                                     label=f"M{i + 1}", labelOpts={"position": 0.02, "color": (200, 120, 0)})
                self.plot.addItem(ln)
                self._mark_lines.append(ln)

    # --- cursor ---
    def _on_mouse(self, pos) -> None:
        if self.rg is None or not self.plot.sceneBoundingRect().contains(pos):
            return
        p = self.plot.getViewBox().mapSceneToView(pos)
        rg = self.rg
        xi = int(np.clip(np.searchsorted(rg.x_m, p.x()), 0, rg.n_traces - 1))
        if xi > 0 and abs(rg.x_m[xi - 1] - p.x()) < abs(rg.x_m[xi] - p.x()):
            xi -= 1
        ti = int(np.clip(round((p.y() - rg.t0_ns) / rg.dt_ns), 0, rg.n_samples - 1))
        amp = float(rg.data[ti, xi])
        self.sigCursor.emit(float(p.x()), float(p.y()), float(rg.depth_from_time(p.y())), xi, amp)
