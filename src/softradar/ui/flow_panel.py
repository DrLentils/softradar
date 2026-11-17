"""Panel del flujo de procesamiento: lista de pasos activables, agregar/quitar/mover.

(Fase 1: edición directa. Deshacer/rehacer, arrastrar y plantillas llegan en la Fase 2.)
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from softradar.core.model import Radargram
from softradar.processing.base import StepDef, all_steps, get_step
from softradar.processing.flow import Flow, StepConfig


def build_add_menu(parent: QWidget, on_pick) -> QMenu:
    menu = QMenu("Agregar paso", parent)
    cats: dict[str, list[StepDef]] = {}
    for s in all_steps():
        cats.setdefault(s.category, []).append(s)
    for cat, steps in cats.items():
        sub = menu.addMenu(cat)
        for s in steps:
            act = sub.addAction(s.name)
            act.setToolTip(s.what)
            act.triggered.connect(lambda _=False, sid=s.id: on_pick(sid))
        sub.setToolTipsVisible(True)
    return menu


class FlowPanel(QWidget):
    flowChanged = Signal()          # cambió la estructura o el estado activo
    stepSelected = Signal(int)      # índice (-1 = ninguno)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.flow = Flow()
        self.rg: Radargram | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.list = QListWidget()
        self.list.setToolTip("Pasos del flujo, en orden de aplicación. Desmarque la casilla para "
                             "desactivar un paso sin borrarlo.")
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.btn_add = QToolButton()
        self.btn_add.setText("Agregar paso ▾")
        self.btn_add.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_add.setMenu(build_add_menu(self, self.add_step))
        self.btn_remove = QToolButton(text="Quitar")
        self.btn_up = QToolButton(text="▲")
        self.btn_down = QToolButton(text="▼")
        self.btn_remove.setToolTip("Quitar el paso seleccionado")
        self.btn_up.setToolTip("Mover el paso hacia arriba (se aplica antes)")
        self.btn_down.setToolTip("Mover el paso hacia abajo (se aplica después)")
        for b in (self.btn_add, self.btn_remove, self.btn_up, self.btn_down):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_up.clicked.connect(lambda: self.move_selected(-1))
        self.btn_down.clicked.connect(lambda: self.move_selected(1))
        self.list.currentRowChanged.connect(self.stepSelected.emit)
        self.list.itemChanged.connect(self._on_item_changed)

    def set_radargram(self, rg: Radargram | None) -> None:
        self.rg = rg

    def current_index(self) -> int:
        return self.list.currentRow()

    def _refresh(self, select: int | None = None) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for i, s in enumerate(self.flow.steps):
            step = get_step(s.step_id)
            it = QListWidgetItem(f"{i + 1}. {step.name}")
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if s.enabled else Qt.CheckState.Unchecked)
            it.setToolTip(step.describe(s.params))
            self.list.addItem(it)
        self.list.blockSignals(False)
        if select is not None and 0 <= select < len(self.flow.steps):
            self.list.setCurrentRow(select)
        else:
            self.stepSelected.emit(self.list.currentRow())

    def update_tooltip(self, index: int) -> None:
        if 0 <= index < self.list.count():
            s = self.flow.steps[index]
            self.list.item(index).setToolTip(get_step(s.step_id).describe(s.params))

    def add_step(self, step_id: str) -> None:
        step = get_step(step_id)
        cfg = StepConfig(step_id, step.defaults(self.rg))
        idx = self.list.currentRow()
        pos = idx + 1 if idx >= 0 else len(self.flow.steps)
        self.flow.steps.insert(pos, cfg)
        self._refresh(select=pos)
        self.flowChanged.emit()

    def remove_selected(self) -> None:
        idx = self.list.currentRow()
        if idx < 0:
            return
        del self.flow.steps[idx]
        self._refresh(select=min(idx, len(self.flow.steps) - 1))
        self.flowChanged.emit()

    def move_selected(self, delta: int) -> None:
        idx = self.list.currentRow()
        j = idx + delta
        if idx < 0 or not (0 <= j < len(self.flow.steps)):
            return
        st = self.flow.steps
        st[idx], st[j] = st[j], st[idx]
        self._refresh(select=j)
        self.flowChanged.emit()

    def set_flow(self, flow: Flow) -> None:
        self.flow = flow
        self._refresh(select=0 if flow.steps else None)
        self.flowChanged.emit()

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        idx = self.list.row(item)
        self.flow.steps[idx].enabled = item.checkState() == Qt.CheckState.Checked
        self.flowChanged.emit()
