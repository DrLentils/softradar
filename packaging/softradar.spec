# -*- mode: python ; coding: utf-8 -*-
"""Spec de PyInstaller para SoftRadar.app (un build nativo por arquitectura: x86_64 o arm64).

Variables de entorno (las fija packaging/build_macos.sh):
  SOFTRADAR_ARCH   x86_64 | arm64
  SIGN_ID          identidad «Developer ID Application: …» (vacía = firma ad-hoc)
"""

import os
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))  # noqa: F821 (SPECPATH lo define PyInstaller)
sys.path.insert(0, os.path.join(ROOT, "src"))
from softradar import __version__  # noqa: E402

ARCH = os.environ.get("SOFTRADAR_ARCH") or None
SIGN_ID = os.environ.get("SIGN_ID") or None
ENTITLEMENTS = os.path.join(ROOT, "packaging", "entitlements.plist")

hiddenimports = collect_submodules("softradar") + [
    "pyqtgraph.opengl", "OpenGL.platform.darwin", "OpenGL.arrays.numpymodule", "scipy.signal.windows",
    # matplotlib importa el backend según la extensión al guardar (PDF, SVG): PyInstaller no lo ve
    "matplotlib.backends.backend_pdf", "matplotlib.backends.backend_svg", "matplotlib.backends.backend_agg",
]
datas = [(os.path.join(ROOT, "LICENSES"), "LICENSES")]
datas += collect_data_files("pyproj")      # base de datos de PROJ (EPSG:9377)
datas += collect_data_files("pyqtgraph")
datas += collect_data_files("ezdxf")

excludes = ["tkinter", "PyQt5", "PyQt6", "PySide2", "IPython", "pytest", "pytestqt", "PyInstaller",
            "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore", "PySide6.QtQuick",
            "PySide6.QtQml", "PySide6.QtDesigner"]

a = Analysis(  # noqa: F821
    [os.path.join(ROOT, "packaging", "launcher.py")],
    pathex=[os.path.join(ROOT, "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
    # Numba (cache=True) necesita el .py fuente para ubicar su caché (NUMBA_CACHE_DIR).
    module_collection_mode={"softradar.processing.migration": "pyz+py"},
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz, a.scripts, [], exclude_binaries=True, name="SoftRadar", debug=False, strip=False, upx=False,
    console=False, target_arch=ARCH, codesign_identity=SIGN_ID,
    entitlements_file=ENTITLEMENTS if SIGN_ID else None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="SoftRadar")  # noqa: F821
app = BUNDLE(  # noqa: F821
    coll,
    name="SoftRadar.app",
    icon=os.path.join(ROOT, "packaging", "SoftRadar.icns"),
    bundle_identifier="co.softradar.app",
    version=__version__,
    codesign_identity=SIGN_ID,
    entitlements_file=ENTITLEMENTS if SIGN_ID else None,
    info_plist={
        "CFBundleName": "SoftRadar",
        "CFBundleDisplayName": "SoftRadar",
        "CFBundleShortVersionString": __version__,
        "CFBundleVersion": __version__,
        "CFBundleDevelopmentRegion": "es",
        "CFBundleLocalizations": ["es"],
        # El mínimo real lo fijan las ruedas binarias (p. ej. pyproj x86_64 exige macOS 15): lo calcula
        # packaging/min_macos.py y lo pasa build_macos.sh. Así macOS avisa en vez de fallar al ejecutar.
        "LSMinimumSystemVersion": os.environ.get("SOFTRADAR_MIN_MACOS", "14.0"),
        "NSHighResolutionCapable": True,
        "NSHumanReadableCopyright": "SoftRadar — procesamiento de radargramas GPR",
        "LSApplicationCategoryType": "public.app-category.productivity",
        "CFBundleDocumentTypes": [
            {"CFBundleTypeName": "Proyecto SoftRadar", "CFBundleTypeRole": "Editor", "LSHandlerRank": "Owner",
             "CFBundleTypeExtensions": ["srproj"], "LSItemContentTypes": ["co.softradar.srproj"]},
            {"CFBundleTypeName": "Radargrama GPR", "CFBundleTypeRole": "Viewer", "LSHandlerRank": "Alternate",
             "CFBundleTypeExtensions": ["dzt", "DZT", "dt1", "DT1", "rd3", "RD3", "rd7", "RD7", "sgy", "segy"]},
        ],
        "UTExportedTypeDeclarations": [
            {"UTTypeIdentifier": "co.softradar.srproj", "UTTypeDescription": "Proyecto SoftRadar",
             "UTTypeConformsTo": ["public.data", "public.zip-archive"],
             "UTTypeTagSpecification": {"public.filename-extension": ["srproj"]}},
        ],
    },
)
