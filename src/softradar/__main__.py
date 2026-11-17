"""Punto de entrada: ``python -m softradar``."""

import logging
import os
import sys


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # Numba guarda sus compilaciones junto al código; dentro de un .app firmado eso no es escribible.
    from softradar.processing.templates import user_data_dir

    os.environ.setdefault("NUMBA_CACHE_DIR", os.path.join(user_data_dir(), "numba_cache"))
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
