"""Ventana principal de SoftRadar."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDockWidget,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSlider,
    QSplitter,
    QStackedWidget,
    QToolBar,
    QUndoView,
)

from softradar import APP_NAME, __version__
from softradar.analysis.picks import PickSet
from softradar.core.display import COLORMAPS, VIEW_MODES, DisplaySettings
from softradar.core.fmt import fmt_num
from softradar.core.model import Radargram
from softradar.export.figure import FigureOptions, export_figure
from softradar.export.project import PROJECT_EXT
from softradar.io.registry import file_filter, is_ascii, read_any, resolve_data_path
from softradar.processing.bandpass import amplitude_spectrum
from softradar.processing.base import get_step
from softradar.processing.templates import (
    BUILTIN_TEMPLATES,
    FLOW_EXT,
    Template,
    TemplateError,
    builtin_template,
    list_user_templates,
    load_flow,
    safe_filename,
    save_flow,
    template_flow,
    user_templates_dir,
)
from softradar.ui.batch_dialog import BatchDialog
from softradar.ui.dialogs import AsciiImportDialog, ExportDialog, HeaderDialog
from softradar.ui.flow_panel import FlowPanel, build_add_menu
from softradar.ui.help_window import HelpWindow
from softradar.ui.interpretation import InterpretationMixin
from softradar.ui.param_panel import ParamPanel
from softradar.ui.radargram_view import RadargramView
from softradar.ui.spectrum_view import SpectrumView
from softradar.ui.widgets import EmptyState, LocaleDoubleSpinBox, app_settings
from softradar.ui.worker import ProcessingController


class MainWindow(InterpretationMixin, QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1400, 900)
        self.settings = app_settings()
        self.channels: list[Radargram] = []
        self.source: Radargram | None = None      # datos crudos (con correcciones de encabezado)
        self.result: Radargram | None = None      # resultado del flujo
        self.display = DisplaySettings(
            colormap=self.settings.value("colormap", "Gris"),
            view_mode=self.settings.value("view_mode", "image"),
        )
        if self.display.view_mode not in VIEW_MODES:
            self.display.view_mode = "image"
        self.help_window: HelpWindow | None = None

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

        # --- historial de deshacer (oculto por defecto) ---
        self.undo_view = QUndoView(self.flow_panel.undo_stack)
        self.undo_view.setEmptyLabel("Estado inicial")
        self.dock_history = QDockWidget("Historial del flujo", self)
        self.dock_history.setObjectName("dock_historial")
        self.dock_history.setWidget(self.undo_view)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock_history)
        self.dock_history.hide()

        # --- procesamiento en segundo plano ---
        self.ctrl = ProcessingController(self)
        self.ctrl.resultReady.connect(self._on_result)
        self.ctrl.failed.connect(self._on_failed)
        self.ctrl.busy.connect(lambda b: self.busy_label.setText("Procesando…" if b else ""))

        self.flow_panel.flowChanged.connect(self._reprocess)
        self.flow_panel.stepSelected.connect(self._on_step_selected)
        self.param_panel.paramsChanged.connect(self._on_params_changed)
        self.param_panel.helpRequested.connect(self.show_help)
        self.view.sigCursor.connect(self._on_cursor)
        self._init_interpretation()

        self._build_actions()
        self._build_toolbar()
        self._build_tools_toolbar()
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
        self.act_export = QAction("Exportar figura…", self, shortcut="Ctrl+E")
        self.act_export.setToolTip("Exportar la figura del radargrama (PNG, TIFF o PDF)")
        self.act_export.triggered.connect(self.export_dialog)
        act_quit = QAction("Salir", self, shortcut=QKeySequence.StandardKey.Quit)
        act_quit.triggered.connect(self.close)
        for a in (self.act_open, self.act_demo, None, self.act_header, self.act_export, None, act_quit):
            m_file.addSeparator() if a is None else m_file.addAction(a)
        self._build_interpretation_actions(m_file)

        m_edit = mb.addMenu("&Edición")
        stack = self.flow_panel.undo_stack
        self.act_undo = stack.createUndoAction(self, "Deshacer")
        self.act_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.act_redo = stack.createRedoAction(self, "Rehacer")
        self.act_redo.setShortcut(QKeySequence.StandardKey.Redo)
        self.act_history = self.dock_history.toggleViewAction()
        self.act_history.setText("Historial del flujo")
        for a in (self.act_undo, self.act_redo, None, self.act_history):
            m_edit.addSeparator() if a is None else m_edit.addAction(a)

        m_proc = mb.addMenu("&Procesamiento")
        self.menu_add = build_add_menu(self, self.flow_panel.add_step)
        m_proc.addMenu(self.menu_add)
        self.menu_templates = m_proc.addMenu("Plantillas")
        self.menu_templates.aboutToShow.connect(self._fill_templates_menu)
        self.act_basic = QAction("Flujo básico recomendado", self)
        self.act_basic.setToolTip("Tiempo cero → dewow → remoción de fondo → pasabanda → ganancia SEC")
        self.act_basic.triggered.connect(self.load_basic_flow)
        m_proc.addAction(self.act_basic)
        m_proc.addSeparator()
        self.act_batch = QAction("Procesamiento por lote…", self, shortcut="Ctrl+L")
        self.act_batch.triggered.connect(self.batch_dialog)
        m_proc.addAction(self.act_batch)
        self.act_grid = QAction("Rejilla 3D y cortes en tiempo…", self, shortcut="Ctrl+G")
        self.act_grid.triggered.connect(self.grid_window)
        m_proc.addAction(self.act_grid)

        m_view = mb.addMenu("&Ver")
        self.act_original = QAction("Ver datos originales", self, checkable=True, shortcut="Ctrl+0")
        self.act_original.toggled.connect(self._show_current)
        self.act_marks = QAction("Mostrar marcas de usuario", self, checkable=True, checked=True)
        self.act_marks.toggled.connect(self.view.set_show_marks)
        act_reset = QAction("Restablecer zoom", self, shortcut="Ctrl+R")
        act_reset.triggered.connect(self.view.reset_view)
        self.act_map = QAction("Mapa del recorrido (GPS)…", self)
        self.act_map.triggered.connect(self.show_track_map)
        for a in (self.act_original, self.act_marks, act_reset, self.act_map):
            m_view.addAction(a)
        m_view.addSeparator()
        self.view_mode_group = QActionGroup(self)
        self.view_mode_actions: dict[str, QAction] = {}
        for key, label in VIEW_MODES.items():
            a = QAction(label, self, checkable=True)
            a.setChecked(key == self.display.view_mode)
            a.triggered.connect(lambda _=False, k=key: self.set_view_mode(k))
            self.view_mode_group.addAction(a)
            m_view.addAction(a)
            self.view_mode_actions[key] = a

        m_help = mb.addMenu("A&yuda")
        self.act_manual = QAction(f"Manual de {APP_NAME}", self, shortcut=QKeySequence.StandardKey.HelpContents)
        self.act_manual.setShortcuts([QKeySequence.StandardKey.HelpContents, QKeySequence("F1")])
        self.act_manual.triggered.connect(lambda: self.show_help(self._selected_step_id()))
        act_about = QAction(f"Acerca de {APP_NAME}", self)
        act_about.triggered.connect(self.about)
        m_help.addAction(self.act_manual)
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
        tb.addWidget(QLabel(" Vista: "))
        self.cb_view = QComboBox()
        for key, label in VIEW_MODES.items():
            self.cb_view.addItem(label, key)
        self.cb_view.setCurrentIndex(max(0, self.cb_view.findData(self.display.view_mode)))
        self.cb_view.setToolTip("Imagen (densidad variable), trazas (wiggle) o ambas.")
        self.cb_view.currentIndexChanged.connect(lambda _i: self.set_view_mode(self.cb_view.currentData()))
        tb.addWidget(self.cb_view)
        tb.addWidget(QLabel(" Paleta: "))
        self.cb_cmap = QComboBox()
        self.cb_cmap.addItems(list(COLORMAPS))
        self.cb_cmap.setCurrentText(self.display.colormap)
        self.cb_cmap.setToolTip("Paleta de colores del radargrama.")
        self.cb_cmap.currentTextChanged.connect(self._on_display_changed)
        tb.addWidget(self.cb_cmap)
        tb.addWidget(QLabel("  Recorte: "))
        self.sl_clip = QSlider(Qt.Orientation.Horizontal)
        self.sl_clip.setRange(900, 1000)
        self.sl_clip.setValue(int(self.display.clip_pct * 10))
        self.sl_clip.setFixedWidth(100)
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
        self.ck_depth = QCheckBox("Profundidad")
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
        for a in (self.act_header, self.act_export, self.act_basic, self.act_save_project, self.act_save_as,
                  self.act_georef, *self.exp_actions.values(), *self.tool_actions.values()):
            a.setEnabled(has)
        self.act_ungeoref.setEnabled(has and self.georef is not None)
        self.act_map.setEnabled(has)
        self.analysis.setEnabled(has)
        self.menu_templates.setEnabled(has)
        self.menu_add.setEnabled(has)
        self.flow_panel.setEnabled(has)

    # ------------------------------------------------------------- archivos
    def open_dialog(self) -> None:
        start = self.settings.value("last_dir", os.path.expanduser("~"))
        filt = f"{file_filter()};;Proyecto SoftRadar (*{PROJECT_EXT})"
        filt = filt.replace("Radargramas soportados (", f"Radargramas y proyectos (*{PROJECT_EXT} ", 1)
        path, _ = QFileDialog.getOpenFileName(self, "Abrir radargrama o proyecto", start, filt)
        if not path:
            return
        if path.lower().endswith(PROJECT_EXT):
            if self.maybe_save():
                self.open_project(path)
        elif self.maybe_save():
            self.open_file(path)

    def open_file(self, path: str, keep_state: bool = False) -> bool:
        """Abre un radargrama. ``keep_state``: lo usa la apertura de proyectos (no reinicia nada)."""
        if path.lower().endswith(PROJECT_EXT):
            return self.open_project(path)
        path = resolve_data_path(path)
        ascii_opts = None
        if is_ascii(path):
            if keep_state and self.overrides.get("ascii"):
                ascii_opts = self.overrides["ascii"]
            else:
                dlg = AsciiImportDialog(path, self)
                if not dlg.exec():
                    return False
                ascii_opts = dlg.options()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if ascii_opts is not None:
                from softradar.io.ascii import AsciiOptions, read_ascii

                chans = read_ascii(path, AsciiOptions(**ascii_opts))
            else:
                chans = read_any(path)
        except Exception as exc:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "No se pudo abrir el archivo", f"{os.path.basename(path)}\n\n{exc}")
            return False
        QApplication.restoreOverrideCursor()
        self.settings.setValue("last_dir", os.path.dirname(path))
        self.raw_channels = list(chans)
        self.channels = list(chans)
        if not keep_state:
            # archivo nuevo: correcciones, georreferenciación e interpretación empiezan vacías
            self.overrides, self.georef, self.project_path = {}, None, None
            if ascii_opts is not None:
                self.overrides["ascii"] = ascii_opts
            self._extra_dirty = False
            self.analysis.set_state(PickSet(), [])
        self.cb_channel.blockSignals(True)
        self.cb_channel.clear()
        for i in range(len(chans)):
            self.cb_channel.addItem(f"{i + 1}")
        self.cb_channel.blockSignals(False)
        self._rebuild_source(reset_view=True)
        gps = " · con GPS" if chans[0].gps is not None else ""
        n_warn = len(chans[0].header.get("warnings", []))
        if n_warn:
            gps += f" · {n_warn} advertencia(s) de encabezado (ver Archivo → Encabezado)"
        self._update_title()
        self.statusBar().showMessage(
            f"Abierto {os.path.basename(path)}: {chans[0].n_traces:,} trazas × {chans[0].n_samples} muestras"
            .replace(",", ".") + gps, 8000)
        return True

    def create_demo(self) -> None:
        from softradar.io.demo import write_demo_dzt

        start = os.path.join(self.settings.value("last_dir", os.path.expanduser("~")), "DEMO_SoftRadar.DZT")
        path, _ = QFileDialog.getSaveFileName(self, "Guardar archivo de demostración", start, "GSSI DZT (*.DZT)")
        if path:
            write_demo_dzt(path)
            self.open_file(path)

    def _on_channel(self, idx: int) -> None:
        if 0 <= idx < len(self.raw_channels):
            self._mark_dirty()
            self._rebuild_source(reset_view=True)

    def _set_source(self, rg: Radargram, reset_view: bool = False) -> None:
        self.central.setCurrentIndex(1)
        self.source = rg
        self.result = None
        self.flow_panel.set_radargram(rg)
        self.param_panel.set_radargram(rg)
        self.analysis.set_radargram(rg)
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
            self.overrides.update({"v_m_ns": v["v_m_ns"], "antenna_mhz": v["antenna_mhz"], "spm": v["spm"],
                                   "dt_ns": v["dt_ns"]})
            self._mark_dirty()
            self._rebuild_source(reset_view=True)

    # ---------------------------------------------------------- procesamiento
    def load_basic_flow(self) -> None:
        self.apply_template(builtin_template("Básico recomendado"))

    def apply_template(self, tpl: Template) -> None:
        self.flow_panel.set_flow(template_flow(tpl, self.source), text=f"Cargar plantilla «{tpl.name}»")
        self.statusBar().showMessage(f"Plantilla cargada: {tpl.name}", 5000)

    def _fill_templates_menu(self) -> None:
        m = self.menu_templates
        m.clear()
        m.setToolTipsVisible(True)
        m.addSection("De fábrica")
        for t in BUILTIN_TEMPLATES:
            a = m.addAction(t.name)
            a.setToolTip(t.description)
            a.triggered.connect(lambda _=False, tt=t: self.apply_template(tt))
        user = list_user_templates()
        m.addSection("Mis plantillas")
        if not user:
            a = m.addAction("(ninguna guardada)")
            a.setEnabled(False)
        for t in user:
            a = m.addAction(t.name)
            a.setToolTip(t.description or t.path)
            a.triggered.connect(lambda _=False, tt=t: self.apply_template(tt))
        m.addSeparator()
        a = m.addAction("Guardar flujo como plantilla…")
        a.setEnabled(bool(self.flow_panel.flow.steps))
        a.triggered.connect(self.save_template_dialog)
        m.addAction("Importar plantilla desde archivo…").triggered.connect(self.import_template_dialog)
        a = m.addAction("Exportar flujo a archivo…")
        a.setEnabled(bool(self.flow_panel.flow.steps))
        a.triggered.connect(self.export_flow_dialog)
        m.addAction("Abrir carpeta de plantillas").triggered.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(user_templates_dir())))

    def save_template_dialog(self) -> None:
        name, ok = QInputDialog.getText(self, "Guardar plantilla", "Nombre de la plantilla:")
        name = name.strip()
        if not ok or not name:
            return
        desc, _ = QInputDialog.getText(self, "Guardar plantilla", "Descripción (opcional):")
        path = os.path.join(user_templates_dir(), safe_filename(name) + FLOW_EXT)
        if os.path.exists(path):
            ans = QMessageBox.question(self, "Plantilla existente", f"Ya existe «{name}». ¿Reemplazarla?")
            if ans != QMessageBox.StandardButton.Yes:
                return
        save_flow(path, self.flow_panel.flow, name=name, description=desc.strip())
        self.statusBar().showMessage(f"Plantilla guardada: {name}", 6000)

    def export_flow_dialog(self) -> None:
        start = os.path.join(self.settings.value("last_dir", os.path.expanduser("~")), "flujo" + FLOW_EXT)
        path, _ = QFileDialog.getSaveFileName(self, "Exportar flujo", start, f"Plantilla SoftRadar (*{FLOW_EXT})")
        if path:
            if not path.lower().endswith(FLOW_EXT):
                path += FLOW_EXT
            save_flow(path, self.flow_panel.flow, name=os.path.splitext(os.path.basename(path))[0])
            self.statusBar().showMessage(f"Flujo exportado: {path}", 6000)

    def import_template_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Importar plantilla", self.settings.value("last_dir", ""),
                                              f"Plantilla SoftRadar (*{FLOW_EXT})")
        if not path:
            return
        try:
            tpl = load_flow(path)
        except (OSError, TemplateError) as exc:
            QMessageBox.warning(self, "Plantilla no válida", f"{os.path.basename(path)}\n\n{exc}")
            return
        dest = os.path.join(user_templates_dir(), os.path.basename(path))
        if os.path.abspath(dest) != os.path.abspath(path):
            with open(path, encoding="utf-8") as fi, open(dest, "w", encoding="utf-8") as fo:
                fo.write(fi.read())
        if self.source is not None:
            self.apply_template(tpl)

    def batch_dialog(self) -> None:
        self.ctrl.wait()
        dlg = BatchDialog(self.flow_panel.flow, self.source, self.display,
                          start_dir=self.settings.value("last_dir", ""), parent=self)
        if self.source is not None and self.source.source_path:
            dlg.add_paths([self.source.source_path])
        dlg.exec()

    def grid_window(self) -> None:
        from softradar.ui.grid_window import GridWindow

        self.ctrl.wait()
        w = GridWindow(self.flow_panel.flow, self.display, self.settings.value("last_dir", ""), self)
        if self.source is not None and self.raw_channels:
            w.add_paths([self.raw_channels[0].source_path])
        w.show()
        self._grid_win = w

    def _selected_step_id(self) -> str | None:
        idx = self.flow_panel.current_index()
        steps = self.flow_panel.flow.steps
        return steps[idx].step_id if 0 <= idx < len(steps) else None

    def show_help(self, step_id: str | None = None) -> None:
        if self.help_window is None:
            self.help_window = HelpWindow(self)
        self.help_window.show()
        self.help_window.raise_()
        self.help_window.activateWindow()
        if step_id:
            self.help_window.show_step(step_id)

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
        self.flow_panel.set_params(idx, params)  # registra en deshacer y emite flowChanged
        self._update_band_lines(self.flow_panel.flow.steps[idx])

    def _on_result(self, rg: Radargram, spec, secs: float) -> None:
        self.result = rg
        if spec is not None:
            self.spectrum.set_processed(*spec)
        n = sum(1 for s in self.flow_panel.flow.steps if s.enabled)
        self.time_label.setText(f"{n} pasos · {fmt_num(secs * 1000, 0)} ms")
        self.analysis.set_radargram(rg)
        self._show_current()

    def _on_failed(self, msg: str) -> None:
        self.statusBar().showMessage(f"Error en el procesamiento: {msg}", 10000)
        QMessageBox.warning(self, "Error en el procesamiento", msg)

    def _show_current(self, *_args) -> None:
        rg = self.source if (self.act_original.isChecked() or self.result is None) else self.result
        if rg is not None:
            self.view.set_radargram(rg)
        self._redraw_overlays()

    # ---------------------------------------------------------- visualización
    def _on_display_changed(self, *_args) -> None:
        self.display = DisplaySettings(
            colormap=self.cb_cmap.currentText(),
            clip_pct=self.sl_clip.value() / 10.0,
            gain_display=self.sp_contrast.value(),
            show_depth=self.ck_depth.isChecked(),
            view_mode=self.cb_view.currentData() or "image",
        )
        self.lbl_clip.setText(f" {fmt_num(self.display.clip_pct, 1)} %")
        self.settings.setValue("colormap", self.display.colormap)
        self.view.apply_display(self.display)

    def set_view_mode(self, mode: str) -> None:
        if mode not in VIEW_MODES:
            return
        if self.cb_view.currentData() != mode:
            self.cb_view.blockSignals(True)
            self.cb_view.setCurrentIndex(self.cb_view.findData(mode))
            self.cb_view.blockSignals(False)
        self.view_mode_actions[mode].setChecked(True)
        self.settings.setValue("view_mode", mode)
        self._on_display_changed()

    def _on_cursor(self, x: float, t: float, z: float, tr: int, amp: float) -> None:
        rg = self.view.rg
        xu = "m" if rg is not None and rg.distance_calibrated else ""
        tpart = "" if rg is not None and rg.is_depth else f"t = {fmt_num(t, 2)} ns   ·   "
        self.cursor_label.setText(
            f"x = {fmt_num(x, 2)} {xu}   ·   {tpart}z = {fmt_num(z, 3)} m"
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
        layers, curves = self.figure_overlays() if (dlg.ck_overlays.isChecked() and rg is self.result) else ([], [])
        opts = FigureOptions(
            title=dlg.title.text(), width_cm=dlg.width.value(), height_cm=dlg.height.value(),
            dpi=int(dlg.dpi.currentData()), flow_lines=flow_lines, display=self.display,
            overlay_layers=layers, overlay_curves=curves,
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
        if not self.maybe_save():
            ev.ignore()
            return
        self.ctrl.wait()
        super().closeEvent(ev)

