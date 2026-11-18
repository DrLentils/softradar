#!/usr/bin/env bash
# Compila SoftRadar.app y un .dmg nativo para una arquitectura.
#
#   packaging/build_macos.sh <x86_64|arm64>
#
# Variables opcionales:
#   PYTHON          intérprete (por defecto .venv/bin/python; debe ser de la misma arquitectura)
#   SIGN_ID         «Developer ID Application: Nombre (EQUIPO)»; vacío = firma ad-hoc
#   NOTARY_PROFILE  perfil de notarytool en el llavero (xcrun notarytool store-credentials …)
#   SKIP_TESTS=1    no correr pytest antes de compilar
set -euo pipefail

ARCH="${1:-}"
if [[ "$ARCH" != "x86_64" && "$ARCH" != "arm64" ]]; then
    echo "Uso: $0 <x86_64|arm64>" >&2
    exit 2
fi
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PY="${PYTHON:-$ROOT/.venv/bin/python}"
MACHINE="$(uname -m)"
if [[ "$MACHINE" != "$ARCH" ]]; then
    echo "Este Mac es $MACHINE. NumPy, SciPy, Numba y llvmlite publican ruedas por arquitectura:" >&2
    echo "compile $ARCH en un Mac $ARCH o con GitHub Actions (.github/workflows/build-macos.yml)." >&2
    exit 2
fi
PYARCH="$("$PY" -c 'import platform; print(platform.machine())')"
[[ "$PYARCH" == "$ARCH" ]] || { echo "El intérprete $PY corre como $PYARCH, no $ARCH." >&2; exit 2; }
# las extensiones compiladas deben ser de la arquitectura destino
NUMPY_SO="$("$PY" -c 'import numpy._core._multiarray_umath as m; print(m.__file__)' 2>/dev/null || \
            "$PY" -c 'import numpy.core._multiarray_umath as m; print(m.__file__)')"  # NumPy 2 / 1
lipo -archs "$NUMPY_SO" | grep -qw "$ARCH" || { echo "NumPy no es $ARCH: $NUMPY_SO" >&2; exit 2; }

VERSION="$("$PY" -c 'import sys; sys.path.insert(0, "src"); import softradar; print(softradar.__version__)')"
MIN_MACOS="$("$PY" packaging/min_macos.py)"
echo "== SoftRadar $VERSION · $ARCH · Python $("$PY" -V 2>&1 | cut -d' ' -f2) · requiere macOS $MIN_MACOS o posterior"

if [[ "${SKIP_TESTS:-0}" != "1" ]]; then
    echo "== Pruebas"
    QT_QPA_PLATFORM=offscreen "$PY" -m pytest -q -p no:cacheprovider
fi

[[ -f packaging/SoftRadar.icns ]] || "$PY" packaging/make_icon.py

echo "== PyInstaller"
DIST="$ROOT/dist/$ARCH"
WORK="$ROOT/build/$ARCH"
rm -rf "$DIST" "$WORK"
SOFTRADAR_ARCH="$ARCH" SOFTRADAR_MIN_MACOS="$MIN_MACOS" SIGN_ID="${SIGN_ID:-}" "$PY" -m PyInstaller packaging/softradar.spec \
    --noconfirm --clean --log-level WARN --distpath "$DIST" --workpath "$WORK"
APP="$DIST/SoftRadar.app"
rm -rf "$DIST/SoftRadar"  # carpeta intermedia (el .app ya la contiene)

echo "== Firma"
if [[ -n "${SIGN_ID:-}" ]]; then
    # PyInstaller ya firmó cada binario con runtime endurecido; se verifica.
    codesign --verify --deep --strict --verbose=2 "$APP"
else
    codesign --force --deep --sign - --entitlements packaging/entitlements.plist "$APP"
    codesign --verify --deep --strict "$APP"
    echo "   firma ad-hoc (sin cuenta de desarrollador): ver LÉAME en el .dmg"
fi

echo "== Autoprueba de la aplicación empaquetada"
SOFTRADAR_DATA_DIR="$(mktemp -d)" QT_QPA_PLATFORM=offscreen "$APP/Contents/MacOS/SoftRadar" --autoprueba

if [[ -n "${SIGN_ID:-}" && -n "${NOTARY_PROFILE:-}" ]]; then
    echo "== Notarización"
    ZIP="$DIST/SoftRadar-notarizar.zip"
    ditto -c -k --keepParent "$APP" "$ZIP"
    xcrun notarytool submit "$ZIP" --keychain-profile "$NOTARY_PROFILE" --wait
    xcrun stapler staple "$APP"
    rm -f "$ZIP"
fi

echo "== Imagen de disco"
STAGE="$WORK/dmg"
rm -rf "$STAGE"
mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Aplicaciones"
cp -R LICENSES "$STAGE/Licencias"
cat > "$STAGE/LÉAME.txt" <<EOF
SoftRadar $VERSION para macOS ($ARCH) — requiere macOS $MIN_MACOS o posterior

Instalación: arrastre SoftRadar.app a la carpeta Aplicaciones.

$( if [[ -z "${SIGN_ID:-}" ]]; then cat <<'EON'
Esta compilación no está notarizada por Apple. La primera vez macOS indicará que no puede
verificar el desarrollador. Para abrirla, una de estas opciones:
  - macOS 15 o posterior: intente abrirla una vez, luego Ajustes del Sistema → Privacidad y
    seguridad → «Abrir igualmente» (al final de la página).
  - macOS 11 a 14: clic derecho (o Control+clic) sobre SoftRadar.app → Abrir → Abrir.
  - En Terminal:  xattr -dr com.apple.quarantine /Applications/SoftRadar.app
EON
fi )
Licencias de terceros (Qt/PySide6 bajo LGPLv3 y demás): carpeta «Licencias».
EOF
DMG="$ROOT/dist/SoftRadar-$VERSION-macOS$MIN_MACOS-$ARCH.dmg"
rm -f "$DMG"
hdiutil create -quiet -volname "SoftRadar $VERSION" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
if [[ -n "${SIGN_ID:-}" ]]; then
    codesign --force --sign "$SIGN_ID" --timestamp "$DMG"
    if [[ -n "${NOTARY_PROFILE:-}" ]]; then
        xcrun notarytool submit "$DMG" --keychain-profile "$NOTARY_PROFILE" --wait
        xcrun stapler staple "$DMG"
    fi
fi

echo "== Listo"
du -sh "$APP" "$DMG"
