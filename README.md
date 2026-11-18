# SoftRadar

Aplicación de escritorio para macOS (Intel y Apple Silicon) para procesar e interpretar radargramas GPR (georradar).
Interfaz en español técnico colombiano.

> Estado: **fases 1 a 5** (lectura de DZT, DT1, RD3/RD7, SEG-Y y ASCII; procesamiento, interpretación,
> exportaciones con CTM12, rejillas 3D y empaquetado). Ver `CLAUDE.md` para arquitectura y avance.

## Requisitos de la aplicación empaquetada
| Compilación | macOS mínimo | Motivo |
|---|---|---|
| Apple Silicon (arm64) | el que calcule `packaging/min_macos.py` en la compilación (≥ 14) | Qt 6.12, NumPy, SciPy |
| Intel (x86_64) | **15.0** | la rueda x86_64 de pyproj 3.8.0 se publica solo para macOS 15+ |

## Requisitos de desarrollo
- Python 3.12 **universal2 oficial de python.org** (`/Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12`).
  No usar Homebrew ni el entorno base de Anaconda.

## Instalación para desarrollo
```bash
cd ~/Proyectos/softradar
/Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install --only-binary=:all: -r requirements-dev.txt
pip install -e . --no-deps
```

## Uso
```bash
python -m softradar          # abre la aplicación
pytest                       # ejecuta las pruebas
```

## Compilar la aplicación (.app y .dmg)
```bash
packaging/build_macos.sh x86_64     # en un Mac Intel
packaging/build_macos.sh arm64      # en un Mac Apple Silicon
```
El script corre las pruebas, empaqueta con PyInstaller, firma (ad-hoc, o Developer ID con `SIGN_ID`),
ejecuta la **autoprueba** dentro de la app (`SoftRadar --autoprueba`: PROJ/CTM12, Numba, formatos,
figuras, Qt, OpenGL), notariza si se define `NOTARY_PROFILE` y crea el `.dmg` en `dist/`.
Ambas arquitecturas se pueden compilar en GitHub Actions: *Actions → Compilar macOS → Run workflow*
(o al publicar una etiqueta `v*`); los `.dmg` quedan como artefactos.

## Datos
Los archivos GPR (.DZT, .DZG, .DT1, .RD3, .SGY…) van en `data/` y **no** se versionan.

## Licencias
Ver `LICENSES/THIRD_PARTY.md`. El proyecto no incluye código GPL/AGPL.
