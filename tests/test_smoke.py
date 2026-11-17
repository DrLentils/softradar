"""Pruebas de humo del paso 0: entorno, regla de arquitectura y CRS CTM12."""

import ast
import pathlib

import pytest

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "softradar"
NO_QT_PACKAGES = ["core", "io", "processing", "analysis", "export"]


def test_version():
    import softradar

    assert softradar.__version__


@pytest.mark.parametrize("pkg", NO_QT_PACKAGES)
def test_non_ui_packages_do_not_import_qt(pkg):
    """processing/, io/, analysis/, export/ y core/ deben poder usarse sin interfaz."""
    for py in (SRC / pkg).rglob("*.py"):
        tree = ast.parse(py.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for n in names:
                assert not n.startswith(("PySide6", "pyqtgraph", "shiboken6")), f"{py}: {n}"


def test_ctm12_roundtrip():
    """EPSG:9377 (Origen Nacional, IGAC) disponible y con ida y vuelta < 1 mm."""
    from pyproj import Transformer

    fwd = Transformer.from_crs(4326, 9377, always_xy=True)
    inv = Transformer.from_crs(9377, 4326, always_xy=True)
    lon, lat = -74.0817, 4.6097  # Bogotá
    e, n = fwd.transform(lon, lat)
    # Origen 4°N 73°W con falso este 5 000 000 m y falso norte 2 000 000 m
    assert 4_800_000 < e < 4_900_000 and 2_000_000 < n < 2_100_000
    lon2, lat2 = inv.transform(e, n)
    e2, n2 = fwd.transform(lon2, lat2)
    assert abs(e2 - e) < 1e-3 and abs(n2 - n) < 1e-3


def test_main_window(qtbot):
    from softradar.ui.main_window import MainWindow

    w = MainWindow()
    qtbot.addWidget(w)
    assert "SoftRadar" in w.windowTitle()
