"""Panel de análisis: hipérbolas (velocidad, εr, profundidad) y picking por capas.

Los cambios de picks e hipérbolas guardadas se registran en la misma pila de deshacer del flujo
(instantáneas). El estado de la herramienta en curso (puntos sin guardar) no se registra.
"""

from __future__ import annotations

import copy

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap, QUndoCommand, QUndoStack
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from softradar.analysis.hyperbola import Hyperbola, HyperbolaFitError, fit_hyperbola, mean_velocity
from softradar.analysis.picks import KINDS, SNAP_MODES, PickSet, make_pick, remove_nearest
from softradar.core.fmt import fmt_num
from softradar.core.model import Radargram, epsr_from_velocity, velocity_from_epsr
from softradar.ui.widgets import LocaleDoubleSpinBox

State = tuple[PickSet, list[Hyperbola]]


class AnalysisCommand(QUndoCommand):
    def __init__(self, panel: AnalysisPanel, before: State, after: State, text: str) -> None:
        super().__init__(text)
        self.panel, self.before, self.after = panel, before, after
        self._applied = True

    def redo(self) -> None:
        if self._applied:
            self._applied = False
            return
        self.panel.restore(self.after)

    def undo(self) -> None:
        self.panel.restore(self.before)


def _swatch(color: str) -> QIcon:
    pm = QPixmap(14, 14)
    pm.fill(QColor(color))
    return QIcon(pm)


class AnalysisPanel(QTabWidget):
    changed = Signal()                 # picks / hipérbolas / herramienta: redibujar
    useVelocity = Signal(float)        # aplicar velocidad al radargrama
    toolRequested = Signal(str)        # el panel pide cambiar de herramienta

    def __init__(self, undo_stack: QUndoStack, parent=None) -> None:
        super().__init__(parent)
        self.undo_stack = undo_stack
        self.picks = PickSet()
        self.hyps: list[Hyperbola] = []
        self.rg: Radargram | None = None
        # estado de la herramienta de hipérbolas
        self.apex: tuple[float, float] | None = None
        self.fit_points: list[tuple[float, float]] = []
        self.current: Hyperbola | None = None
        self._sync = False
        self._build_hyperbola_tab()
        self._build_picks_tab()
        self.refresh()

    # ============================================================== hipérbolas
    def _build_hyperbola_tab(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.hyp_hint = QLabel()
        self.hyp_hint.setWordWrap(True)
        lay.addWidget(self.hyp_hint)
        row = QHBoxLayout()
        self.rb_manual = QRadioButton("Ápice y velocidad")
        self.rb_points = QRadioButton("Ajuste por puntos")
        self.rb_manual.setToolTip("Clic en el ápice de la hipérbola y ajuste la velocidad hasta que la "
                                  "curva calce con las ramas.")
        self.rb_points.setToolTip("Marque 3 o más puntos sobre las ramas; la hipérbola se ajusta por "
                                  "mínimos cuadrados (velocidad, ápice y error).")
        self.rb_points.setChecked(True)
        grp = QButtonGroup(self)
        grp.addButton(self.rb_manual)
        grp.addButton(self.rb_points)
        row.addWidget(self.rb_manual)
        row.addWidget(self.rb_points)
        row.addStretch(1)
        lay.addLayout(row)
        form = QFormLayout()
        self.sp_v = LocaleDoubleSpinBox()
        self.sp_v.setRange(0.01, 0.2998)
        self.sp_v.setDecimals(4)
        self.sp_v.setSingleStep(0.002)
        self.sp_v.setSuffix(" m/ns")
        self.sp_v.setValue(0.1)
        self.sp_eps = LocaleDoubleSpinBox()
        self.sp_eps.setRange(1.0, 81.0)
        self.sp_eps.setDecimals(2)
        self.sp_eps.setValue(epsr_from_velocity(0.1))
        self.sp_r = LocaleDoubleSpinBox()
        self.sp_r.setRange(0.0, 2.0)
        self.sp_r.setDecimals(3)
        self.sp_r.setSingleStep(0.01)
        self.sp_r.setSuffix(" m")
        self.sp_r.setToolTip("Radio del objeto (tuberías). 0 = reflector puntual. Ignorar un radio real "
                             "sobrestima la velocidad (≈ 3 % para 5 cm a 0,6 m de profundidad).")
        self.ck_snap = QCheckBox("Ajustar el clic al pico de amplitud")
        self.ck_snap.setChecked(True)
        form.addRow("Velocidad:", self.sp_v)
        form.addRow("Constante dieléctrica (εr):", self.sp_eps)
        form.addRow("Radio del objeto:", self.sp_r)
        form.addRow("", self.ck_snap)
        lay.addLayout(form)
        self.lbl_result = QLabel("")
        self.lbl_result.setWordWrap(True)
        self.lbl_result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.lbl_result)
        row = QHBoxLayout()
        self.btn_clear_tool = QPushButton("Limpiar")
        self.btn_save_hyp = QPushButton("Guardar medición")
        self.btn_use_v = QPushButton("Usar esta velocidad")
        self.btn_use_v.setToolTip("Aplica la velocidad al radargrama (eje de profundidad, picks, migración "
                                  "y conversión a profundidad sugeridas).")
        for b in (self.btn_clear_tool, self.btn_save_hyp, self.btn_use_v):
            row.addWidget(b)
        lay.addLayout(row)
        box = QGroupBox("Mediciones guardadas")
        bl = QVBoxLayout(box)
        self.tbl_hyp = QTableWidget(0, 7)
        self.tbl_hyp.setHorizontalHeaderLabels(["N.º", "x (m)", "t0 (ns)", "z (m)", "v (m/ns)", "εr", "Error (ns)"])
        self.tbl_hyp.verticalHeader().setVisible(False)
        self.tbl_hyp.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_hyp.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_hyp.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        bl.addWidget(self.tbl_hyp, 1)
        row = QHBoxLayout()
        self.lbl_mean = QLabel("")
        self.btn_del_hyp = QPushButton("Eliminar")
        self.btn_use_mean = QPushButton("Usar velocidad media")
        row.addWidget(self.lbl_mean, 1)
        row.addWidget(self.btn_del_hyp)
        row.addWidget(self.btn_use_mean)
        bl.addLayout(row)
        lay.addWidget(box, 1)
        self.addTab(w, "Hipérbolas")

        self.sp_v.valueChanged.connect(self._on_v)
        self.sp_eps.valueChanged.connect(self._on_eps)
        self.sp_r.valueChanged.connect(lambda _v: self._update_current())
        self.rb_manual.toggled.connect(lambda _c: self.clear_tool())
        self.btn_clear_tool.clicked.connect(self.clear_tool)
        self.btn_save_hyp.clicked.connect(self.save_current)
        self.btn_use_v.clicked.connect(lambda: self.useVelocity.emit(self.sp_v.value()))
        self.btn_del_hyp.clicked.connect(self._delete_hyps)
        self.btn_use_mean.clicked.connect(self._use_mean)

    def _on_v(self, v: float) -> None:
        if self._sync:
            return
        self._sync = True
        self.sp_eps.setValue(epsr_from_velocity(v))
        self._sync = False
        if self.rb_manual.isChecked():
            self._update_current()

    def _on_eps(self, e: float) -> None:
        if self._sync:
            return
        self._sync = True
        self.sp_v.setValue(velocity_from_epsr(e))
        self._sync = False
        if self.rb_manual.isChecked():
            self._update_current()

    def clear_tool(self) -> None:
        self.apex = None
        self.fit_points.clear()
        self.current = None
        self._update_current()

    def _update_current(self) -> None:
        """Recalcula la hipérbola en curso según el modo y actualiza el texto de resultados."""
        r = self.sp_r.value()
        msg = ""
        self.current = None
        if self.rb_manual.isChecked():
            if self.apex is not None:
                self.current = Hyperbola(self.apex[0], self.apex[1], self.sp_v.value(), r)
        elif len(self.fit_points) >= 3:
            xs, ts = zip(*self.fit_points, strict=True)
            try:
                self.current = fit_hyperbola(xs, ts, radius_m=r)
                self._sync = True
                self.sp_v.setValue(self.current.v_m_ns)
                self.sp_eps.setValue(self.current.epsr)
                self._sync = False
            except HyperbolaFitError as exc:
                msg = f"<span style='color:#b00'>{exc}</span>"
        elif self.fit_points:
            msg = f"{len(self.fit_points)} punto(s): marque al menos 3 sobre las ramas."
        h = self.current
        if h is not None:
            msg = (f"<b>v = {fmt_num(h.v_m_ns, 4)} m/ns</b> · εr = {fmt_num(h.epsr, 2)} · "
                   f"profundidad al techo z = <b>{fmt_num(h.depth_m, 3)} m</b><br>"
                   f"ápice x = {fmt_num(h.x0_m, 3)} m, t0 = {fmt_num(h.t0_ns, 2)} ns")
            if h.n_points:
                msg += f" · error RMS {fmt_num(h.rms_ns, 3)} ns ({h.n_points} puntos)"
        self.lbl_result.setText(msg)
        self.btn_save_hyp.setEnabled(h is not None)
        self.btn_use_v.setEnabled(h is not None or self.rb_manual.isChecked())
        self.changed.emit()

    def save_current(self) -> None:
        if self.current is None:
            return
        h = self.current
        label = f"H{len(self.hyps) + 1}"
        self._commit(f"Guardar hipérbola {label}", lambda: self.hyps.append(
            Hyperbola(h.x0_m, h.t0_ns, h.v_m_ns, h.radius_m, h.rms_ns, h.n_points, label)))
        self.clear_tool()

    def _delete_hyps(self) -> None:
        rows = sorted({i.row() for i in self.tbl_hyp.selectedIndexes()}, reverse=True)
        if not rows:
            return

        def do():
            for r in rows:
                del self.hyps[r]

        self._commit("Eliminar hipérbola(s)", do)

    def _use_mean(self) -> None:
        if self.hyps:
            self.useVelocity.emit(mean_velocity(self.hyps)[0])

    # ================================================================== picks
    def _build_picks_tab(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.pick_hint = QLabel()
        self.pick_hint.setWordWrap(True)
        lay.addWidget(self.pick_hint)
        self.list_layers = QListWidget()
        self.list_layers.setToolTip("Capas de interpretación. La casilla muestra u oculta la capa; los "
                                    "picks se agregan a la capa seleccionada.")
        self.list_layers.setMaximumHeight(130)
        lay.addWidget(self.list_layers)
        row = QHBoxLayout()
        self.btn_new_points = QPushButton("+ Objetos")
        self.btn_new_points.setToolTip("Nueva capa de objetos puntuales (tuberías, varillas, anomalías)")
        self.btn_new_horizon = QPushButton("+ Horizonte")
        self.btn_new_horizon.setToolTip("Nueva capa de horizonte (techo de una capa, nivel freático, losa)")
        self.btn_rename = QPushButton("Renombrar…")
        self.btn_color = QPushButton("Color…")
        self.btn_del_layer = QPushButton("Eliminar")
        for b in (self.btn_new_points, self.btn_new_horizon, self.btn_rename, self.btn_color, self.btn_del_layer):
            row.addWidget(b)
        lay.addLayout(row)
        form = QFormLayout()
        self.cb_snap = QComboBox()
        for k, v in SNAP_MODES.items():
            self.cb_snap.addItem(v, k)
        self.cb_snap.setCurrentIndex(self.cb_snap.findData("abs"))
        self.cb_snap.setToolTip("El clic se ajusta al extremo de amplitud más cercano (± medio período de "
                                "la antena) para que los picks sean reproducibles. En horizontes con "
                                "|amplitud|, desde el segundo pick se sigue la polaridad del primero.")
        form.addRow("Ajuste del clic:", self.cb_snap)
        lay.addLayout(form)
        self.tbl_picks = QTableWidget(0, 5)
        self.tbl_picks.setHorizontalHeaderLabels(["N.º", "x (m)", "t (ns)", "z (m)", "Amplitud"])
        self.tbl_picks.verticalHeader().setVisible(False)
        self.tbl_picks.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_picks.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_picks.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(self.tbl_picks, 1)
        row = QHBoxLayout()
        self.lbl_count = QLabel("")
        self.btn_del_picks = QPushButton("Eliminar seleccionados")
        row.addWidget(self.lbl_count, 1)
        row.addWidget(self.btn_del_picks)
        lay.addLayout(row)
        self.addTab(w, "Picks")

        self.btn_new_points.clicked.connect(lambda: self.new_layer("points"))
        self.btn_new_horizon.clicked.connect(lambda: self.new_layer("horizon"))
        self.btn_rename.clicked.connect(self._rename_layer)
        self.btn_color.clicked.connect(self._color_layer)
        self.btn_del_layer.clicked.connect(self._delete_layer)
        self.btn_del_picks.clicked.connect(self._delete_picks)
        self.list_layers.currentRowChanged.connect(self._on_layer_selected)
        self.list_layers.itemChanged.connect(self._on_layer_checked)

    def new_layer(self, kind: str, name: str | None = None) -> None:
        base = name or ("Objetos" if kind == "points" else "Horizonte")
        self._commit(f"Nueva capa «{base}»", lambda: self.picks.add_layer(base, kind))

    def _rename_layer(self) -> None:
        la = self.picks.active_layer()
        if la is None:
            return
        name, ok = QInputDialog.getText(self, "Renombrar capa", "Nombre:", text=la.name)
        name = name.strip()
        if ok and name and name != la.name:
            idx = self.picks.active
            new = self.picks.unique_name(name)
            self._commit(f"Renombrar capa «{la.name}»", lambda: setattr(self.picks.layers[idx], "name", new))

    def _color_layer(self) -> None:
        la = self.picks.active_layer()
        if la is None:
            return
        c = QColorDialog.getColor(QColor(la.color), self, "Color de la capa")
        if c.isValid():
            idx = self.picks.active
            self._commit("Cambiar color de capa", lambda: setattr(self.picks.layers[idx], "color", c.name()))

    def _delete_layer(self) -> None:
        idx = self.picks.active
        if not (0 <= idx < len(self.picks.layers)):
            return
        name = self.picks.layers[idx].name

        def do():
            del self.picks.layers[idx]
            self.picks.active = min(idx, len(self.picks.layers) - 1)

        self._commit(f"Eliminar capa «{name}»", do)

    def _on_layer_selected(self, row: int) -> None:
        if self._sync:
            return
        self.picks.active = row
        self._fill_picks_table()

    def _on_layer_checked(self, item: QListWidgetItem) -> None:
        if self._sync:
            return
        row = self.list_layers.row(item)
        vis = item.checkState() == Qt.CheckState.Checked
        if 0 <= row < len(self.picks.layers) and self.picks.layers[row].visible != vis:
            self._commit("Mostrar/ocultar capa", lambda: setattr(self.picks.layers[row], "visible", vis))

    def _delete_picks(self) -> None:
        la = self.picks.active_layer()
        rows = sorted({i.row() for i in self.tbl_picks.selectedIndexes()}, reverse=True)
        if la is None or not rows:
            return
        idx = self.picks.active
        targets = [la.sorted_picks()[r] for r in rows]

        def do():
            layer = self.picks.layers[idx]
            for t in targets:
                for p in layer.picks:
                    if p == t:
                        layer.picks.remove(p)
                        break

        self._commit(f"Eliminar {len(rows)} pick(s)", do)

    # ============================================================= interacción
    def set_radargram(self, rg: Radargram | None) -> None:
        self.rg = rg
        if rg is not None and self.current is None and self.apex is None and not self.fit_points:
            self._sync = True
            self.sp_v.setValue(rg.v_m_ns)
            self.sp_eps.setValue(rg.epsr)
            self._sync = False
        self.refresh()

    def handle_click(self, tool: str, x: float, y: float, button: int, tol: tuple[float, float]) -> str:
        """Clic sobre el radargrama con una herramienta activa. Devuelve un mensaje para la barra."""
        rg = self.rg
        if rg is None:
            return ""
        if tool == "hyperbola":
            self.setCurrentIndex(0)
            if rg.is_depth:
                return "Las hipérbolas se miden en tiempo: desactive la conversión a profundidad."
            if button == 2:
                if self.fit_points:
                    d = [np.hypot((px - x) / tol[0], (pt - y) / tol[1]) for px, pt in self.fit_points]
                    self.fit_points.pop(int(np.argmin(d)))
                self._update_current()
                return ""
            if self.ck_snap.isChecked():
                p = make_pick(rg, x, y, "abs")
                x, y = p.x_m, p.t_ns
            if self.rb_manual.isChecked():
                self.apex = (x, y)
            else:
                self.fit_points.append((x, y))
            self._update_current()
            return ""
        if tool == "pick":
            self.setCurrentIndex(1)
            if self.picks.active_layer() is None:
                self.picks.add_layer("Objetos", "points")  # primera capa automática (sin deshacer propio)
            la_idx = self.picks.active
            if button == 2:
                before = self._snapshot()
                gone = remove_nearest(self.picks.layers[la_idx], x, y, rg.is_depth, rg.v_m_ns, *tol)
                if gone is None:
                    return "No hay picks cerca del clic en la capa activa."
                self.undo_stack.push(AnalysisCommand(self, before, self._snapshot(), "Eliminar pick"))
                self.refresh()
                return ""
            snap = self.cb_snap.currentData()
            layer = self.picks.layers[la_idx]
            if snap == "abs" and layer.kind == "horizon" and layer.picks:
                # un horizonte sigue una misma fase: se usa la polaridad de su primer pick
                snap = "max" if layer.picks[0].amplitude >= 0 else "min"
            p = make_pick(rg, x, y, snap)
            self._commit("Agregar pick", lambda: self.picks.layers[la_idx].picks.append(p))
            z = p.depth(rg.v_m_ns)
            return f"Pick en x = {fmt_num(p.x_m, 2)} m, z = {fmt_num(z, 3)} m ({self.picks.layers[la_idx].name})"
        return ""

    # ============================================================ deshacer
    def _snapshot(self) -> State:
        return self.picks.copy(), copy.deepcopy(self.hyps)

    def _commit(self, text: str, mutate) -> None:
        before = self._snapshot()
        mutate()
        self.undo_stack.push(AnalysisCommand(self, before, self._snapshot(), text))
        self.refresh()

    def restore(self, state: State) -> None:
        self.picks, self.hyps = state[0].copy(), copy.deepcopy(state[1])
        self.refresh()

    def set_state(self, picks: PickSet, hyps: list[Hyperbola]) -> None:
        """Estado cargado de un proyecto (sin registrar en deshacer)."""
        self.picks, self.hyps = picks, list(hyps)
        self.clear_tool()
        self.refresh()

    # ============================================================ presentación
    def refresh(self) -> None:
        self._sync = True
        self.list_layers.clear()
        for la in self.picks.layers:
            it = QListWidgetItem(_swatch(la.color), f"{la.name} — {KINDS[la.kind].lower()} ({len(la.picks)})")
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if la.visible else Qt.CheckState.Unchecked)
            self.list_layers.addItem(it)
        if 0 <= self.picks.active < len(self.picks.layers):
            self.list_layers.setCurrentRow(self.picks.active)
        self._sync = False
        has_layer = self.picks.active_layer() is not None
        for b in (self.btn_rename, self.btn_color, self.btn_del_layer, self.btn_del_picks):
            b.setEnabled(has_layer)
        self._fill_picks_table()
        self._fill_hyp_table()
        depth = self.rg is not None and self.rg.is_depth
        self.pick_hint.setText(
            "<b>Herramienta Picking (P)</b>: clic izquierdo agrega un pick a la capa seleccionada; "
            "clic derecho borra el más cercano. La profundidad se calcula con la velocidad vigente.")
        self.hyp_hint.setText(
            "<b>Herramienta Hipérbola (H)</b>: "
            + ("<span style='color:#b00'>no disponible en profundidad.</span>" if depth else
               "en «Ajuste por puntos» marque puntos sobre ambas ramas (clic derecho quita uno); en "
               "«Ápice y velocidad» haga clic en el ápice y ajuste la velocidad."))
        self.changed.emit()

    def _fill_picks_table(self) -> None:
        la = self.picks.active_layer()
        picks = la.sorted_picks() if la else []
        v = self.rg.v_m_ns if self.rg is not None else 0.1
        self.tbl_picks.setRowCount(len(picks))
        for r, p in enumerate(picks):
            vals = [str(r + 1), fmt_num(p.x_m, 3), fmt_num(p.t_ns, 2) if p.t_ns is not None else "—",
                    fmt_num(p.depth(v), 3), fmt_num(p.amplitude, 1)]
            for c, val in enumerate(vals):
                it = QTableWidgetItem(val)
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.tbl_picks.setItem(r, c, it)
        self.lbl_count.setText(f"{self.picks.n_picks()} picks en {len(self.picks.layers)} capa(s)")

    def _fill_hyp_table(self) -> None:
        self.tbl_hyp.setRowCount(len(self.hyps))
        for r, h in enumerate(self.hyps):
            vals = [h.label or str(r + 1), fmt_num(h.x0_m, 3), fmt_num(h.t0_ns, 2), fmt_num(h.depth_m, 3),
                    fmt_num(h.v_m_ns, 4), fmt_num(h.epsr, 2), fmt_num(h.rms_ns, 3) if h.n_points else "manual"]
            for c, val in enumerate(vals):
                self.tbl_hyp.setItem(r, c, QTableWidgetItem(val))
        if self.hyps:
            vm, sd = mean_velocity(self.hyps)
            self.lbl_mean.setText(f"Media: {fmt_num(vm, 4)} ± {fmt_num(sd, 4)} m/ns "
                                  f"(εr {fmt_num(epsr_from_velocity(vm), 2)})")
        else:
            self.lbl_mean.setText("Sin mediciones.")
        self.btn_use_mean.setEnabled(bool(self.hyps))
        self.btn_del_hyp.setEnabled(bool(self.hyps))

    def overlays(self) -> tuple[list[tuple], list[tuple], dict]:
        """Datos para dibujar: capas, curvas de hipérbolas guardadas y la herramienta en curso."""
        rg = self.rg
        if rg is None:
            return [], [], {}
        depth = rg.is_depth
        v = rg.v_m_ns
        layers = []
        for la in self.picks.layers:
            ps = la.sorted_picks()
            layers.append((la.color, [p.x_m for p in ps], [p.y(depth, v) for p in ps], la.kind, la.visible,
                           la.name))
        curves = []
        if not depth:
            for h in self.hyps:
                xs, ts = self._curve(h)
                curves.append(("#111111", xs, ts, f"{h.label}: v {fmt_num(h.v_m_ns, 3)}"))
        tool: dict = {}
        if not depth:
            if self.current is not None:
                tool["curve"] = self._curve(self.current)
            if self.fit_points:
                tool["points"] = tuple(map(list, zip(*self.fit_points, strict=True)))
            if self.apex is not None and self.rb_manual.isChecked():
                tool["apex"] = self.apex
        return layers, curves, tool

    def _curve(self, h: Hyperbola) -> tuple[np.ndarray, np.ndarray]:
        rg = self.rg
        x = np.linspace(float(np.min(rg.x_m)), float(np.max(rg.x_m)), 400)
        t = h.t_at(x)
        keep = t <= float(rg.t_ns[-1])
        return x[keep], t[keep]
