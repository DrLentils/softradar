"""Fase 2 en la interfaz: deshacer/rehacer, arrastrar, plantillas, vista wiggle, manual y lote."""

import pytest
from PySide6.QtCore import QModelIndex

from softradar.io.demo import write_demo_dzt
from softradar.processing.flow import Flow, StepConfig
from softradar.processing.templates import save_flow, user_templates_dir
from softradar.ui.batch_dialog import BatchDialog
from softradar.ui.main_window import MainWindow
from softradar.ui.widgets import setup_locale_and_pyqtgraph


@pytest.fixture
def win(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("SOFTRADAR_DATA_DIR", str(tmp_path / "datos"))
    setup_locale_and_pyqtgraph()
    w = MainWindow()
    qtbot.addWidget(w)
    w.show()
    p = tmp_path / "DEMO.DZT"
    write_demo_dzt(p, n_traces=300)
    w.open_file(str(p))
    w.load_basic_flow()
    w.ctrl.wait()
    return w


def ids(w):
    return [s.step_id for s in w.flow_panel.flow.steps]


def test_param_edits_merge_and_undo_restores_form(win, qtbot):
    fp, stack = win.flow_panel, win.flow_panel.undo_stack
    fp.list.setCurrentRow(1)  # dewow
    n0 = stack.count()
    editors_before = dict(win.param_panel._editors)
    w0 = fp.flow.steps[1].params["window_ns"]
    for v in (3.0, 3.5, 4.0):  # edición seguida → una sola acción
        win.param_panel.paramsChanged.emit({**fp.flow.steps[1].params, "window_ns": v})
    assert stack.count() == n0 + 1
    assert fp.flow.steps[1].params["window_ns"] == 4.0
    assert win.param_panel._editors == editors_before  # el formulario no se reconstruyó
    stack.undo()
    assert fp.flow.steps[1].params["window_ns"] == w0
    spin = win.param_panel._editors["window_ns"][0]
    assert spin.value() == pytest.approx(w0)  # el formulario muestra el valor restaurado
    stack.redo()
    assert fp.flow.steps[1].params["window_ns"] == 4.0
    with qtbot.waitSignal(win.ctrl.resultReady, timeout=10000):
        stack.undo()


def test_structure_changes_undo(win):
    fp, stack = win.flow_panel, win.flow_panel.undo_stack
    base = ids(win)
    fp.list.setCurrentRow(4)
    fp.add_step("stack")
    assert ids(win) == base + ["stack"]
    fp.move_selected(-1)
    assert ids(win)[-2:] == ["stack", "gain_sec"]
    fp.list.item(0).setCheckState(fp.list.item(0).checkState().__class__.Unchecked)
    assert fp.flow.steps[0].enabled is False
    fp.list.setCurrentRow(1)
    fp.remove_selected()
    assert "dewow" not in ids(win)
    assert stack.undoText() == "Quitar «Dewow / remoción DC»"
    for _ in range(4):
        stack.undo()
    assert ids(win) == base and fp.flow.steps[0].enabled
    for _ in range(4):
        stack.redo()
    assert "dewow" not in ids(win) and ids(win)[-2] == "stack"


def test_drag_reorder_is_undoable(win):
    fp = win.flow_panel
    base = ids(win)
    fp.list.setCurrentRow(4)
    model = fp.list.model()
    assert model.moveRow(QModelIndex(), 4, QModelIndex(), 0)  # gain_sec al principio
    assert ids(win) == [base[4]] + base[:4]
    fp.undo_stack.undo()
    assert ids(win) == base


def test_templates_menu_lists_user_templates(win):
    save_flow(f"{user_templates_dir()}/mio.srflow", Flow([StepConfig("dewow", {})]), name="Mi flujo")
    win._fill_templates_menu()
    names = [a.text() for a in win.menu_templates.actions()]
    assert "Redes y tuberías (objetos puntuales)" in names and "Mi flujo" in names
    act = next(a for a in win.menu_templates.actions() if a.text() == "Mi flujo")
    act.trigger()
    assert ids(win) == ["dewow"]
    assert win.flow_panel.undo_stack.undoText() == "Cargar plantilla «Mi flujo»"
    win.flow_panel.undo_stack.undo()
    assert len(ids(win)) == 5


@pytest.mark.parametrize("mode", ["wiggle", "both", "image"])
def test_view_modes(win, qtbot, mode):
    win.set_view_mode(mode)
    v = win.view
    assert win.display.view_mode == mode and win.cb_view.currentData() == mode
    assert v.image.isVisible() == (mode != "wiggle")
    assert v.wiggle_line.isVisible() == (mode != "image")
    if mode != "image":
        x, _y = v.wiggle_line.getData()
        assert x is not None and len(x) > 1000
        assert not v.wiggle_fill.path().isEmpty()


def test_help_opens_at_step(win):
    win.flow_panel.list.setCurrentRow(2)  # remoción de fondo
    win.act_manual.trigger()
    hw = win.help_window
    assert hw is not None and hw.isVisible()
    assert hw.tree.currentItem().text(0) == "Remoción de fondo"
    assert hw.find() is False  # sin texto de búsqueda
    hw.search.setText("hipérbolas")
    assert hw.find()


def test_batch_dialog_runs(win, qtbot, tmp_path):
    files = []
    for i in range(2):
        p = tmp_path / f"P{i}.DZT"
        write_demo_dzt(p, n_traces=80)
        files.append(str(p))
    dlg = BatchDialog(win.flow_panel.flow, win.source, win.display, start_dir=str(tmp_path))
    qtbot.addWidget(dlg)
    dlg.add_paths(files + files[:1])  # el duplicado se ignora
    assert dlg.files.count() == 2
    dlg.out_dir.setText(str(tmp_path / "out"))
    dlg.cb_dpi.setCurrentIndex(0)
    with qtbot.waitSignal(dlg.batchFinished, timeout=30000) as blocker:
        assert dlg.start()
    rep = blocker.args[0]
    assert rep.n_ok == 2 and (tmp_path / "out" / "P0.png").exists()
    assert dlg.btn_run.text() == "Procesar" and not dlg.btn_open_out.isHidden()
