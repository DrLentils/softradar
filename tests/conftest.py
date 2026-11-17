"""Configuración común de pruebas."""

import pytest


@pytest.fixture(autouse=True)
def _isolated_user_data(tmp_path, monkeypatch):
    """Ninguna prueba toca las preferencias ni las plantillas reales del usuario."""
    monkeypatch.setenv("SOFTRADAR_DATA_DIR", str(tmp_path / "softradar_datos"))


@pytest.fixture(autouse=True)
def _no_modal_dialogs(monkeypatch):
    """Los cuadros de mensaje modales bloquearían la prueba: se responden automáticamente.

    question → «Descartar» (o «No»); information/warning/critical → «Aceptar». Los textos
    quedan en ``shown`` por si una prueba quiere verificarlos.
    """
    try:
        from PySide6.QtWidgets import QMessageBox
    except ImportError:  # pragma: no cover
        return
    shown: list[tuple[str, str]] = []
    SB = QMessageBox.StandardButton

    def question(_parent, title, text, buttons=None, *_a, **_k):
        shown.append((title, text))
        if buttons is not None and (buttons & SB.Discard) == SB.Discard:
            return SB.Discard
        return SB.No

    def note(_parent, title, text, *_a, **_k):
        shown.append((title, text))
        return SB.Ok

    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(note))
    return shown
