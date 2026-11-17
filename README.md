# SoftRadar

Aplicación de escritorio para macOS (Intel y Apple Silicon) para procesar e interpretar radargramas GPR (georradar).
Interfaz en español técnico colombiano.

> Estado: **paso 0** (estructura del proyecto). Ver `CLAUDE.md` para decisiones de arquitectura y avance.

## Requisitos
- macOS 12 o superior.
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

## Datos
Los archivos GPR (.DZT, .DZG, .DT1, .RD3, .SGY…) van en `data/` y **no** se versionan.

## Licencias
Ver `LICENSES/THIRD_PARTY.md`. El proyecto no incluye código GPL/AGPL.
