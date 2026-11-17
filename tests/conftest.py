"""Configuración común de pruebas."""

import pytest


@pytest.fixture(autouse=True)
def _isolated_user_data(tmp_path, monkeypatch):
    """Ninguna prueba toca las preferencias ni las plantillas reales del usuario."""
    monkeypatch.setenv("SOFTRADAR_DATA_DIR", str(tmp_path / "softradar_datos"))
