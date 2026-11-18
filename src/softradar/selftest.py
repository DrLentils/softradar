"""Autoprueba de la aplicación empaquetada: ``SoftRadar --autoprueba``.

Verifica lo que suele romperse al empaquetar (PyInstaller): base de datos de PROJ con EPSG:9377,
compilación JIT de Numba, lectura y escritura de formatos, figuras de matplotlib, Qt y OpenGL.
Devuelve 0 si todo está bien. Se ejecuta sin pantalla (QT_QPA_PLATFORM=offscreen).
"""

from __future__ import annotations

import os
import platform
import sys
import tempfile
import time
import traceback


def run() -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from softradar.processing.templates import user_data_dir

    os.environ.setdefault("NUMBA_CACHE_DIR", os.path.join(user_data_dir(), "numba_cache"))
    results: list[tuple[str, bool, str]] = []

    def check(name, fn):
        t = time.perf_counter()
        try:
            info = fn() or ""
            results.append((name, True, f"{info} ({time.perf_counter() - t:.2f} s)"))
        except Exception as exc:  # noqa: BLE001
            results.append((name, False, f"{exc}\n{traceback.format_exc(limit=3)}"))

    def proj():
        from softradar.export.crs import to_crs

        e, n, epsg, name = to_crs(-74.0817, 4.6097, "ctm12")
        assert epsg == 9377 and abs(e[0] - 4_880_061.56) < 0.05 and abs(n[0] - 2_067_458.02) < 0.05, (e, n)
        import pyproj

        return f"PROJ {pyproj.proj_version_str}: {name}"

    def numba_jit():
        import numpy as np

        from softradar.processing.migration import kirchhoff_migrate

        out = kirchhoff_migrate(np.random.default_rng(0).normal(size=(64, 32)), 0.0, 0.1, 0.02, 0.1, 0.2)
        assert out.shape == (64, 32) and np.isfinite(out).all()
        import numba

        return f"Numba {numba.__version__}"

    def formats():
        import numpy as np

        from softradar.core.synthetic import SyntheticSpec, make_synthetic
        from softradar.io.dzt import read_dzt
        from softradar.io.dzt_writer import write_dzt
        from softradar.io.segy import read_segy, write_segy

        rg = make_synthetic(SyntheticSpec(n_traces=20, n_samples=128))
        with tempfile.TemporaryDirectory() as d:
            write_dzt(os.path.join(d, "a.dzt"), rg.data, range_ns=12.8, spm=50)
            write_segy(os.path.join(d, "a.sgy"), rg)
            assert read_dzt(os.path.join(d, "a.dzt"))[0].data.shape == rg.data.shape
            assert np.corrcoef(read_segy(os.path.join(d, "a.sgy"))[0].data.ravel(), rg.data.ravel())[0, 1] > 0.999
        return "DZT, SEG-Y"

    def figure():
        from softradar.core.synthetic import make_synthetic
        from softradar.export.figure import FigureOptions, export_figure

        with tempfile.TemporaryDirectory() as d:
            for ext in ("png", "pdf", "tif"):
                export_figure(make_synthetic(), os.path.join(d, f"f.{ext}"), FigureOptions(dpi=72))
        import matplotlib

        return f"Matplotlib {matplotlib.__version__}"

    def dxf_kmz():
        import ezdxf

        return f"ezdxf {ezdxf.__version__}"

    def qt():
        from PySide6 import __version__ as pv
        from PySide6.QtWidgets import QApplication

        from softradar.ui.main_window import MainWindow
        from softradar.ui.widgets import setup_locale_and_pyqtgraph

        app = QApplication.instance() or QApplication(sys.argv[:1])
        setup_locale_and_pyqtgraph()
        w = MainWindow()
        w._extra_dirty = False
        w.deleteLater()
        app.processEvents()
        return f"PySide6 {pv}"

    def opengl():
        import pyqtgraph.opengl  # noqa: F401
        from OpenGL import GL  # noqa: F401

        return "pyqtgraph.opengl importa"

    for name, fn in (("Coordenadas CTM12 (PROJ)", proj), ("Numba (migración)", numba_jit),
                     ("Formatos", formats), ("Figuras", figure), ("DXF", dxf_kmz), ("Interfaz Qt", qt),
                     ("OpenGL (3D)", opengl)):
        check(name, fn)
    from softradar import __version__

    print(f"SoftRadar {__version__} — autoprueba en {platform.machine()} / macOS {platform.mac_ver()[0]}")
    ok = True
    for name, good, info in results:
        print(f"  [{'OK' if good else 'FALLA'}] {name}: {info}")
        ok &= good
    print("Resultado:", "correcto" if ok else "con fallas")
    return 0 if ok else 1
