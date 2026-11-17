"""Ventana del manual: índice, búsqueda y navegación a la ayuda de cada paso."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut, QTextDocument
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from softradar import APP_NAME
from softradar.help.manual import manual_html, sections, step_anchor


class HelpWindow(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle(f"Manual de {APP_NAME}")
        self.resize(1050, 760)
        self._secs = sections()
        self._html = manual_html(self._secs)

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Buscar:"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Palabra o frase (Intro = siguiente coincidencia)")
        self.search.setClearButtonEnabled(True)
        top.addWidget(self.search, 1)
        self.btn_prev = QPushButton("◀")
        self.btn_next = QPushButton("▶")
        self.btn_prev.setToolTip("Coincidencia anterior")
        self.btn_next.setToolTip("Coincidencia siguiente")
        self.found = QLabel("")
        self.btn_save = QPushButton("Guardar como HTML…")
        for w in (self.btn_prev, self.btn_next, self.found, self.btn_save):
            top.addWidget(w)
        lay.addLayout(top)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        parents: dict[int, QTreeWidgetItem] = {}
        for sec in self._secs:
            parent_item = parents.get(sec.level - 1) if sec.level > 1 else None
            it = QTreeWidgetItem([sec.title])
            it.setData(0, Qt.ItemDataRole.UserRole, sec.anchor)
            if parent_item is None:
                self.tree.addTopLevelItem(it)
            else:
                parent_item.addChild(it)
            parents[sec.level] = it
        self.tree.expandToDepth(0)
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(True)
        self.browser.setHtml(self._html)
        split.addWidget(self.tree)
        split.addWidget(self.browser)
        split.setSizes([260, 790])
        lay.addWidget(split, 1)

        self.tree.currentItemChanged.connect(
            lambda it, _prev: it is not None and self.show_anchor(it.data(0, Qt.ItemDataRole.UserRole)))
        self.search.returnPressed.connect(lambda: self.find(forward=True))
        self.search.textChanged.connect(lambda _t: self.find(forward=True, restart=True))
        self.btn_next.clicked.connect(lambda: self.find(forward=True))
        self.btn_prev.clicked.connect(lambda: self.find(forward=False))
        self.btn_save.clicked.connect(self._save)
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self.search.setFocus)
        QShortcut(QKeySequence.StandardKey.Close, self, activated=self.close)

    def show_anchor(self, anchor: str) -> None:
        self.browser.scrollToAnchor(anchor)

    def show_step(self, step_id: str) -> None:
        anchor = step_anchor(step_id)
        it = self._find_item(anchor)
        if it is not None:
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(it)
            self.tree.blockSignals(False)
        self.show_anchor(anchor)

    def _find_item(self, anchor: str) -> QTreeWidgetItem | None:
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop()
            if it.data(0, Qt.ItemDataRole.UserRole) == anchor:
                return it
            stack += [it.child(i) for i in range(it.childCount())]
        return None

    def find(self, forward: bool = True, restart: bool = False) -> bool:
        text = self.search.text().strip()
        if not text:
            self.found.setText("")
            return False
        if restart:
            cur = self.browser.textCursor()
            cur.movePosition(cur.MoveOperation.Start)
            self.browser.setTextCursor(cur)
        flags = QTextDocument.FindFlag(0) if forward else QTextDocument.FindFlag.FindBackward
        ok = self.browser.find(text, flags)
        if not ok:  # volver a empezar desde el otro extremo
            cur = self.browser.textCursor()
            cur.movePosition(cur.MoveOperation.Start if forward else cur.MoveOperation.End)
            self.browser.setTextCursor(cur)
            ok = self.browser.find(text, flags)
        self.found.setText("" if ok else "Sin coincidencias")
        return ok

    def _save(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Guardar manual", f"Manual_{APP_NAME}.html", "HTML (*.html)")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self._html)
