"""Funciones de la ventana principal para la Fase 3: herramientas de interpretación,
georreferenciación, exportaciones con coordenadas y proyectos .srproj.

Se separa de main_window.py como clase mixta; usa los atributos que crea ``MainWindow``.
"""

from __future__ import annotations

import dataclasses
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import QDockWidget, QFileDialog, QLabel, QMessageBox, QToolBar

from softradar import APP_NAME
from softradar.analysis.georef import LineGeoref, track_from_line
from softradar.analysis.hyperbola import Hyperbola
from softradar.analysis.picks import PickSet, records
from softradar.core.display import VIEW_MODES, DisplaySettings
from softradar.core.fmt import fmt_num
from softradar.core.model import Radargram
from softradar.export.points import export_csv, export_dxf, export_kmz, export_track_csv
from softradar.export.project import (
    PROJECT_EXT,
    Project,
    ProjectError,
    apply_overrides,
    load_project,
    save_project,
)
from softradar.processing.flow import Flow
from softradar.ui.analysis_panel import AnalysisPanel
from softradar.ui.dialogs import ExportPointsDialog, GeorefDialog

TOOLS = {"navigate": ("Navegar", "V", "Zoom y desplazamiento (rueda y arrastre)."),
         "pick": ("Picking", "P", "Clic: agrega un pick a la capa activa; clic derecho: borra el más cercano."),
         "hyperbola": ("Hipérbola", "H", "Mide velocidad, εr y profundidad ajustando hipérbolas.")}


class InterpretationMixin:
    # ------------------------------------------------------------------ construcción
    def _init_interpretation(self) -> None:
        self.raw_channels: list[Radargram] = []
        self.overrides: dict = {}
        self.georef: LineGeoref | None = None
        self.project_path: str | None = None
        self._extra_dirty = False
        self.analysis = AnalysisPanel(self.flow_panel.undo_stack)
        self.dock_analysis = QDockWidget("Análisis e interpretación", self)
        self.dock_analysis.setObjectName("dock_analisis")
        self.dock_analysis.setWidget(self.analysis)
        self.dock_analysis.setMinimumWidth(340)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock_analysis)
        self.tabifyDockWidget(self.dock_analysis, self.dock_history)
        self.dock_analysis.raise_()
        self.analysis.changed.connect(self._redraw_overlays)
        self.analysis.useVelocity.connect(self.use_velocity)
        self.view.sigClicked.connect(self._on_view_click)
        self.flow_panel.undo_stack.cleanChanged.connect(self._on_clean_changed)

    def _build_tools_toolbar(self) -> None:
        """Barra de herramientas de interpretación (segunda fila, tras la de visualización)."""
        tb = QToolBar("Herramientas")
        tb.setObjectName("tb_herramientas")
        tb.setMovable(False)
        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)  # segunda fila: no cabe junto a la visualización
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)
        tb.addWidget(QLabel(" Herramienta: "))
        self.tool_group = QActionGroup(self)
        self.tool_actions: dict[str, QAction] = {}
        for key, (label, sc, tip) in TOOLS.items():
            a = QAction(label, self, checkable=True)
            a.setShortcut(QKeySequence(sc))
            a.setToolTip(f"{label} ({sc}): {tip}")
            a.setChecked(key == "navigate")
            a.triggered.connect(lambda _=False, k=key: self.set_tool(k))
            self.tool_group.addAction(a)
            tb.addAction(a)
            self.tool_actions[key] = a
        esc = QAction(self, shortcut=QKeySequence("Esc"))
        esc.triggered.connect(lambda: self.set_tool("navigate"))
        self.addAction(esc)


    def _build_interpretation_actions(self, m_file) -> None:
        # menú Archivo: proyecto, georreferenciación y exportaciones
        first = m_file.actions()[0]
        self.act_open_project = QAction("Abrir proyecto…", self)
        self.act_open_project.triggered.connect(self.open_project_dialog)
        self.act_save_project = QAction("Guardar proyecto", self, shortcut=QKeySequence.StandardKey.Save)
        self.act_save_project.triggered.connect(self.save_project)
        self.act_save_as = QAction("Guardar proyecto como…", self, shortcut=QKeySequence.StandardKey.SaveAs)
        self.act_save_as.triggered.connect(lambda: self.save_project(ask=True))
        self.act_embed = QAction("Incluir los datos originales al guardar", self, checkable=True)
        self.act_embed.setChecked(self.settings.value("embed_source", "true") in ("true", True))
        self.act_embed.setToolTip("El proyecto lleva una copia del archivo original (portátil, para compartir).")
        self.act_embed.toggled.connect(lambda on: self.settings.setValue("embed_source", "true" if on else "false"))
        for a in (self.act_open_project, self.act_save_project, self.act_save_as, self.act_embed):
            m_file.insertAction(first, a)
        m_file.insertSeparator(first)

        self.act_georef = QAction("Georreferenciar perfil…", self)
        self.act_georef.triggered.connect(self.georef_dialog)
        self.act_ungeoref = QAction("Quitar georreferenciación manual", self)
        self.act_ungeoref.triggered.connect(self.remove_georef)
        m_exp = m_file.addMenu("Exportar interpretación")
        self.exp_actions = {}
        for fmt, label in (("csv", "Tabla CSV (Excel / SIG)…"), ("kmz", "Google Earth (KMZ)…"),
                           ("dxf", "AutoCAD (DXF)…")):
            a = m_exp.addAction(label)
            a.triggered.connect(lambda _=False, f=fmt: self.export_points_dialog(f))
            self.exp_actions[fmt] = a
        m_data = m_file.addMenu("Exportar datos procesados")
        self.act_exp_segy = m_data.addAction("SEG-Y…")
        self.act_exp_segy.triggered.connect(lambda: self.export_data_dialog("segy"))
        self.act_exp_ascii = m_data.addAction("Texto ASCII (matriz)…")
        self.act_exp_ascii.triggered.connect(lambda: self.export_data_dialog("ascii"))
        self.exp_actions["segy"] = self.act_exp_segy
        self.exp_actions["ascii"] = self.act_exp_ascii
        anchor = self.act_export
        m_file.insertMenu(anchor, m_data)
        m_file.insertAction(anchor, self.act_georef)
        m_file.insertAction(anchor, self.act_ungeoref)
        m_file.insertMenu(anchor, m_exp)

    # ------------------------------------------------------------------- herramientas
    def set_tool(self, key: str) -> None:
        if key not in TOOLS:
            return
        self.tool_actions[key].setChecked(True)
        self.view.set_tool_mode(key)
        if key != "navigate":
            self.dock_analysis.show()
            self.dock_analysis.raise_()
            self.analysis.setCurrentIndex(0 if key == "hyperbola" else 1)
            if self.act_original.isChecked():
                self.act_original.setChecked(False)
        self.statusBar().showMessage(f"Herramienta: {TOOLS[key][0]} — {TOOLS[key][2]}", 6000)

    def _on_view_click(self, x: float, y: float, button: int, _mods: int) -> None:
        tool = self.view.tool_mode
        if self.act_original.isChecked():
            self.statusBar().showMessage("La interpretación se hace sobre el resultado del flujo: "
                                         "desactive «Original».", 6000)
            return
        msg = self.analysis.handle_click(tool, x, y, button, self.view.view_tolerance())
        if msg:
            self.statusBar().showMessage(msg, 6000)

    def _redraw_overlays(self) -> None:
        if self.act_original.isChecked():
            self.view.clear_overlays()
            self.view.set_tool_overlay()
            return
        layers, curves, tool = self.analysis.overlays()
        self.view.set_overlays([la[:5] for la in layers], curves)
        self.view.set_tool_overlay(tool.get("curve"), tool.get("points"), tool.get("apex"))

    def figure_overlays(self) -> tuple[list, list]:
        layers, curves, _ = self.analysis.overlays()
        return ([(la[5], la[0], la[1], la[2], la[3]) for la in layers if la[4] and la[1]], curves)

    # ----------------------------------------------------------- fuente y correcciones
    def _rebuild_source(self, reset_view: bool = False) -> None:
        """Original del canal + correcciones del usuario + georreferenciación manual."""
        idx = max(0, self.cb_channel.currentIndex())
        if not self.raw_channels:
            return
        rg = apply_overrides(self.raw_channels[idx], self.overrides)
        if self.georef is not None:
            try:
                rg = rg.replace(gps=track_from_line(rg, self.georef))
            except ValueError as exc:
                self.statusBar().showMessage(f"Georreferenciación no aplicada: {exc}", 8000)
        self.channels = list(self.raw_channels)
        self.channels[idx] = rg
        self._set_source(rg, reset_view=reset_view)

    def use_velocity(self, v: float) -> None:
        if self.source is None:
            return
        self.overrides["v_m_ns"] = float(v)
        self._mark_dirty()
        self._rebuild_source()
        self.statusBar().showMessage(f"Velocidad del radargrama: {fmt_num(v, 4)} m/ns "
                                     "(eje de profundidad, picks y pasos sugeridos).", 8000)

    def show_track_map(self) -> None:
        rg = self._interp_rg()
        if rg is None or rg.gps is None:
            QMessageBox.information(self, "Mapa del recorrido", "El perfil no tiene coordenadas: cargue el GPS "
                                    "o use Archivo → Georreferenciar perfil.")
            return
        from softradar.ui.map_dialog import TrackMapDialog

        colors = {la.name: la.color for la in self.analysis.picks.layers}
        TrackMapDialog(rg, self.analysis.picks, self.analysis.hyps, colors, self).exec()

    def export_data_dialog(self, kind: str) -> None:
        rg = self._interp_rg()
        if rg is None:
            return
        base = os.path.splitext(os.path.basename(rg.source_path))[0] or "radargrama"
        ext, filt = (".sgy", "SEG-Y (*.sgy *.segy)") if kind == "segy" else (".txt", "Texto (*.txt *.csv *.asc)")
        start = os.path.join(self.settings.value("last_export_dir", self.settings.value("last_dir", "")),
                             f"{base}_procesado{ext}")
        path, _ = QFileDialog.getSaveFileName(self, "Exportar datos procesados", start, filt)
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ext
        try:
            if kind == "segy":
                from softradar.io.segy import write_segy

                write_segy(path, rg)
            else:
                from softradar.io.ascii import write_ascii

                write_ascii(path, rg, excel_es=True)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Error al exportar", str(exc))
            return
        self.settings.setValue("last_export_dir", os.path.dirname(path))
        note = " (Δt en picosegundos, convención GPR)" if kind == "segy" else ""
        self.statusBar().showMessage(f"Datos exportados: {os.path.basename(path)}{note}", 8000)

    def georef_dialog(self) -> None:
        if self.source is None:
            return
        dlg = GeorefDialog(self.source, self.georef, self)
        if dlg.exec():
            g = dlg.georef()
            try:
                track_from_line(self.source, g)
            except ValueError as exc:
                QMessageBox.warning(self, "Georreferenciación", str(exc))
                return
            self.georef = g
            self._mark_dirty()
            self._rebuild_source()
            self.statusBar().showMessage("Perfil georreferenciado.", 6000)

    def remove_georef(self) -> None:
        if self.georef is not None:
            self.georef = None
            self._mark_dirty()
            self._rebuild_source()

    # -------------------------------------------------------------------- exportación
    def _interp_rg(self) -> Radargram | None:
        self.ctrl.wait()
        return self.result if self.result is not None else self.source

    def export_points_dialog(self, fmt: str) -> None:
        rg = self._interp_rg()
        if rg is None:
            return
        recs = records(self.analysis.picks, rg, self.analysis.hyps)
        if not recs and fmt != "kmz":
            QMessageBox.information(self, "Sin interpretación", "No hay picks ni hipérbolas guardadas para "
                                    "exportar. Use las herramientas Picking (P) o Hipérbola (H).")
            return
        dlg = ExportPointsDialog(fmt, rg.gps is not None, len(recs), self)
        if not dlg.exec():
            return
        o = dlg.options()
        base = os.path.splitext(os.path.basename(rg.source_path))[0] or "interpretacion"
        start = os.path.join(self.settings.value("last_export_dir", self.settings.value("last_dir", "")),
                             f"{base}_interpretacion.{fmt}")
        filt = {"csv": "CSV (*.csv)", "kmz": "Google Earth (*.kmz)", "dxf": "AutoCAD DXF (*.dxf)"}[fmt]
        path, _ = QFileDialog.getSaveFileName(self, "Exportar interpretación", start, filt)
        if not path:
            return
        if not path.lower().endswith("." + fmt):
            path += "." + fmt
        colors = {la.name: la.color for la in self.analysis.picks.layers}
        try:
            if fmt == "csv":
                res = export_csv(path, recs, o["crs"], o["add_wgs84"], o["excel_es"])
                if o["track"]:
                    export_track_csv(os.path.splitext(path)[0] + "_recorrido.csv", rg, o["crs"], o["excel_es"])
            elif fmt == "kmz":
                res = export_kmz(path, recs, rg, o["crs"], colors)
            else:
                res = export_dxf(path, recs, rg, o["mode"], o["crs"], o["text_height"], colors)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Error al exportar", str(exc))
            return
        self.settings.setValue("last_export_dir", os.path.dirname(path))
        msg = f"Exportados {res.n_points} puntos a {os.path.basename(path)}" + (f" ({res.crs})" if res.crs else "")
        self.statusBar().showMessage(msg, 10000)
        if res.warnings:
            QMessageBox.information(self, "Exportación", "\n\n".join(res.warnings))

    # ------------------------------------------------------------------------ proyecto
    def _mark_dirty(self) -> None:
        self._extra_dirty = True
        self._update_title()

    def is_dirty(self) -> bool:
        return self.source is not None and (self._extra_dirty or not self.flow_panel.undo_stack.isClean())

    def _on_clean_changed(self, _clean: bool) -> None:
        try:
            self._update_title()
        except RuntimeError:
            pass  # la ventana se está destruyendo (la pila de deshacer ya no existe)

    def _update_title(self) -> None:
        if self.source is None:
            self.setWindowTitle(f"{APP_NAME}")
            return
        name = os.path.basename(self.project_path) if self.project_path else os.path.basename(self.source.source_path)
        self.setWindowTitle(f"{APP_NAME} — {name}{' •' if self.is_dirty() else ''}")

    def current_project(self) -> Project:
        src = self.raw_channels[0].source_path if self.raw_channels else ""
        return Project(
            source_path=src, channel=max(0, self.cb_channel.currentIndex()), overrides=dict(self.overrides),
            georef=self.georef.to_dict() if self.georef else None, flow=self.flow_panel.flow.to_dict(),
            display=dataclasses.asdict(self.display), picks=self.analysis.picks.to_dict(),
            hyperbolas=[h.to_dict() for h in self.analysis.hyps],
        )

    def save_project(self, ask: bool = False) -> bool:
        if self.source is None:
            return False
        path = self.project_path
        if ask or not path:
            base = os.path.splitext(os.path.basename(self.raw_channels[0].source_path))[0]
            start = path or os.path.join(self.settings.value("last_dir", ""), base + PROJECT_EXT)
            path, _ = QFileDialog.getSaveFileName(self, "Guardar proyecto", start,
                                                  f"Proyecto SoftRadar (*{PROJECT_EXT})")
            if not path:
                return False
            if not path.lower().endswith(PROJECT_EXT):
                path += PROJECT_EXT
        try:
            save_project(path, self.current_project(), embed_source=self.act_embed.isChecked())
        except (OSError, ProjectError) as exc:
            QMessageBox.critical(self, "No se pudo guardar el proyecto", str(exc))
            return False
        self.project_path = path
        self._extra_dirty = False
        self.flow_panel.undo_stack.setClean()
        self._update_title()
        self.statusBar().showMessage(f"Proyecto guardado: {path}", 6000)
        return True

    def maybe_save(self) -> bool:
        """True si se puede continuar (guardado, descartado o sin cambios)."""
        if not self.is_dirty():
            return True
        ans = QMessageBox.question(
            self, "Cambios sin guardar", "El flujo o la interpretación tienen cambios sin guardar. "
            "¿Guardar el proyecto?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
        if ans == QMessageBox.StandardButton.Save:
            return self.save_project()
        return ans == QMessageBox.StandardButton.Discard

    def open_project_dialog(self) -> None:
        if not self.maybe_save():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Abrir proyecto", self.settings.value("last_dir", ""),
                                              f"Proyecto SoftRadar (*{PROJECT_EXT})")
        if path:
            self.open_project(path)

    def open_project(self, path: str) -> bool:
        try:
            lp = load_project(path)
        except (OSError, ProjectError) as exc:
            QMessageBox.critical(self, "No se pudo abrir el proyecto", str(exc))
            return False
        src = lp.source
        if src is None:
            name = os.path.basename(lp.project.source_path)
            QMessageBox.information(self, "Ubicar archivo original",
                                    f"No se encontró «{name}». Indique dónde está el archivo original.")
            src, _ = QFileDialog.getOpenFileName(self, f"Ubicar {name}", os.path.dirname(path), f"{name} (*)")
            if not src:
                return False
        proj = lp.project
        self.overrides = dict(proj.overrides)  # antes de leer: incluye las opciones de importación ASCII
        if not self.open_file(src, keep_state=True):
            return False
        if 0 <= proj.channel < self.cb_channel.count():
            self.cb_channel.blockSignals(True)
            self.cb_channel.setCurrentIndex(proj.channel)
            self.cb_channel.blockSignals(False)
        self.overrides = dict(proj.overrides)
        self.georef = LineGeoref.from_dict(proj.georef) if proj.georef else None
        self._apply_display_dict(proj.display)
        self._rebuild_source(reset_view=True)
        self.flow_panel.set_flow(Flow.from_dict(proj.flow), text="Abrir proyecto")
        self.analysis.set_state(PickSet.from_dict(proj.picks), [Hyperbola.from_dict(h) for h in proj.hyperbolas])
        self.flow_panel.undo_stack.clear()
        self.project_path = path
        self._extra_dirty = False
        self._update_title()
        if lp.warnings:
            QMessageBox.warning(self, "Proyecto", "\n".join(lp.warnings))
        self.statusBar().showMessage(f"Proyecto abierto: {os.path.basename(path)}", 6000)
        return True

    def _apply_display_dict(self, d: dict) -> None:
        if not d:
            return
        disp = DisplaySettings(**{k: d[k] for k in DisplaySettings.__dataclass_fields__ if k in d})
        self.cb_cmap.setCurrentText(disp.colormap)
        self.sl_clip.setValue(int(round(disp.clip_pct * 10)))
        self.sp_contrast.setValue(disp.gain_display)
        self.ck_depth.setChecked(disp.show_depth)
        if disp.view_mode in VIEW_MODES:
            self.set_view_mode(disp.view_mode)
