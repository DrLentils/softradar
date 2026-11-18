"""Punto de entrada: ``python -m softradar``."""

import logging
import os
import sys


def main() -> int:
    if "--autoprueba" in sys.argv:
        from softradar.selftest import run

        return run()
    if "--version" in sys.argv:
        from softradar import __version__

        print(f"SoftRadar {__version__}")
        return 0
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # Numba guarda sus compilaciones junto al código; dentro de un .app firmado eso no es escribible.
    from softradar.processing.templates import user_data_dir

    os.environ.setdefault("NUMBA_CACHE_DIR", os.path.join(user_data_dir(), "numba_cache"))
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication

    from softradar import APP_NAME
    from softradar.ui.main_window import MainWindow
    from softradar.ui.widgets import setup_locale_and_pyqtgraph

    class App(QApplication):
        """Atiende los archivos abiertos desde Finder (doble clic en .srproj/.DZT o arrastrar al Dock)."""

        window: MainWindow | None = None
        pending: list[str] = []

        def event(self, ev):  # noqa: N802 — API de Qt
            if ev.type() == QEvent.Type.FileOpen:
                path = ev.file()
                if self.window is not None:
                    if self.window.maybe_save():
                        self.window.open_file(path)
                else:
                    self.pending.append(path)
                return True
            return super().event(ev)

    app = App(sys.argv)
    app.setApplicationName(APP_NAME)
    setup_locale_and_pyqtgraph()
    win = MainWindow()
    app.window = win
    win.show()
    files = [a for a in sys.argv[1:] if not a.startswith("-")] + app.pending
    if files:
        win.open_file(files[0])
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
