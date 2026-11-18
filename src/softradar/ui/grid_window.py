"""Ventana de rejillas 3D: perfiles paralelos → volumen, cortes en tiempo/profundidad y vista 3D."""

from __future__ import annotations

import copy
import os
import threading

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSlider,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from softradar.analysis.volume import (
    ATTRIBUTES,
    GridLayout,
    Volume,
    build_volume,
    export_slice_png,
    export_slices_kmz,
    gps_slice,
    local_slice_to_en,
    volume_slice,
)
from softradar.core.display import DisplaySettings
from softradar.core.fmt import fmt_num
from softradar.io.registry import ASCII_EXTS, READERS, file_filter, read_any, resolve_data_path
from softradar.processing.flow import Flow, FlowRunner
from softradar.processing.templates import BUILTIN_TEMPLATES, template_flow
from softradar.ui.widgets import CommaAxis, LocaleDoubleSpinBox

SLICE_CMAPS = {"Viridis": "viridis", "Magma": "magma", "Jet suave (turbo)": "turbo", "Gris": "gray",
               "Sísmica": "seismic"}


class _Bridge(QObject):
    progress = Signal(int, int, str)
    done = Signal(object)
    failed = Signal(str)


class GridWindow(QWidget):
    built = Signal()

    def __init__(self, flow: Flow, display: DisplaySettings, start_dir: str = "", parent=None) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle("Rejilla 3D y cortes en tiempo")
        self.resize(1300, 820)
        self.flow = copy.deepcopy(flow)
        self.display = display
        self.start_dir = start_dir or os.path.expanduser("~")
        self.volume: Volume | None = None
        self.gps_rgs: list = []
        self._thread: threading.Thread | None = None
        self._gl = None
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self._build_left())
        split.addWidget(self._build_right())
        split.setSizes([400, 900])
        lay = QVBoxLayout(self)
        lay.addWidget(split)
        self.bridge = _Bridge()
        self.bridge.progress.connect(self._on_progress, Qt.ConnectionType.QueuedConnection)
        self.bridge.done.connect(self._on_built, Qt.ConnectionType.QueuedConnection)
        self.bridge.failed.connect(self._on_failed, Qt.ConnectionType.QueuedConnection)
        self._update_mode()

    # ------------------------------------------------------------------- panel izquierdo
    def _build_left(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        box = QGroupBox("Perfiles (el orden define la línea 1, 2, 3…)")
        bl = QVBoxLayout(box)
        self.files = QListWidget()
        self.files.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        bl.addWidget(self.files, 1)
        row = QHBoxLayout()
        for text, fn in (("Agregar…", self._add_files), ("Carpeta…", self._add_dir), ("Quitar", self._remove),
                         ("▲", lambda: self._move(-1)), ("▼", lambda: self._move(1))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        bl.addLayout(row)
        lay.addWidget(box, 1)

        geo = QGroupBox("Geometría")
        gl = QFormLayout(geo)
        self.rb_local = QRadioButton("Rejilla local (líneas paralelas)")
        self.rb_gps = QRadioButton("Posiciones GPS de cada traza")
        self.rb_local.setChecked(True)
        grp = QButtonGroup(self)
        grp.addButton(self.rb_local)
        grp.addButton(self.rb_gps)
        gl.addRow(self.rb_local)
        gl.addRow(self.rb_gps)

        def spin(lo, hi, dec, val, suf=" m"):
            s = LocaleDoubleSpinBox()
            s.setRange(lo, hi)
            s.setDecimals(dec)
            s.setSuffix(suf)
            s.setValue(val)
            return s

        self.sp_spacing = spin(0.01, 1000, 3, 0.5)
        self.sp_spacing.setToolTip("Distancia entre líneas paralelas consecutivas.")
        self.sp_y0 = spin(-1e5, 1e5, 2, 0.0)
        self.ck_zigzag = QCheckBox("Zigzag (líneas pares recorridas en sentido contrario)")
        self.sp_dx = spin(0.001, 10, 3, 0.05)
        self.sp_dx.setToolTip("Paso de la rejilla a lo largo de las líneas.")
        self.sp_dy = spin(0.001, 100, 3, 0.1)
        self.sp_dy.setToolTip("Paso entre líneas en la rejilla: menor que la separación interpola entre perfiles.")
        self.sp_cell = spin(0.005, 100, 3, 0.1)
        self.sp_maxd = spin(0.01, 1000, 2, 1.0)
        self.sp_maxd.setToolTip("Celdas más lejanas que esto de cualquier traza quedan sin dato.")
        for label, wdg in (("Separación entre líneas:", self.sp_spacing), ("Posición de la línea 1:", self.sp_y0),
                           ("", self.ck_zigzag), ("Paso a lo largo:", self.sp_dx), ("Paso entre líneas:", self.sp_dy),
                           ("Tamaño de celda (GPS):", self.sp_cell), ("Distancia máxima (GPS):", self.sp_maxd)):
            gl.addRow(label, wdg)
        self.box_geo = QGroupBox("Ubicar la rejilla local (opcional, para exportar con coordenadas)")
        self.box_geo.setCheckable(True)
        self.box_geo.setChecked(False)
        fg = QFormLayout(self.box_geo)
        self.sp_e0 = spin(0, 1e8, 3, 4_880_000.0)
        self.sp_n0 = spin(0, 1e8, 3, 2_067_000.0)
        self.sp_az = spin(0, 360, 2, 90.0, " °")
        self.sp_az.setToolTip("Rumbo de las líneas (desde el norte, sentido horario). La línea 2 queda a la "
                              "izquierda de la 1 según ese sentido.")
        fg.addRow("Inicio de la línea 1 — Este (CTM12):", self.sp_e0)
        fg.addRow("Inicio de la línea 1 — Norte (CTM12):", self.sp_n0)
        fg.addRow("Rumbo de las líneas:", self.sp_az)
        lay.addWidget(geo)
        lay.addWidget(self.box_geo)
        self.cb_flow = QComboBox()
        self.cb_flow.addItem(f"Flujo actual ({len(self.flow.steps)} pasos)", None)
        for t in BUILTIN_TEMPLATES:
            self.cb_flow.addItem(f"Plantilla: {t.name}", t)
        fl = QFormLayout()
        fl.addRow("Flujo aplicado a cada perfil:", self.cb_flow)
        lay.addLayout(fl)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.btn_build = QPushButton("Construir rejilla")
        self.btn_build.setDefault(True)
        self.btn_build.clicked.connect(lambda: self.start_build())
        lay.addWidget(self.progress)
        lay.addWidget(self.status)
        lay.addWidget(self.btn_build)
        self.rb_local.toggled.connect(self._update_mode)
        return w

    def _update_mode(self, *_a) -> None:
        local = self.rb_local.isChecked()
        for wdg in (self.sp_spacing, self.sp_y0, self.ck_zigzag, self.sp_dx, self.sp_dy, self.box_geo):
            wdg.setEnabled(local)
        for wdg in (self.sp_cell, self.sp_maxd):
            wdg.setEnabled(not local)

    def paths(self) -> list[str]:
        return [self.files.item(i).text() for i in range(self.files.count())]

    def add_paths(self, paths: list[str]) -> None:
        have = set(self.paths())
        for p in paths:
            p = resolve_data_path(p)
            if p not in have:
                self.files.addItem(p)
                have.add(p)

    def _add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Perfiles de la rejilla", self.start_dir, file_filter())
        if paths:
            self.start_dir = os.path.dirname(paths[0])
            self.add_paths(sorted(paths))

    def _add_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Carpeta de la rejilla", self.start_dir)
        if d:
            exts = tuple(e for e in READERS if e not in ASCII_EXTS)
            self.add_paths(sorted(os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith(exts)))

    def _remove(self) -> None:
        for it in self.files.selectedItems():
            self.files.takeItem(self.files.row(it))

    def _move(self, d: int) -> None:
        r = self.files.currentRow()
        j = r + d
        if 0 <= r < self.files.count() and 0 <= j < self.files.count():
            it = self.files.takeItem(r)
            self.files.insertItem(j, it)
            self.files.setCurrentRow(j)

    # ------------------------------------------------------------------- construcción
    def start_build(self, sync: bool = False) -> bool:
        paths = self.paths()
        if len(paths) < (2 if self.rb_local.isChecked() else 1):
            QMessageBox.information(self, "Rejilla", "Agregue al menos dos perfiles paralelos.")
            return False
        tpl = self.cb_flow.currentData()
        local = self.rb_local.isChecked()
        layout = GridLayout(self.sp_spacing.value(), self.sp_y0.value(), self.ck_zigzag.isChecked())
        dx, dy = self.sp_dx.value(), self.sp_dy.value()
        georef = (self.sp_e0.value(), self.sp_n0.value(), self.sp_az.value()) if self.box_geo.isChecked() else None

        def work():
            try:
                rgs = []
                for k, p in enumerate(paths):
                    self.bridge.progress.emit(k, len(paths), os.path.basename(p))
                    rg = read_any(p)[0]
                    flow = template_flow(tpl, rg) if tpl is not None else self.flow
                    rgs.append(FlowRunner().run(rg, flow))
                self.bridge.progress.emit(len(paths), len(paths), "")
                if local:
                    vol = build_volume(rgs, layout, dx, [os.path.basename(p) for p in paths], dy_m=dy)
                    if georef is not None:
                        vol.origin_e, vol.origin_n, vol.azimuth_deg = georef
                    self.bridge.done.emit(("local", vol))
                else:
                    if any(rg.gps is None for rg in rgs):
                        raise ValueError("Hay perfiles sin GPS: use la rejilla local o georreferencie los perfiles.")
                    self.bridge.done.emit(("gps", rgs))
            except Exception as exc:  # noqa: BLE001
                self.bridge.failed.emit(str(exc))

        self.btn_build.setEnabled(False)
        self.progress.setRange(0, len(paths))
        self.progress.setVisible(True)
        if sync:
            work()
            return True
        self._thread = threading.Thread(target=work, name="rejilla", daemon=True)
        self._thread.start()
        return True

    def _on_progress(self, i: int, n: int, name: str) -> None:
        self.progress.setValue(i)
        self.status.setText(f"Procesando {i + 1} de {n}: {name}" if name else "Construyendo la rejilla…")

    def _on_failed(self, msg: str) -> None:
        self.btn_build.setEnabled(True)
        self.progress.setVisible(False)
        self.status.setText(f"<span style='color:#b00'>{msg}</span>")

    def _on_built(self, payload) -> None:
        kind, obj = payload
        self.btn_build.setEnabled(True)
        self.progress.setVisible(False)
        if kind == "local":
            self.volume, self.gps_rgs = obj, []
            axis = obj.v_axis
            self.status.setText(f"Volumen de {obj.data.shape[2]} × {obj.data.shape[1]} × {obj.data.shape[0]} "
                                f"(x × y × vertical) con {len(obj.names)} perfiles.")
        else:
            self.volume, self.gps_rgs = None, obj
            axis = obj[0].y_axis
            self.status.setText(f"{len(obj)} perfiles con GPS listos para cortes en CTM12.")
        self.v_axis = axis
        self.sl.blockSignals(True)
        self.sl.setRange(0, axis.size - 1)
        self.sl.setValue(min(axis.size - 1, axis.size // 4))
        self.sl.blockSignals(False)
        self.btn_kmz.setEnabled(kind == "gps" or (self.volume is not None and self.volume.georeferenced))
        for b in (self.btn_png, self.btn_all):
            b.setEnabled(True)
        self.update_slice()
        if self._gl is not None:
            self._update_3d()
        self.built.emit()

    # ------------------------------------------------------------------- panel derecho
    def _build_right(self) -> QWidget:
        self.tabs = QTabWidget()
        w = QWidget()
        lay = QVBoxLayout(w)
        ctl = QHBoxLayout()
        self.sl = QSlider(Qt.Orientation.Horizontal)
        self.sl.valueChanged.connect(lambda _v: self.update_slice())
        self.lbl_pos = QLabel("")
        self.lbl_pos.setMinimumWidth(220)
        self.sp_thick = LocaleDoubleSpinBox()
        self.sp_thick.setRange(0.01, 1000)
        self.sp_thick.setDecimals(2)
        self.sp_thick.setValue(2.0)
        self.sp_thick.setToolTip("Espesor de la ventana que se resume en el corte (en la unidad del eje vertical).")
        self.sp_thick.valueChanged.connect(lambda _v: self.update_slice())
        self.cb_attr = QComboBox()
        for k, v in ATTRIBUTES.items():
            self.cb_attr.addItem(v, k)
        self.cb_attr.currentIndexChanged.connect(lambda _i: self.update_slice())
        self.cb_cmap = QComboBox()
        self.cb_cmap.addItems(list(SLICE_CMAPS))
        self.cb_cmap.currentIndexChanged.connect(lambda _i: self.update_slice())
        ctl.addWidget(QLabel("Corte:"))
        ctl.addWidget(self.sl, 1)
        ctl.addWidget(self.lbl_pos)
        ctl.addWidget(QLabel("Espesor:"))
        ctl.addWidget(self.sp_thick)
        ctl.addWidget(self.cb_attr)
        ctl.addWidget(self.cb_cmap)
        lay.addLayout(ctl)
        self.plot = pg.PlotWidget(axisItems={"left": CommaAxis("left"), "bottom": CommaAxis("bottom")})
        self.plot.setAspectLocked(True)
        self.img = pg.ImageItem()
        self.plot.addItem(self.img)
        self.lines_item = pg.PlotCurveItem(pen=pg.mkPen((255, 255, 255, 120), width=1), connect="finite")
        self.lines_item.setZValue(5)
        self.plot.addItem(self.lines_item)
        self.cbar = pg.ColorBarItem(values=(0, 1), interactive=False, width=12)
        self.cbar.setImageItem(self.img, insert_in=self.plot.getPlotItem())
        lay.addWidget(self.plot, 1)
        row = QHBoxLayout()
        self.btn_png = QPushButton("Exportar corte (PNG)…")
        self.btn_all = QPushButton("Exportar todos los cortes…")
        self.btn_kmz = QPushButton("Exportar a Google Earth (KMZ)…")
        # «clicked» envía un booleano: se conecta con lambda para no pasarlo como ruta
        self.btn_png.clicked.connect(lambda: self.export_png())
        self.btn_all.clicked.connect(lambda: self.export_all())
        self.btn_kmz.clicked.connect(lambda: self.export_kmz())
        for b in (self.btn_png, self.btn_all, self.btn_kmz):
            b.setEnabled(False)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.tabs.addTab(w, "Cortes")
        self.tab3d = QWidget()
        QVBoxLayout(self.tab3d)
        self.tabs.addTab(self.tab3d, "Vista 3D")
        self.tabs.currentChanged.connect(self._on_tab)
        self.v_axis = np.zeros(1)
        return self.tabs

    def current_center(self) -> float:
        return float(self.v_axis[self.sl.value()]) if self.v_axis.size else 0.0

    def current_slice(self):
        """(z, x_axis, y_axis, etiqueta, georef) del corte actual."""
        c, th, attr = self.current_center(), self.sp_thick.value(), self.cb_attr.currentData()
        if self.volume is not None:
            z = volume_slice(self.volume, c, th, attr)
            return z, self.volume.x_m, self.volume.y_m, self._label(c), None
        if self.gps_rgs:
            z, grid = gps_slice(self.gps_rgs, c, th, attr, self.sp_cell.value(), self.sp_maxd.value())
            ee, nn = grid.axes()
            return z, ee - grid.e0, nn - grid.n0, self._label(c), grid
        return None

    def _label(self, c: float) -> str:
        unit = self.volume.v_unit if self.volume is not None else (self.gps_rgs[0].y_unit if self.gps_rgs else "ns")
        txt = f"{fmt_num(c, 2)} {unit}"
        if unit == "ns":
            rg_v = self.gps_rgs[0].v_m_ns if self.gps_rgs else 0.1
            txt += f" (≈ {fmt_num(rg_v * c / 2, 2)} m)"
        return txt

    def update_slice(self) -> None:
        cur = self.current_slice()
        if cur is None:
            return
        z, xa, ya, label, grid = cur
        self.lbl_pos.setText(label)
        finite = z[np.isfinite(z)]
        lo, hi = (np.percentile(finite, 1), np.percentile(finite, 99)) if finite.size else (0, 1)
        cmap = pg.colormap.get(SLICE_CMAPS[self.cb_cmap.currentText()], source="matplotlib")
        self.img.setImage(z, autoLevels=False, levels=(lo, hi))  # pyqtgraph en «row-major»: filas = y
        self.img.setLookupTable(cmap.getLookupTable(nPts=256))
        dx = xa[1] - xa[0] if xa.size > 1 else 1.0
        dy = ya[1] - ya[0] if ya.size > 1 else 1.0
        from PySide6.QtCore import QRectF

        self.img.setRect(QRectF(xa[0] - dx / 2, ya[0] - dy / 2, xa.size * dx, ya.size * dy))
        self.cbar.setColorMap(cmap)
        self.cbar.setLevels((lo, hi))
        if self.volume is not None:
            self.plot.setLabel("bottom", "Distancia a lo largo de las líneas (m)")
            self.plot.setLabel("left", "Distancia entre líneas (m)")
            ys = self.volume.line_y_m
            xs = [self.volume.x_m[0], self.volume.x_m[-1], np.nan]
            self.lines_item.setData(np.tile(xs, ys.size), np.repeat(ys, 3) + np.tile([0, 0, np.nan], ys.size))
        else:
            self.plot.setLabel("bottom", f"Este − {fmt_num(grid.e0, 1)} (m, CTM12)")
            self.plot.setLabel("left", f"Norte − {fmt_num(grid.n0, 1)} (m, CTM12)")
            from softradar.export.crs import to_crs

            px, py = [], []
            for rg in self.gps_rgs:
                e, n, _, _ = to_crs(rg.gps.lon, rg.gps.lat, "ctm12")
                px += [*(e - grid.e0), np.nan]
                py += [*(n - grid.n0), np.nan]
            self.lines_item.setData(np.array(px), np.array(py))

    # ------------------------------------------------------------------------ exportar
    def _slice_georef(self, z, grid):
        """(Z en E/N, rejilla) para exportar con coordenadas, o (None, None)."""
        if grid is not None:
            return z, grid
        if self.volume is not None and self.volume.georeferenced:
            return local_slice_to_en(self.volume, z)
        return None, None

    def export_png(self, path: str | None = None) -> str | None:
        cur = self.current_slice()
        if cur is None:
            return None
        z, xa, ya, label, grid = cur
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "Exportar corte", os.path.join(self.start_dir, "corte.png"),
                                                  "PNG (*.png)")
            if not path:
                return None
        cmap = SLICE_CMAPS[self.cb_cmap.currentText()]
        Zg, g = self._slice_georef(z, grid)
        if Zg is not None:
            ee, nn = g.axes()
            export_slice_png(path, Zg, ee, nn, cmap, georef=(g.e0, g.n0, g.cell_m))
        else:
            export_slice_png(path, z, xa, ya, cmap)
        return path

    def export_all(self, folder: str | None = None, step: int | None = None) -> list[str]:
        if folder is None:
            folder = QFileDialog.getExistingDirectory(self, "Carpeta para los cortes", self.start_dir)
            if not folder:
                return []
        os.makedirs(folder, exist_ok=True)
        th = self.sp_thick.value()
        dv = float(self.v_axis[1] - self.v_axis[0]) if self.v_axis.size > 1 else 1.0
        step = step or max(1, int(round(th / dv)))
        keep = self.sl.value()
        out = []
        for i in range(0, self.v_axis.size, step):
            self.sl.setValue(i)
            name = f"corte_{self.v_axis[i]:08.2f}".replace(".", "_") + ".png"
            out.append(self.export_png(os.path.join(folder, name)))
        self.sl.setValue(keep)
        return out

    def export_kmz(self, path: str | None = None, n_slices: int = 10) -> str | None:
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "Exportar cortes a Google Earth",
                                                  os.path.join(self.start_dir, "cortes.kmz"), "KMZ (*.kmz)")
            if not path:
                return None
        keep = self.sl.value()
        idx = np.linspace(0, self.v_axis.size - 1, n_slices).round().astype(int)
        slices, grid0 = [], None
        for i in idx:
            self.sl.setValue(int(i))
            z, _xa, _ya, label, grid = self.current_slice()
            Zg, g = self._slice_georef(z, grid)
            if Zg is None:
                QMessageBox.information(self, "KMZ", "Ubique la rejilla local (esquina y rumbo) o use GPS.")
                return None
            if grid0 is None:
                grid0 = g
            slices.append((label, Zg))
        self.sl.setValue(keep)
        export_slices_kmz(path, slices, grid0, SLICE_CMAPS[self.cb_cmap.currentText()])
        return path

    # ------------------------------------------------------------------------- vista 3D
    def _on_tab(self, i: int) -> None:
        if self.tabs.widget(i) is self.tab3d and self._gl is None:
            try:
                import pyqtgraph.opengl as gl

                self._gl = gl.GLViewWidget()
                self._gl.setBackgroundColor("w")
                self.tab3d.layout().addWidget(self._gl)
                self._gl_items = []
            except Exception as exc:  # noqa: BLE001 — sin OpenGL (p. ej. escritorio remoto)
                self._gl = False
                self.tab3d.layout().addWidget(QLabel(f"La vista 3D requiere OpenGL: {exc}"))
                return
            self._update_3d()

    def _update_3d(self) -> None:
        if not self._gl or self.volume is None:
            return
        import pyqtgraph.opengl as gl
        from matplotlib import colormaps

        for it in self._gl_items:
            self._gl.removeItem(it)
        self._gl_items = []
        vol = self.volume
        a = np.abs(np.nan_to_num(vol.data))
        step = max(1, int(np.ceil(max(a.shape) / 160)))  # limita el tamaño de la textura 3D
        a = a[::step, ::step, ::step]
        lim = np.percentile(a, 99.5) or 1.0
        norm = np.clip(a / lim, 0, 1)
        rgba = (colormaps["magma"](norm) * 255).astype(np.ubyte)
        rgba[..., 3] = (np.clip((norm - 0.35) / 0.65, 0, 1) ** 1.5 * 200).astype(np.ubyte)  # transparente lo débil
        # GLVolumeItem espera (x, y, z): x a lo largo, y entre líneas, z hacia arriba
        data = np.ascontiguousarray(np.transpose(rgba[::-1], (2, 1, 0, 3)))
        item = gl.GLVolumeItem(data, smooth=True)
        dx = (vol.x_m[1] - vol.x_m[0]) * step if vol.x_m.size > 1 else 1
        dy = (vol.y_m[1] - vol.y_m[0]) * step if vol.y_m.size > 1 else 1
        dz = dx  # exageración vertical: una muestra se dibuja como un paso horizontal
        item.scale(dx, dy, dz)
        self._gl.addItem(item)
        self._gl_items.append(item)
        g = gl.GLGridItem()
        g.setColor((150, 150, 150, 120))
        self._gl.addItem(g)
        self._gl_items.append(g)
        self._gl.setCameraPosition(distance=max(data.shape[:3]) * max(dx, dy) * 2.2, elevation=25, azimuth=-60)
