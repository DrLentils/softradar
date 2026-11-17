"""Punto de entrada: ``python -m softradar``."""

import logging
import sys


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from PySide6.QtWidgets import QApplication

    from softradar import APP_NAME
    from softradar.ui.main_window import MainWindow
    from softradar.ui.widgets import setup_locale_and_pyqtgraph

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    setup_locale_and_pyqtgraph()
    win = MainWindow()
    win.show()
    files = [a for a in sys.argv[1:] if not a.startswith("-")]
    if files:
        win.open_file(files[0])
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
