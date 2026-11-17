"""Diálogo de procesamiento por lote (la lógica está en processing/batch.py, sin Qt)."""

from __future__ import annotations

import copy
import os
import threading

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from softradar.core.display import DisplaySettings
from softradar.core.model import Radargram
from softradar.io.registry import READERS, file_filter, read_any
from softradar.processing.batch import FIGURE_FORMATS, BatchOptions, BatchReport, run_batch
from softradar.processing.flow import Flow
from softradar.processing.templates import (
    BUILTIN_TEMPLATES,
    FLOW_EXT,
    TemplateError,
    list_user_templates,
    load_flow,
    template_flow,
)
from softradar.ui.widgets import LocaleDoubleSpinBox


class _Bridge(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)   # BatchReport
    failed = Signal(str)


class BatchDialog(QDialog):
    batchFinished = Signal(object)  # BatchReport (para pruebas y para la ventana principal)

    def __init__(self, current_flow: Flow, current_rg: Radargram | None, display: DisplaySettings,
                 start_dir: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Procesamiento por lote")
        self.resize(720, 640)
        self.current_flow = copy.deepcopy(current_flow)
        self.current_rg = current_rg
        self.display = copy.deepcopy(display)
        self.start_dir = start_dir or os.path.expanduser("~")
        self._cancel: threading.Event | None = None
        self._thread: threading.Thread | None = None
        self.report: BatchReport | None = None
        lay = QVBoxLayout(self)

        box_files = QGroupBox("Archivos")
        fl = QVBoxLayout(box_files)
        self.files = QListWidget()
        self.files.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        fl.addWidget(self.files, 1)
        row = QHBoxLayout()
        self.btn_add = QPushButton("Agregar archivos…")
        self.btn_dir = QPushButton("Agregar carpeta…")
        self.ck_recursive = QCheckBox("Incluir subcarpetas")
        self.btn_remove = QPushButton("Quitar")
        self.btn_clear = QPushButton("Limpiar")
        for w in (self.btn_add, self.btn_dir, self.ck_recursive):
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(self.btn_remove)
        row.addWidget(self.btn_clear)
        fl.addLayout(row)
        lay.addWidget(box_files, 1)

        box_cfg = QGroupBox("Flujo y salida")
        form = QFormLayout(box_cfg)
        self.cb_flow = QComboBox()
        n = len(self.current_flow.steps)
        self.cb_flow.addItem(f"Flujo actual ({n} pasos)", ("current", None))
        for t in BUILTIN_TEMPLATES:
            self.cb_flow.addItem(f"Plantilla: {t.name}", ("builtin", t))
        for t in list_user_templates():
            self.cb_flow.addItem(f"Mi plantilla: {t.name}", ("user", t))
        self.cb_flow.addItem("Desde archivo .srflow…", ("file", None))
        self.cb_flow.setToolTip("Flujo que se aplicará a todos los archivos. Las plantillas de fábrica "
                                "toman los valores sugeridos del primer archivo (o del abierto).")
        self.cb_flow.setEnabled(True)
        form.addRow("Flujo:", self.cb_flow)
        out_row = QHBoxLayout()
        self.out_dir = QLineEdit(os.path.join(self.start_dir, "SoftRadar_lote"))
        self.btn_out = QPushButton("Elegir…")
        out_row.addWidget(self.out_dir, 1)
        out_row.addWidget(self.btn_out)
        form.addRow("Carpeta de salida:", out_row)
        self.cb_fmt = QComboBox()
        for k, v in FIGURE_FORMATS.items():
            self.cb_fmt.addItem(v, k)
        form.addRow("Formato de figura:", self.cb_fmt)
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
        size = QHBoxLayout()
        size.addWidget(self.width)
        size.addWidget(QLabel("×"))
        size.addWidget(self.height)
        form.addRow("Tamaño del radargrama:", size)
        self.cb_dpi = QComboBox()
        for d in (150, 300, 600):
            self.cb_dpi.addItem(f"{d} dpi", d)
        self.cb_dpi.setCurrentIndex(1)
        form.addRow("Resolución:", self.cb_dpi)
        self.ck_overwrite = QCheckBox("Sobrescribir figuras existentes")
        self.ck_overwrite.setToolTip("Si no se marca, se agrega _1, _2… al nombre.")
        form.addRow("", self.ck_overwrite)
        form.addRow(QLabel("Se usa la presentación actual (paleta, recorte, contraste y modo de vista). "
                           "En la carpeta quedan también un registro CSV y una copia del flujo."))
        lay.addWidget(box_cfg)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.progress)
        lay.addWidget(self.status)
        btns = QHBoxLayout()
        self.btn_open_out = QPushButton("Abrir carpeta de salida")
        self.btn_open_out.setVisible(False)
        self.btn_run = QPushButton("Procesar")
        self.btn_run.setDefault(True)
        self.btn_close = QPushButton("Cerrar")
        btns.addWidget(self.btn_open_out)
        btns.addStretch(1)
        btns.addWidget(self.btn_run)
        btns.addWidget(self.btn_close)
        lay.addLayout(btns)

        self.bridge = _Bridge()
        self.bridge.progress.connect(self._on_progress, Qt.ConnectionType.QueuedConnection)
        self.bridge.finished.connect(self._on_finished, Qt.ConnectionType.QueuedConnection)
        self.bridge.failed.connect(self._on_failed, Qt.ConnectionType.QueuedConnection)
        self.btn_add.clicked.connect(self._add_files)
        self.btn_dir.clicked.connect(self._add_dir)
        self.btn_remove.clicked.connect(self._remove)
        self.btn_clear.clicked.connect(self.files.clear)
        self.btn_out.clicked.connect(self._choose_out)
        self.btn_run.clicked.connect(self._run_or_cancel)
        self.btn_close.clicked.connect(self.reject)
        self.btn_open_out.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.out_dir.text())))
        self.cb_flow.activated.connect(self._on_flow_choice)
        self._file_template = None

    # -------------------------------------------------------------- archivos
    def paths(self) -> list[str]:
        return [self.files.item(i).text() for i in range(self.files.count())]

    def add_paths(self, paths: list[str]) -> None:
        have = set(self.paths())
        for p in paths:
            if p not in have:
                self.files.addItem(p)
                have.add(p)
        self._update_status()

    def _add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Agregar radargramas", self.start_dir, file_filter())
        if paths:
            self.start_dir = os.path.dirname(paths[0])
            self.add_paths(sorted(paths))

    def _add_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Agregar carpeta", self.start_dir)
        if not d:
            return
        from softradar.io.registry import ASCII_EXTS

        exts = tuple(e for e in READERS if e not in ASCII_EXTS)  # los .csv/.txt pueden ser registros
        found = []
        for root, _dirs, files in os.walk(d):
            found += [os.path.join(root, f) for f in files if f.lower().endswith(exts)]
            if not self.ck_recursive.isChecked():
                break
        if not found:
            QMessageBox.information(self, "Sin archivos", "La carpeta no contiene radargramas soportados.")
        self.add_paths(sorted(found))

    def _remove(self) -> None:
        for it in self.files.selectedItems():
            self.files.takeItem(self.files.row(it))
        self._update_status()

    def _choose_out(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Carpeta de salida", self.out_dir.text())
        if d:
            self.out_dir.setText(d)

    def _on_flow_choice(self, idx: int) -> None:
        kind, _ = self.cb_flow.itemData(idx)
        if kind != "file":
            return
        path, _ = QFileDialog.getOpenFileName(self, "Plantilla de flujo", self.start_dir,
                                              f"Plantilla SoftRadar (*{FLOW_EXT})")
        if not path:
            self.cb_flow.setCurrentIndex(0)
            return
        try:
            tpl = load_flow(path)
        except (OSError, TemplateError) as exc:
            QMessageBox.warning(self, "Plantilla no válida", str(exc))
            self.cb_flow.setCurrentIndex(0)
            return
        self.cb_flow.insertItem(idx, f"Archivo: {tpl.name}", ("user", tpl))
        self.cb_flow.setCurrentIndex(idx)

    def _update_status(self) -> None:
        self.status.setText(f"{self.files.count()} archivo(s) en la lista.")

    # ------------------------------------------------------------- ejecución
    def chosen_flow(self) -> Flow:
        kind, tpl = self.cb_flow.currentData()
        if kind == "current":
            return copy.deepcopy(self.current_flow)
        rg = self.current_rg
        if tpl.use_suggest and rg is None and self.paths():
            try:
                rg = read_any(self.paths()[0])[0]
            except Exception:  # noqa: BLE001 — sin datos se usan los valores por defecto
                rg = None
        return template_flow(tpl, rg)

    def options(self) -> BatchOptions:
        return BatchOptions(
            out_dir=self.out_dir.text().strip(), fig_format=self.cb_fmt.currentData(),
            width_cm=self.width.value(), height_cm=self.height.value(), dpi=int(self.cb_dpi.currentData()),
            display=self.display, overwrite=self.ck_overwrite.isChecked(),
        )

    def _run_or_cancel(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            if self._cancel is not None:
                self._cancel.set()
                self.status.setText("Cancelando… (se termina el archivo en curso)")
            return
        self.start()

    def start(self) -> bool:
        paths = self.paths()
        if not paths:
            QMessageBox.information(self, "Lote", "Agregue al menos un archivo.")
            return False
        opts = self.options()
        if not opts.out_dir:
            QMessageBox.information(self, "Lote", "Indique la carpeta de salida.")
            return False
        flow = self.chosen_flow()
        if not flow.steps:
            ans = QMessageBox.question(self, "Flujo vacío", "El flujo no tiene pasos: se exportarán los "
                                       "datos sin procesar. ¿Continuar?")
            if ans != QMessageBox.StandardButton.Yes:
                return False
        self._cancel = threading.Event()
        self.progress.setRange(0, len(paths))
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.btn_open_out.setVisible(False)
        self.btn_run.setText("Cancelar")
        self.btn_close.setEnabled(False)
        for w in (self.btn_add, self.btn_dir, self.btn_remove, self.btn_clear, self.cb_flow):
            w.setEnabled(False)

        def work() -> None:
            try:
                rep = run_batch(paths, flow, opts, progress=self.bridge.progress.emit, cancel=self._cancel)
                self.bridge.finished.emit(rep)
            except Exception as exc:  # noqa: BLE001
                self.bridge.failed.emit(str(exc))

        self._thread = threading.Thread(target=work, name="lote", daemon=True)
        self._thread.start()
        return True

    def _on_progress(self, i: int, n: int, name: str) -> None:
        self.progress.setValue(i)
        if name:
            self.status.setText(f"Procesando {i + 1} de {n}: {name}")

    def _end(self) -> None:
        self.btn_run.setText("Procesar")
        self.btn_close.setEnabled(True)
        for w in (self.btn_add, self.btn_dir, self.btn_remove, self.btn_clear, self.cb_flow):
            w.setEnabled(True)

    def _on_finished(self, rep: BatchReport) -> None:
        self.report = rep
        self._end()
        self.progress.setValue(self.progress.maximum())
        msg = f"{rep.n_ok} correcto(s), {rep.n_failed} con error"
        if rep.cancelled:
            msg = "Lote cancelado. " + msg
        fails = [f"• {os.path.basename(i.path)}: {i.message}" for i in rep.items if not i.ok][:8]
        self.status.setText(msg + ".\nRegistro: " + os.path.basename(rep.log_path)
                            + ("\n" + "\n".join(fails) if fails else ""))
        self.btn_open_out.setVisible(True)
        self.batchFinished.emit(rep)

    def _on_failed(self, msg: str) -> None:
        self._end()
        self.status.setText(f"El lote se detuvo: {msg}")
        QMessageBox.critical(self, "Error en el lote", msg)

    def reject(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return  # no cerrar mientras procesa (use Cancelar)
        super().reject()
