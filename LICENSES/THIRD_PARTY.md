# Licencias de terceros

Textos incluidos: `LGPL-3.0.txt` y `GPL-3.0.txt` (gnu.org), y el aviso de uso de Qt
con el procedimiento para reemplazarlo en `AVISO_QT_LGPL.md`. Todo se copia dentro del .app y del .dmg.

Versiones exactas según `requirements.txt` / `requirements-dev.txt`. Revisado: 2026-11-17.
Criterio: la app puede comercializarse, por lo que **no se incluye código GPL/AGPL** en el producto distribuido.

## Dependencias de ejecución (se distribuyen dentro del .app)

| Paquete | Versión | Licencia | Notas |
|---|---|---|---|
| PySide6-Essentials | 6.12.0 | LGPL-3.0 (opción elegida) | Enlace dinámico. Obligaciones: incluir el texto LGPL, avisar del uso de Qt, permitir que el usuario reemplace las librerías Qt (las .dylib quedan como archivos separados dentro del .app), no prohibir la ingeniería inversa para depuración de Qt. |
| shiboken6 | 6.12.0 | LGPL-3.0 | Igual que PySide6. |
| pyqtgraph | 0.14.0 | MIT | |
| PyOpenGL | 3.1.10 | BSD | Requerido por pyqtgraph.opengl (3D). |
| numpy | 2.3.5 | BSD-3-Clause | Las ruedas incluyen OpenBLAS (BSD) y libgfortran (GPL con excepción de biblioteca de tiempo de ejecución GCC, apta para uso comercial). |
| scipy | 1.18.1 | BSD-3-Clause | Igual que numpy respecto a OpenBLAS/libgfortran. |
| numba | 0.62.1 | BSD-2-Clause | |
| llvmlite | 0.45.1 | BSD-2-Clause | Incluye LLVM (Apache-2.0 con excepción LLVM). |
| matplotlib | 3.11.2 | Licencia Matplotlib (basada en PSF, compatible BSD) | |
| contourpy | 1.4.0 | BSD-3-Clause | Dependencia de matplotlib. |
| cycler | 0.12.1 | BSD-3-Clause | Dependencia de matplotlib. |
| kiwisolver | 1.5.1 | BSD-3-Clause | Dependencia de matplotlib. |
| fonttools | 4.68.0 | MIT | Dependencia de matplotlib. |
| pyparsing | 3.3.3 | MIT | Dependencia de matplotlib. |
| python-dateutil | 4.0.0 | BSD-3-Clause / Apache-2.0 | |
| packaging | 26.3 | Apache-2.0 o BSD-2-Clause | |
| pillow | 13.0.0 | MIT-CMU (HPND) | |
| ezdxf | 1.4.5 | MIT | |
| pyproj | 3.8.0 | MIT | Incluye PROJ (MIT) y su base de datos EPSG (términos de uso IOGP, distribución permitida). |
| certifi | 2026.10.23 | MPL-2.0 | Solo datos (certificados); MPL es de copyleft por archivo, compatible con uso comercial. |
| colorama | 0.4.6 | BSD-3-Clause | Dependencia de pyqtgraph. |
| typing_extensions | 4.16.0 | PSF-2.0 | |
| tzdata | 2026.6 | Apache-2.0 | |
| Python | 3.12.10 | PSF-2.0 | Intérprete embebido por PyInstaller. |

## Herramientas de desarrollo y empaquetado (no se distribuyen como código de la app)

| Paquete | Versión | Licencia | Notas |
|---|---|---|---|
| pyinstaller | 6.22.3 | GPL-2.0+ con excepción de bootloader | La excepción permite distribuir comercialmente los ejecutables generados. |
| pyinstaller-hooks-contrib | 2026.10 | GPL-2.0 / Apache-2.0 | Solo en tiempo de build. |
| altgraph | 0.17.5 | MIT | |
| macholib | 1.16.4 | MIT | |
| setuptools | 84.2.1 | MIT | |
| pytest | 9.2.0 | MIT | |
| pytest-qt | 4.5.0 | MIT | |
| pluggy | 1.7.0 | MIT | |
| iniconfig | 2.3.1 | MIT | |
| Pygments | 2.21.0 | BSD-2-Clause | |
| ruff | 0.17.5 | MIT | |

## Excluidos deliberadamente
| Paquete | Licencia | Alternativa |
|---|---|---|
| readgssi | GPL-3.0 | Lector DZT propio desde la especificación pública GSSI |
| segyio | LGPL-3.0 | Lector SEG-Y propio |
| obspy | LGPL-3.0 | Lector SEG-Y propio |
| simplekml | LGPL-3.0 | KML propio + zipfile |

## Referencias (sin copiar código)
- GPRPy (MIT) — referencia de algoritmos.
- Documentación pública de formatos: GSSI (DZT/DZG), Sensors & Software (DT1/HD), MALÅ (RD3/RAD), SEG-Y rev1/rev2.
