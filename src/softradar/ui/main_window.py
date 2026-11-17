"""Ventana principal de SoftRadar."""

from __future__ import annotations

import os

import numpy as np
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDockWidget,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSlider,
    QSplitter,
    QStackedWidget,
    QToolBar,
)

from softradar import APP_NAME, __version__
from softradar.core.display import COLORMAPS, DisplaySettings
from softradar.core.fmt import fmt_num
from softradar.core.model import Radargram
from softradar.export.figure import FigureOptions, export_figure
from softradar.io.registry import file_filter, read_any
from softradar.processing.bandpass import amplitude_spectrum
from softradar.processing.base import get_step
from softradar.ui.dialogs import ExportDialog, HeaderDialog
from softradar.ui.flow_panel import FlowPanel, build_add_menu
from softradar.ui.param_panel import ParamPanel
from softradar.ui.radargram_view import RadargramView
from softradar.ui.spectrum_view import SpectrumView
from softradar.ui.widgets import EmptyState, LocaleDoubleSpinBox
from softradar.ui.worker import ProcessingController


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1400, 900)
        self.settings = QSettings("SoftRadar", "SoftRadar")
        self.channels: list[Radargram] = []
        self.source: Radargram | None = None      # datos crudos (con correcciones de encabezado)
        self.result: Radargram | None = None      # resultado del flujo
        self.display = DisplaySettings(colormap=self.settings.value("colormap", "Gris"))

        # --- centro: radargrama + espectro ---
        self.view = RadargramView()
        self.spectrum = SpectrumView()
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.view)
        split.addWidget(self.spectrum)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        split.setSizes([700, 200])
        # Sin archivo abierto se muestra una página vacía en lugar de ejes sin datos.
        self.empty = EmptyState()
        self.central = QStackedWidget()
        self.central.addWidget(self.empty)
        self.central.addWidget(split)
        self.central.setCurrentWidget(self.empty)
        self.setCentralWidget(self.central)

        # --- panel izquierdo: flujo + parámetros ---
        self.flow_panel = FlowPanel()
        self.param_panel = ParamPanel()
        left = QSplitter(Qt.Orientation.Vertical)
        left.addWidget(self.flow_panel)
        left.addWidget(self.param_panel)
        left.setSizes([250, 600])
        dock = QDockWidget("Flujo de procesamiento", self)
        dock.setObjectName("dock_flujo")
        dock.setWidget(left)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable)
        dock.setMinimumWidth(380)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)

        # --- procesamiento en segundo plano ---
        self.ctrl = ProcessingController(self)
        self.ctrl.resultReady.connect(self._on_result)
        self.ctrl.failed.connect(self._on_failed)
        self.ctrl.busy.connect(lambda b: self.busy_label.setText("Procesando…" if b else ""))

        self.flow_panel.flowChanged.connect(self._reprocess)
        self.flow_panel.stepSelected.connect(self._on_step_selected)
        self.param_panel.paramsChanged.connect(self._on_params_changed)
        self.view.sigCursor.connect(self._on_cursor)

        self._build_actions()
        self._build_toolbar()
        self._build_statusbar()
        self._update_enabled()

    # ------------------------------------------------------------------ UI
    def _build_actions(self) -> None:
        mb = self.menuBar()
        m_file = mb.addMenu("&Archivo")
        self.act_open = QAction("Abrir radargrama…", self, shortcut=QKeySequence.StandardKey.Open)
        self.act_open.triggered.connect(self.open_dialog)
        self.act_demo = QAction("Crear y abrir archivo de demostración…", self)
        self.act_demo.triggered.connect(self.create_demo)
        self.empty.btn_open.clicked.connect(self.open_dialog)
        self.empty.btn_demo.clicked.connect(self.create_demo)
        self.act_header = QAction("Encabezado y parámetros de adquisición…", self, shortcut="Ctrl+I")
        self.act_header.triggered.connect(self.show_header)
        self.act_export = QAction("Exportar figura (PNG/TIFF/PDF)…", self, shortcut="Ctrl+E")
        self.act_export.triggered.connect(self.export_dialog)
        act_quit = QAction("Salir", self, shortcut=QKeySequence.StandardKey.Quit)
        act_quit.triggered.connect(self.close)
        for a in (self.act_open, self.act_demo, None, self.act_header, self.act_export, None, act_quit):
            m_file.addSeparator() if a is None else m_file.addAction(a)

        m_proc = mb.addMenu("&Procesamiento")
        m_proc.addMenu(build_add_menu(self, self.flow_panel.add_step))
        self.act_basic = QAction("Flujo básico recomendado", self)
        self.act_basic.setToolTip("Tiempo cero → dewow → remoción de fondo → pasabanda → ganancia SEC")
        self.act_basic.triggered.connect(self.load_basic_flow)
        m_proc.addAction(self.act_basic)

        m_view = mb.addMenu("&Ver")
        self.act_original = QAction("Ver datos originales", self, checkable=True, shortcut="Ctrl+0")
        self.act_original.toggled.connect(self._show_current)
        self.act_marks = QAction("Mostrar marcas de usuario", self, checkable=True, checked=True)
        self.act_marks.toggled.connect(self.view.set_show_marks)
        act_reset = QAction("Restablecer zoom", self, shortcut="Ctrl+R")
        act_reset.triggered.connect(self.view.reset_view)
        for a in (self.act_original, self.act_marks, act_reset):
            m_view.addAction(a)

        m_help = mb.addMenu("A&yuda")
        act_about = QAction(f"Acerca de {APP_NAME}", self)
        act_about.triggered.connect(self.about)
        m_help.addAction(act_about)

    def _build_toolbar(self) -> None:
        tb = QToolBar("Visualización")
        tb.setObjectName("tb_vis")
        tb.setMovable(False)
        self.addToolBar(tb)
        tb.addAction(self.act_open)
        tb.addAction(self.act_export)
        tb.addSeparator()
        tb.addWidget(QLabel(" Canal: "))
        self.cb_channel = QComboBox()
        self.cb_channel.setToolTip("Canal del archivo (antenas multicanal).")
        self.cb_channel.currentIndexChanged.connect(self._on_channel)
        tb.addWidget(self.cb_channel)
        tb.addSeparator()
        tb.addWidget(QLabel(" Escala de color: "))
        self.cb_cmap = QComboBox()
        self.cb_cmap.addItems(list(COLORMAPS))
        self.cb_cmap.setCurrentText(self.display.colormap)
        self.cb_cmap.setToolTip("Paleta de colores del radargrama.")
        self.cb_cmap.currentTextChanged.connect(self._on_display_changed)
        tb.addWidget(self.cb_cmap)
        tb.addWidget(QLabel("  Recorte (clip): "))
        self.sl_clip = QSlider(Qt.Orientation.Horizontal)
        self.sl_clip.setRange(900, 1000)
        self.sl_clip.setValue(int(self.display.clip_pct * 10))
        self.sl_clip.setFixedWidth(140)
        self.sl_clip.setToolTip("Percentil de amplitud que satura el color. Menor = más contraste. "
                                "Típico: 98 – 99,5 %.")
        self.sl_clip.valueChanged.connect(self._on_display_changed)
        tb.addWidget(self.sl_clip)
        self.lbl_clip = QLabel()
        tb.addWidget(self.lbl_clip)
        tb.addWidget(QLabel("  Contraste: "))
        self.sp_contrast = LocaleDoubleSpinBox()
        self.sp_contrast.setRange(0.1, 20)
        self.sp_contrast.setDecimals(1)
        self.sp_contrast.setSingleStep(0.5)
        self.sp_contrast.setValue(1.0)
        self.sp_contrast.setSuffix(" ×")
        self.sp_contrast.setToolTip("Multiplicador visual del contraste (no modifica los datos).")
        self.sp_contrast.valueChanged.connect(self._on_display_changed)
        tb.addWidget(self.sp_contrast)
        self.ck_depth = QCheckBox("Eje de profundidad")
        self.ck_depth.setChecked(True)
        self.ck_depth.setToolTip("Muestra el eje derecho en metros (z = v·t/2).")
        self.ck_depth.toggled.connect(self._on_display_changed)
        tb.addWidget(self.ck_depth)
        self.ck_original = QCheckBox("Original")
        self.ck_original.setToolTip("Alterna entre los datos originales y el resultado del flujo (Ctrl+0).")
        self.ck_original.toggled.connect(self.act_original.setChecked)
        self.act_original.toggled.connect(self.ck_original.setChecked)
        tb.addWidget(self.ck_original)
        self._on_display_changed()

    def _build_statusbar(self) -> None:
        sb = self.statusBar()
        self.cursor_label = QLabel("")
        self.busy_label = QLabel("")
        self.time_label = QLabel("")
        sb.addWidget(self.cursor_label, 1)
        sb.addPermanentWidget(self.busy_label)
        sb.addPermanentWidget(self.time_label)

    def _update_enabled(self) -> None:
        has = self.source is not None
        for a in (self.act_header, self.act_export, self.act_basic):
            a.setEnabled(has)
        self.flow_panel.setEnabled(has)

    # ------------------------------------------------------------- archivos
    def open_dialog(self) -> None:
        start = self.settings.value("last_dir", os.path.expanduser("~"))
        path, _ = QFileDialog.getOpenFileName(self, "Abrir radargrama", start, file_filter())
        if path:
            self.open_file(path)

    def open_file(self, path: str) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            chans = read_any(path)
        except Exception as exc:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "No se pudo abrir el archivo", f"{os.path.basename(path)}\n\n{exc}")
            return
        QApplication.restoreOverrideCursor()
        self.settings.setValue("last_dir", os.path.dirname(path))
        self.channels = chans
        self.cb_channel.blockSignals(True)
        self.cb_channel.clear()
        for i in range(len(chans)):
            self.cb_channel.addItem(f"{i + 1}")
        self.cb_channel.blockSignals(False)
        self._set_source(chans[0], reset_view=True)
        gps = " · con GPS" if chans[0].gps is not None else ""
        n_warn = len(chans[0].header.get("warnings", []))
        if n_warn:
            gps += f" · {n_warn} advertencia(s) de encabezado (ver Archivo → Encabezado)"
        self.setWindowTitle(f"{APP_NAME} — {os.path.basename(path)}")
        self.statusBar().showMessage(
            f"Abierto {os.path.basename(path)}: {chans[0].n_traces:,} trazas × {chans[0].n_samples} muestras"
            .replace(",", ".") + gps, 8000)

    def create_demo(self) -> None:
        from softradar.io.demo import write_demo_dzt

        start = os.path.join(self.settings.value("last_dir", os.path.expanduser("~")), "DEMO_SoftRadar.DZT")
        path, _ = QFileDialog.getSaveFileName(self, "Guardar archivo de demostración", start, "GSSI DZT (*.DZT)")
        if path:
            write_demo_dzt(path)
            self.open_file(path)

    def _on_channel(self, idx: int) -> None:
        if 0 <= idx < len(self.channels):
            self._set_source(self.channels[idx], reset_view=True)

    def _set_source(self, rg: Radargram, reset_view: bool = False) -> None:
        self.central.setCurrentIndex(1)
        self.source = rg
        self.result = None
        self.flow_panel.set_radargram(rg)
        self.param_panel.set_radargram(rg)
        self.view.set_radargram(rg, reset_view=reset_view)
        f, a = amplitude_spectrum(rg.data, rg.dt_ns)
        self.spectrum.set_raw(f, a)
        self.spectrum.set_processed(f, a)
        self.spectrum.set_antenna(rg.antenna_mhz)
        self._update_enabled()
        self._reprocess(immediate=True)

    def show_header(self) -> None:
        if self.source is None:
            return
        dlg = HeaderDialog(self.source, self)
        if dlg.exec():
            v = dlg.values()
            rg = self.source
            changes = {"v_m_ns": v["v_m_ns"], "antenna_mhz": v["antenna_mhz"]}
            if v["spm"] > 0:
                changes["x_m"] = np.arange(rg.n_traces) / v["spm"]
                changes["distance_calibrated"] = True
            else:
                changes["x_m"] = np.arange(rg.n_traces, dtype=float)
                changes["distance_calibrated"] = False
            new = rg.replace(**changes)
            self.channels[self.channels.index(rg)] = new
            self._set_source(new, reset_view=True)

    # ---------------------------------------------------------- procesamiento
    def load_basic_flow(self) -> None:
        from softradar.processing.flow import Flow, StepConfig

        ids = ["time_zero", "dewow", "background", "bandpass", "gain_sec"]
        self.flow_panel.set_flow(Flow([StepConfig(i, get_step(i).defaults(self.source)) for i in ids]))

    def _reprocess(self, immediate: bool = False) -> None:
        if self.source is not None:
            self.ctrl.request(self.source, self.flow_panel.flow, immediate=bool(immediate))

    def _on_step_selected(self, idx: int) -> None:
        flow = self.flow_panel.flow
        if 0 <= idx < len(flow.steps):
            s = flow.steps[idx]
            self.param_panel.set_step(get_step(s.step_id), s.params)
            self._update_band_lines(s)
        else:
            self.param_panel.clear()
            self.spectrum.set_band(None, None)

    def _update_band_lines(self, s) -> None:
        if s.step_id == "bandpass":
            self.spectrum.set_band(s.params["low_mhz"], s.params["high_mhz"])
        else:
            self.spectrum.set_band(None, None)

    def _on_params_changed(self, params: dict) -> None:
        idx = self.flow_panel.current_index()
        if idx < 0:
            return
        s = self.flow_panel.flow.steps[idx]
        s.params = get_step(s.step_id).validate(params)
        self.flow_panel.update_tooltip(idx)
        self._update_band_lines(s)
        self._reprocess()

    def _on_result(self, rg: Radargram, spec, secs: float) -> None:
        self.result = rg
        self.spectrum.set_processed(*spec)
        n = sum(1 for s in self.flow_panel.flow.steps if s.enabled)
        self.time_label.setText(f"{n} pasos · {fmt_num(secs * 1000, 0)} ms")
        self._show_current()

    def _on_failed(self, msg: str) -> None:
        self.statusBar().showMessage(f"Error en el procesamiento: {msg}", 10000)
        QMessageBox.warning(self, "Error en el procesamiento", msg)

    def _show_current(self, *_args) -> None:
        rg = self.source if (self.act_original.isChecked() or self.result is None) else self.result
        if rg is not None:
            self.view.set_radargram(rg)

    # ---------------------------------------------------------- visualización
    def _on_display_changed(self, *_args) -> None:
        self.display = DisplaySettings(
            colormap=self.cb_cmap.currentText(),
            clip_pct=self.sl_clip.value() / 10.0,
            gain_display=self.sp_contrast.value(),
            show_depth=self.ck_depth.isChecked(),
        )
        self.lbl_clip.setText(f" {fmt_num(self.display.clip_pct, 1)} %")
        self.settings.setValue("colormap", self.display.colormap)
        self.view.apply_display(self.display)

    def _on_cursor(self, x: float, t: float, z: float, tr: int, amp: float) -> None:
        rg = self.view.rg
        xu = "m" if rg is not None and rg.distance_calibrated else ""
        self.cursor_label.setText(
            f"x = {fmt_num(x, 2)} {xu}   ·   t = {fmt_num(t, 2)} ns   ·   z = {fmt_num(z, 3)} m"
            f"   ·   traza {tr + 1}   ·   amplitud {fmt_num(amp, 1)}"
        )

    # --------------------------------------------------------------- exportar
    def export_dialog(self) -> None:
        if self.source is None:
            return
        self.ctrl.wait()
        rg = self.source if (self.act_original.isChecked() or self.result is None) else self.result
        base = os.path.splitext(os.path.basename(self.source.source_path))[0]
        dlg = ExportDialog(base, self)
        if not dlg.exec():
            return
        start = os.path.join(self.settings.value("last_export_dir", self.settings.value("last_dir", "")),
                             base + ".png")
        path, _ = QFileDialog.getSaveFileName(
            self, "Exportar figura", start,
            "PNG (*.png);;TIFF (*.tif *.tiff);;PDF (*.pdf)",
        )
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ".png"
        flow_lines = [] if rg is self.source else self.flow_panel.flow.describe()
        opts = FigureOptions(
            title=dlg.title.text(), width_cm=dlg.width.value(), height_cm=dlg.height.value(),
            dpi=int(dlg.dpi.currentData()), flow_lines=flow_lines, display=self.display,
        )
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            export_figure(rg, path, opts)
        except Exception as exc:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Error al exportar", str(exc))
            return
        QApplication.restoreOverrideCursor()
        self.settings.setValue("last_export_dir", os.path.dirname(path))
        self.statusBar().showMessage(f"Figura guardada: {path}", 8000)

    def about(self) -> None:
        QMessageBox.about(
            self, f"Acerca de {APP_NAME}",
            f"<h3>{APP_NAME} {__version__}</h3><p>Procesamiento e interpretación de radargramas GPR.</p>"
            "<p>Construido con PySide6 (Qt, LGPLv3), pyqtgraph, NumPy, SciPy y Matplotlib. "
            "Ver LICENSES/THIRD_PARTY.md.</p>",
        )

    def closeEvent(self, ev) -> None:  # noqa: N802
        self.ctrl.wait()
        super().closeEvent(ev)

