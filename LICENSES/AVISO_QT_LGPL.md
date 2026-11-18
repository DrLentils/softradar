# Uso de Qt / PySide6 bajo la LGPLv3

SoftRadar usa **Qt 6** a través de **PySide6** y **shiboken6** (The Qt Company), distribuidos bajo la
*GNU Lesser General Public License* versión 3 (`LGPL-3.0.txt`, que remite a `GPL-3.0.txt`).

- Qt se usa sin modificaciones y **enlazado dinámicamente**: las bibliotecas de Qt van como archivos
  separados dentro de la aplicación, en `SoftRadar.app/Contents/Frameworks/PySide6/Qt/lib/`.
- El código fuente de Qt y PySide6 está disponible en <https://download.qt.io/> y
  <https://code.qt.io/cgit/pyside/pyside-setup.git/> (versión 6.12.0).
- **Reemplazar Qt** por una versión compatible (derecho que otorga la LGPL):
  1. Copie los `*.framework` de su compilación de Qt 6.12 sobre los de
     `SoftRadar.app/Contents/Frameworks/PySide6/Qt/lib/`.
  2. Vuelva a firmar la aplicación de forma local:
     `codesign --force --deep --sign - SoftRadar.app`
     (la aplicación se firma con *disable-library-validation* para admitir bibliotecas reemplazadas).
- La licencia de SoftRadar no prohíbe la ingeniería inversa necesaria para depurar esas modificaciones.

Las demás dependencias (NumPy, SciPy, Numba, llvmlite, Matplotlib, pyqtgraph, Pillow, ezdxf, pyproj,
PyOpenGL…) tienen licencias permisivas; ver `THIRD_PARTY.md`.
