"""Punto de entrada: ``python -m softradar``."""

import sys


def main() -> int:
    from PySide6.QtWidgets import QApplication

    from softradar import APP_NAME
    from softradar.ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
