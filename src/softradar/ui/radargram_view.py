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
    # x (m), y (ns o m según el dominio), profundidad (m), índice de traza, amplitud
    sigCursor = Signal(float, float, float, int, float)
    # clic en modo de herramienta: x, y, botón (1 izq., 2 der.), modificadores (int)
    sigClicked = Signal(float, float, int, int)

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
        # interpretación: picks, horizontes, hipérbolas guardadas y la herramienta en curso
        self._overlay_items: list = []
        self.tool_curve = pg.PlotCurveItem(pen=pg.mkPen((0, 170, 255), width=2.5))
        self.tool_points = pg.ScatterPlotItem(size=9, pen=pg.mkPen((0, 90, 200), width=1.5),
                                              brush=pg.mkBrush(255, 255, 255, 200), symbol="o")
        self.tool_apex = pg.ScatterPlotItem(size=13, pen=pg.mkPen((0, 90, 200), width=2), brush=None, symbol="+")
        for it in (self.tool_curve, self.tool_points, self.tool_apex):
            it.setZValue(20)
            self.plot.addItem(it)
        self.tool_mode = "navigate"
        self.scene().sigMouseClicked.connect(self._on_click)

    # --- datos ---
    def set_radargram(self, rg: Radargram, reset_view: bool = False) -> None:
        geometry_changed = (
            self.rg is None
            or self.rg.data.shape != rg.data.shape  # p. ej. el tiempo cero cambia el n.º de muestras
            or self.rg.domain != rg.domain
            or abs(self.rg.y0 - rg.y0) > 1e-9
            or self.rg.x_m[-1] != rg.x_m[-1]
        )
        self.rg = rg
        x, y = rg.x_m, rg.y_axis
        dx = (x[-1] - x[0]) / max(rg.n_traces - 1, 1) if rg.n_traces > 1 else 1.0
        self.image.setImage(rg.data, autoLevels=False)
        self.image.setRect(
            QRectF(x[0] - dx / 2, y[0] - rg.dy / 2, (x[-1] - x[0]) + dx, rg.n_samples * rg.dy)
        )
        self.plot.setLabel("bottom", "Distancia (m)" if rg.distance_calibrated else "Traza (n.º)")
        self.plot.setLabel("left", rg.y_label)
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
        self.plot.showAxis("right", display.show_depth and not (self.rg is not None and self.rg.is_depth))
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
        t = rg.y_axis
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
        x, y = self.rg.x_m, self.rg.y_axis
        self.plot.getViewBox().setRange(xRange=(x[0], x[-1]), yRange=(y[0], y[-1]), padding=0)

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
        ti = int(np.clip(round((p.y() - rg.y0) / rg.dy), 0, rg.n_samples - 1))
        amp = float(rg.data[ti, xi])
        z = p.y() if rg.is_depth else rg.depth_from_time(p.y())
        self.sigCursor.emit(float(p.x()), float(p.y()), float(z), xi, amp)

    # --- herramientas e interpretación ---
    def set_tool_mode(self, mode: str) -> None:
        self.tool_mode = mode
        cursor = Qt.CursorShape.ArrowCursor if mode == "navigate" else Qt.CursorShape.CrossCursor
        self.viewport().setCursor(cursor)

    def _on_click(self, ev) -> None:
        if self.tool_mode == "navigate" or self.rg is None:
            return
        if ev.double() or not self.plot.sceneBoundingRect().contains(ev.scenePos()):
            return
        p = self.plot.getViewBox().mapSceneToView(ev.scenePos())
        button = 2 if ev.button() == Qt.MouseButton.RightButton else 1
        self.sigClicked.emit(float(p.x()), float(p.y()), button, int(ev.modifiers().value))
        ev.accept()

    def view_tolerance(self) -> tuple[float, float]:
        """Tolerancia de clic (≈ 8 píxeles) en unidades de datos."""
        vb = self.plot.getViewBox()
        (x0, x1), (y0, y1) = vb.viewRange()
        w, h = max(vb.width(), 1.0), max(vb.height(), 1.0)
        return abs(x1 - x0) * 8 / w, abs(y1 - y0) * 8 / h

    def clear_overlays(self) -> None:
        for it in self._overlay_items:
            self.plot.removeItem(it)
        self._overlay_items.clear()

    def set_overlays(self, layers: list[tuple], curves: list[tuple]) -> None:
        """layers: (color, xs, ys, kind, visible); curves: (color, xs, ys, etiqueta) de hipérbolas."""
        self.clear_overlays()
        for color, xs, ys, kind, visible in layers:
            if not visible or len(xs) == 0:
                continue
            if kind == "horizon" and len(xs) > 1:
                ln = pg.PlotCurveItem(np.asarray(xs), np.asarray(ys), pen=pg.mkPen(color, width=2))
                ln.setZValue(15)
                self.plot.addItem(ln)
                self._overlay_items.append(ln)
            sc = pg.ScatterPlotItem(np.asarray(xs), np.asarray(ys), size=9 if kind == "points" else 6,
                                    pen=pg.mkPen("w", width=1), brush=pg.mkBrush(color),
                                    symbol="o" if kind == "points" else "s")
            sc.setZValue(16)
            self.plot.addItem(sc)
            self._overlay_items.append(sc)
        for color, xs, ys, label in curves:
            c = pg.PlotCurveItem(np.asarray(xs), np.asarray(ys),
                                 pen=pg.mkPen(color, width=1.5, style=Qt.PenStyle.DashLine))
            c.setZValue(14)
            self.plot.addItem(c)
            self._overlay_items.append(c)
            if label:
                i = int(np.argmin(ys))
                t = pg.TextItem(label, color=color, anchor=(0.5, 1.2))
                t.setPos(float(xs[i]), float(ys[i]))
                t.setZValue(14)
                self.plot.addItem(t)
                self._overlay_items.append(t)

    def set_tool_overlay(self, curve: tuple | None = None, points: tuple | None = None,
                         apex: tuple | None = None) -> None:
        self.tool_curve.setData(*(curve if curve else ([], [])))
        self.tool_points.setData(*(points if points else ([], [])))
        self.tool_apex.setData(*(([apex[0]], [apex[1]]) if apex else ([], [])))
