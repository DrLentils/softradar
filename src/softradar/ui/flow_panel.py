"""Panel del flujo de procesamiento: pasos activables, agregar/quitar/mover/arrastrar, deshacer.

Cada cambio del flujo se registra en un ``QUndoStack`` como un par de instantáneas (antes,
después). Así deshacer/rehacer cubre cualquier operación sin lógica inversa específica.
Los cambios de parámetros seguidos del mismo paso se fusionan en una sola acción.
"""

from __future__ import annotations

import copy
import time
from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack
from PySide6.QtWidgets import (
    QAbstractItemView,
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

MERGE_WINDOW_S = 2.0  # ediciones del mismo paso más seguidas que esto se agrupan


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


Snapshot = tuple[Flow, int]  # (flujo, fila seleccionada)


class FlowCommand(QUndoCommand):
    """Cambio del flujo representado por dos instantáneas. El primer redo() no hace nada:
    el panel ya aplicó el cambio antes de registrarlo."""

    MERGE_ID = 4711

    def __init__(self, panel: FlowPanel, before: Snapshot, after: Snapshot, text: str,
                 merge_key: str | None = None) -> None:
        super().__init__(text)
        self.panel, self.before, self.after, self.merge_key = panel, before, after, merge_key
        self.stamp = time.monotonic()
        self._applied = True

    def redo(self) -> None:
        if self._applied:
            self._applied = False
            return
        self.panel.restore(self.after)

    def undo(self) -> None:
        self.panel.restore(self.before)

    def id(self) -> int:
        return self.MERGE_ID if self.merge_key else -1

    def mergeWith(self, other: QUndoCommand) -> bool:  # noqa: N802
        if not isinstance(other, FlowCommand) or other.merge_key != self.merge_key:
            return False
        if other.stamp - self.stamp > MERGE_WINDOW_S:
            return False
        self.after, self.stamp = other.after, other.stamp
        return True


class FlowPanel(QWidget):
    flowChanged = Signal()          # cambió la estructura, el estado activo o parámetros
    stepSelected = Signal(int)      # índice (-1 = ninguno); también tras deshacer/rehacer

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.flow = Flow()
        self.rg: Radargram | None = None
        self.undo_stack = QUndoStack(self)
        self.undo_stack.setUndoLimit(200)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.list = QListWidget()
        self.list.setToolTip("Pasos del flujo, en orden de aplicación. Desmarque la casilla para "
                             "desactivar un paso sin borrarlo; arrástrelo para cambiar el orden.")
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setDefaultDropAction(Qt.DropAction.MoveAction)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.btn_add = QToolButton()
        self.btn_add.setText("Agregar paso ▾")
        self.btn_add.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_add.setMenu(build_add_menu(self, self.add_step))
        self.btn_remove = QToolButton(text="Quitar")
        self.btn_up = QToolButton(text="▲")
        self.btn_down = QToolButton(text="▼")
        self.btn_remove.setToolTip("Quitar el paso seleccionado (se puede deshacer)")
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
        self.list.model().rowsMoved.connect(self._on_rows_moved)

    # ----------------------------------------------------------------- estado
    def set_radargram(self, rg: Radargram | None) -> None:
        self.rg = rg

    def current_index(self) -> int:
        return self.list.currentRow()

    def _snapshot(self, select: int | None = None) -> Snapshot:
        return copy.deepcopy(self.flow), self.list.currentRow() if select is None else select

    def restore(self, snap: Snapshot) -> None:
        """Aplica una instantánea (deshacer/rehacer) y notifica a la ventana."""
        flow, sel = snap
        self.flow = copy.deepcopy(flow)
        self._refresh(select=sel if self.flow.steps else -1)
        self.flowChanged.emit()

    def _refresh(self, select: int | None = None) -> None:
        """Reconstruye la lista y emite ``stepSelected`` una vez (aunque la fila no cambie)."""
        self.list.blockSignals(True)  # itemChanged / currentRowChanged (rowsMoved no se emite aquí)
        self.list.clear()
        for i, s in enumerate(self.flow.steps):
            step = get_step(s.step_id)
            it = QListWidgetItem(f"{i + 1}. {step.name}")
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsDragEnabled)
            it.setCheckState(Qt.CheckState.Checked if s.enabled else Qt.CheckState.Unchecked)
            it.setToolTip(step.describe(s.params))
            it.setData(Qt.ItemDataRole.UserRole, s.uid)
            self.list.addItem(it)
        if select is not None and 0 <= select < len(self.flow.steps):
            self.list.setCurrentRow(select)
        self.list.blockSignals(False)
        self.stepSelected.emit(self.list.currentRow())

    def _commit(self, text: str, mutate: Callable[[], int | None], merge_key: str | None = None,
                refresh: bool = True) -> None:
        """Aplica ``mutate`` (que devuelve la fila a seleccionar) y lo registra para deshacer."""
        before = self._snapshot()
        sel = mutate()
        after = self._snapshot(select=self.list.currentRow() if sel is None else sel)
        if refresh:
            self._refresh(select=after[1])
        self.undo_stack.push(FlowCommand(self, before, after, text, merge_key))
        self.flowChanged.emit()

    def _name(self, idx: int) -> str:
        return get_step(self.flow.steps[idx].step_id).name

    # -------------------------------------------------------------- operaciones
    def add_step(self, step_id: str) -> None:
        step = get_step(step_id)

        def do() -> int:
            idx = self.list.currentRow()
            pos = idx + 1 if idx >= 0 else len(self.flow.steps)
            self.flow.steps.insert(pos, StepConfig(step_id, step.defaults(self.rg)))
            return pos

        self._commit(f"Agregar «{step.name}»", do)

    def remove_selected(self) -> None:
        idx = self.list.currentRow()
        if idx < 0:
            return
        name = self._name(idx)

        def do() -> int:
            del self.flow.steps[idx]
            return min(idx, len(self.flow.steps) - 1)

        self._commit(f"Quitar «{name}»", do)

    def move_selected(self, delta: int) -> None:
        idx = self.list.currentRow()
        j = idx + delta
        if idx < 0 or not (0 <= j < len(self.flow.steps)):
            return
        name = self._name(idx)

        def do() -> int:
            st = self.flow.steps
            st[idx], st[j] = st[j], st[idx]
            return j

        self._commit(f"Mover «{name}»", do)

    def set_flow(self, flow: Flow, text: str = "Reemplazar flujo") -> None:
        new = copy.deepcopy(flow)
        for s in new.steps:  # completa parámetros faltantes y aplica límites
            s.params = get_step(s.step_id).validate(s.params)

        def do() -> int:
            self.flow = new
            return 0 if new.steps else -1

        self._commit(text, do)

    def set_params(self, idx: int, params: dict) -> None:
        """Cambio de parámetros desde el panel de parámetros (no reconstruye el formulario)."""
        if not (0 <= idx < len(self.flow.steps)):
            return
        s = self.flow.steps[idx]
        step = get_step(s.step_id)
        new = step.validate(params)
        if new == s.params:
            return

        def do() -> int:
            s.params = new
            return idx

        self._commit(f"Cambiar «{step.name}»", do, merge_key=f"params:{s.uid}", refresh=False)
        self.update_tooltip(idx)

    def update_tooltip(self, index: int) -> None:
        if 0 <= index < self.list.count():
            s = self.flow.steps[index]
            self.list.item(index).setToolTip(get_step(s.step_id).describe(s.params))

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        idx = self.list.row(item)
        if not (0 <= idx < len(self.flow.steps)):
            return
        enabled = item.checkState() == Qt.CheckState.Checked
        if self.flow.steps[idx].enabled == enabled:
            return
        name = self._name(idx)

        def do() -> int:
            self.flow.steps[idx].enabled = enabled
            return idx

        self._commit(f"{'Activar' if enabled else 'Desactivar'} «{name}»", do)

    def _on_rows_moved(self, *_args) -> None:
        """Reordenamiento por arrastre: el nuevo orden sale de los uid guardados en cada ítem."""
        order = [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]
        by_uid = {s.uid: s for s in self.flow.steps}
        if sorted(order) != sorted(by_uid) or order == [s.uid for s in self.flow.steps]:
            return
        cur = self.list.currentItem()
        moved_uid = cur.data(Qt.ItemDataRole.UserRole) if cur is not None else None
        name = get_step(by_uid[moved_uid].step_id).name if moved_uid in by_uid else "paso"

        def do() -> int:
            self.flow.steps = [by_uid[u] for u in order]
            return order.index(moved_uid) if moved_uid in order else 0

        self._commit(f"Mover «{name}»", do)
