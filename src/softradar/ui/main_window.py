"""Ventana principal (esqueleto del paso 0; se desarrolla en la Fase 1)."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMainWindow

from softradar import APP_NAME, __version__


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1200, 800)
        label = QLabel("SoftRadar — procesamiento de radargramas GPR\n\n(en construcción: Fase 1)")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setCentralWidget(label)
        self.statusBar().showMessage("Listo")
