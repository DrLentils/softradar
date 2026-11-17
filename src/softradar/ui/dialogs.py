"""Diálogos: encabezado del archivo y exportación de figura."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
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
        if rg.header.get("summary"):
            rows = list(rg.header["summary"])
        elif rg.header.get("rh_tag") is not None:
            rows = header_summary(rg)
        else:
            rows = [("Archivo", rg.source_path)]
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
        self.dt = LocaleDoubleSpinBox()
        self.dt.setRange(0.0001, 1000)
        self.dt.setDecimals(4)
        self.dt.setSuffix(" ns")
        self.dt.setValue(rg.dt_ns)
        self.dt.setToolTip("Intervalo de muestreo. Corríjalo si el archivo lo indica en otra unidad (p. ej. SEG-Y "
                           "con Δt en µs o ns en lugar de picosegundos) o si un ASCII no lo trae.")
        form.addRow("Intervalo de muestreo:", self.dt)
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
            "dt_ns": self.dt.value(),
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
        self.ck_overlays = QCheckBox("Incluir interpretación (picks, horizontes e hipérbolas)")
        self.ck_overlays.setChecked(True)
        form.addRow("", self.ck_overlays)
        form.addRow(QLabel("La figura incluye ejes de distancia, tiempo y profundidad, barra de "
                           "color, barra de escala, nombre del archivo y el flujo aplicado."))
        form.addRow(_buttons(self, "Exportar…"))


# ------------------------------------------------------------------------- georreferenciación

class GeorefDialog(QDialog):
    """Georreferenciación manual de un perfil recto: coordenadas de inicio y fin."""

    def __init__(self, rg: Radargram, current=None, parent=None) -> None:
        from softradar.export.crs import CRS_CHOICES

        super().__init__(parent)
        self.rg = rg
        self.setWindowTitle("Georreferenciar perfil")
        self.resize(520, 420)
        lay = QVBoxLayout(self)
        intro = QLabel(
            "Para perfiles sin GPS: indique dónde empieza y termina el perfil (levantado en línea recta). "
            "Cada traza se ubica sobre esa recta según su distancia. Si el archivo tenía GPS, se reemplaza.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        self.cb_crs = QComboBox()
        for k, v in CRS_CHOICES.items():
            self.cb_crs.addItem(v, k)
        self.zone = QComboBox()
        for z in (17, 18, 19):
            self.zone.addItem(f"Zona {z} Norte (EPSG:326{z})", 32600 + z)
            self.zone.addItem(f"Zona {z} Sur (EPSG:327{z})", 32700 + z)
        self.zone.setCurrentIndex(2)
        self.zone.setToolTip("Colombia continental: zonas 17 a 19 Norte.")
        form.addRow("Sistema de las coordenadas:", self.cb_crs)
        form.addRow("Zona UTM:", self.zone)
        self.sp = []
        for label in ("Inicio – Este / Longitud:", "Inicio – Norte / Latitud:", "Fin – Este / Longitud:",
                      "Fin – Norte / Latitud:"):
            s = LocaleDoubleSpinBox()
            s.setRange(-1e8, 1e8)
            s.setDecimals(3)
            form.addRow(label, s)
            self.sp.append(s)
        self.ck_elev = QGroupBox("Elevación del terreno (opcional)")
        self.ck_elev.setCheckable(True)
        self.ck_elev.setChecked(False)
        ef = QFormLayout(self.ck_elev)
        self.el1, self.el2 = LocaleDoubleSpinBox(), LocaleDoubleSpinBox()
        for s in (self.el1, self.el2):
            s.setRange(-500, 9000)
            s.setDecimals(2)
            s.setSuffix(" m")
        ef.addRow("Inicio:", self.el1)
        ef.addRow("Fin:", self.el2)
        lay.addLayout(form)
        lay.addWidget(self.ck_elev)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        lay.addWidget(_buttons(self, "Georreferenciar"))
        self.cb_crs.currentIndexChanged.connect(self._on_crs)
        for s in self.sp:
            s.valueChanged.connect(self._update_info)
        if current is not None:
            self.cb_crs.setCurrentIndex(self.cb_crs.findData(current.crs))
            if current.epsg:
                self.zone.setCurrentIndex(max(0, self.zone.findData(current.epsg)))
            for s, v in zip(self.sp, (current.x1, current.y1, current.x2, current.y2), strict=True):
                s.setValue(v)
            import math
            if not math.isnan(current.elev1_m):
                self.ck_elev.setChecked(True)
                self.el1.setValue(current.elev1_m)
                self.el2.setValue(current.elev2_m if not math.isnan(current.elev2_m) else current.elev1_m)
        self._on_crs()

    def _on_crs(self, *_a) -> None:
        geo = self.cb_crs.currentData() == "wgs84"
        self.zone.setEnabled(self.cb_crs.currentData() == "utm")
        for s in self.sp:
            s.setDecimals(8 if geo else 3)
            s.setSuffix(" °" if geo else " m")
        self._update_info()

    def georef(self):
        from softradar.analysis.georef import LineGeoref

        crs = self.cb_crs.currentData()
        el = (self.el1.value(), self.el2.value()) if self.ck_elev.isChecked() else (float("nan"), float("nan"))
        return LineGeoref(crs, *(s.value() for s in self.sp), elev1_m=el[0], elev2_m=el[1],
                          epsg=int(self.zone.currentData()) if crs == "utm" else 0)

    def _update_info(self, *_a) -> None:
        from softradar.analysis.georef import length_mismatch, line_length_m
        from softradar.core.fmt import fmt_num

        try:
            g = self.georef()
            L = line_length_m(g)
            prof = float(self.rg.x_m[-1] - self.rg.x_m[0])
            mm = length_mismatch(self.rg, g) * 100
            txt = (f"Longitud de la recta: {fmt_num(L, 2)} m · longitud del perfil: {fmt_num(prof, 2)} m "
                   f"(diferencia {fmt_num(mm, 1)} %).")
            if abs(mm) > 5:
                txt += " <span style='color:#b00'>Diferencia mayor al 5 %: revise las coordenadas o la "
                txt += "calibración de distancia.</span>"
            self.info.setText(txt)
        except Exception as exc:  # noqa: BLE001
            self.info.setText(str(exc))


# ------------------------------------------------------------------------ exportación de puntos

class ExportPointsDialog(QDialog):
    """Opciones para exportar picks e hipérbolas (CSV, KMZ, DXF) con su sistema de coordenadas."""

    FORMATS = {"csv": "CSV (Excel, SIG)", "kmz": "KMZ (Google Earth)", "dxf": "DXF (AutoCAD)"}

    def __init__(self, fmt: str, has_coords: bool, n_points: int, parent=None) -> None:
        from softradar.export.crs import CRS_CHOICES

        super().__init__(parent)
        self.setWindowTitle(f"Exportar interpretación — {self.FORMATS[fmt]}")
        self.fmt = fmt
        form = QFormLayout(self)
        form.addRow(QLabel(f"{n_points} punto(s) en las capas visibles e hipérbolas guardadas."))
        self.cb_crs = QComboBox()
        choices = CRS_CHOICES if fmt != "kmz" else {k: v for k, v in CRS_CHOICES.items() if k != "wgs84"}
        for k, v in choices.items():
            self.cb_crs.addItem(v, k)
        self.cb_crs.setCurrentIndex(self.cb_crs.findData("ctm12"))
        label = {"csv": "Coordenadas:", "dxf": "Coordenadas (planta):",
                 "kmz": "Atributos de cada punto:"}[fmt]
        form.addRow(label, self.cb_crs)
        if fmt == "kmz":
            form.addRow(QLabel("La geometría del KMZ va siempre en WGS84 (lo exige KML)."))
        self.ck_wgs = QCheckBox("Agregar columnas de longitud y latitud WGS84")
        self.ck_excel = QCheckBox("Formato Excel Colombia («;» y coma decimal)")
        self.ck_excel.setChecked(True)
        self.ck_excel.setToolTip("Desmarque para SIG o software que espera «,» y punto decimal.")
        self.cb_mode = QComboBox()
        self.cb_mode.addItem("Planta (coordenadas)", "plan")
        self.cb_mode.addItem("Sección (distancia vs. −profundidad)", "section")
        self.text_h = LocaleDoubleSpinBox()
        self.text_h.setRange(0, 100)
        self.text_h.setDecimals(2)
        self.text_h.setSuffix(" m")
        self.text_h.setSpecialValueText("Automática")
        self.track = QCheckBox("Exportar además el recorrido del perfil (una fila por traza)")
        if fmt == "csv":
            form.addRow("", self.ck_wgs)
            form.addRow("", self.ck_excel)
            form.addRow("", self.track)
            self.track.setEnabled(has_coords)
        if fmt == "dxf":
            form.addRow("Vista:", self.cb_mode)
            form.addRow("Altura de texto:", self.text_h)
            if not has_coords:
                self.cb_mode.setCurrentIndex(1)
                self.cb_mode.model().item(0).setEnabled(False)
            self.cb_mode.currentIndexChanged.connect(
                lambda _i: self.cb_crs.setEnabled(self.cb_mode.currentData() == "plan"))
            self.cb_crs.setEnabled(self.cb_mode.currentData() == "plan")
        if not has_coords and fmt != "dxf":
            warn = QLabel("<span style='color:#b00'>El perfil no tiene coordenadas (GPS o georreferenciación"
                          "manual): " + ("se exportan solo distancia y profundidad." if fmt == "csv" else
                                         "el KMZ no es posible.") + "</span>")
            warn.setWordWrap(True)
            form.addRow(warn)
            self.cb_crs.setEnabled(False)
        form.addRow(_buttons(self, "Exportar…"))
        if fmt == "kmz" and not has_coords:
            self.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)

    def options(self) -> dict:
        return {"crs": self.cb_crs.currentData(), "add_wgs84": self.ck_wgs.isChecked(),
                "excel_es": self.ck_excel.isChecked(), "mode": self.cb_mode.currentData(),
                "text_height": self.text_h.value(), "track": self.track.isChecked() and self.track.isEnabled()}


# ---------------------------------------------------------------------------------- importar ASCII

class AsciiImportDialog(QDialog):
    """Opciones para leer un radargrama en texto, con vista previa de las primeras líneas."""

    def __init__(self, path: str, parent=None) -> None:
        import os

        from PySide6.QtGui import QFontDatabase
        from PySide6.QtWidgets import QPlainTextEdit

        from softradar.io.ascii import LAYOUTS, load_table

        super().__init__(parent)
        self.setWindowTitle(f"Importar texto — {os.path.basename(path)}")
        self.resize(640, 560)
        lay = QVBoxLayout(self)
        prev = QPlainTextEdit()
        prev.setReadOnly(True)
        prev.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            prev.setPlainText("".join(f.readline() for _ in range(15)))
        lay.addWidget(QLabel("Primeras líneas del archivo:"))
        lay.addWidget(prev, 1)
        try:
            arr, meta = load_table(path)
            info = f"Tabla de {arr.shape[0]} filas × {arr.shape[1]} columnas."
            if meta:
                info += " Metadatos: " + ", ".join(f"{k} = {v:g}" for k, v in meta.items())
        except Exception as exc:  # noqa: BLE001
            arr, meta, info = None, {}, f"No se pudo leer la tabla: {exc}"
        self.info = QLabel(info)
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        form = QFormLayout()
        self.layout_cb = QComboBox()
        for k, v in LAYOUTS.items():
            self.layout_cb.addItem(v, k)
        self.dt = LocaleDoubleSpinBox()
        self.dt.setRange(0.0001, 1000)
        self.dt.setDecimals(4)
        self.dt.setSuffix(" ns")
        self.dt.setValue(meta.get("dt_ns", meta.get("dt", 0.1)))
        self.dx = LocaleDoubleSpinBox()
        self.dx.setRange(0, 1000)
        self.dx.setDecimals(4)
        self.dx.setSuffix(" m")
        self.dx.setSpecialValueText("Sin calibrar (n.º de traza)")
        self.dx.setValue(meta.get("dx_m", meta.get("dx", 0.0)))
        self.t0 = LocaleDoubleSpinBox()
        self.t0.setRange(-10000, 10000)
        self.t0.setDecimals(3)
        self.t0.setSuffix(" ns")
        self.t0.setValue(meta.get("t0_ns", 0.0))
        self.freq = LocaleDoubleSpinBox()
        self.freq.setRange(0, 10000)
        self.freq.setDecimals(0)
        self.freq.setSuffix(" MHz")
        self.freq.setSpecialValueText("Desconocida")
        self.freq.setValue(meta.get("antenna_mhz", 0.0))
        form.addRow("Organización:", self.layout_cb)
        form.addRow("Intervalo de muestreo:", self.dt)
        form.addRow("Distancia entre trazas:", self.dx)
        form.addRow("Tiempo de la primera muestra:", self.t0)
        form.addRow("Frecuencia de antena:", self.freq)
        lay.addLayout(form)
        lay.addWidget(QLabel("Con «Tres columnas», distancia y tiempo salen del propio archivo."))
        lay.addWidget(_buttons(self, "Importar"))

    def options(self) -> dict:
        return {"layout": self.layout_cb.currentData(), "dt_ns": self.dt.value(), "dx_m": self.dx.value(),
                "t0_ns": self.t0.value(), "antenna_mhz": self.freq.value() or None}
