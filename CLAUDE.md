# SoftRadar — Guía del proyecto para Claude

App de escritorio macOS (Intel x86_64 y Apple Silicon arm64) para procesar radargramas GPR.
Meta: superar en usabilidad y capacidades a RADAN (GSSI) y GeoLitix. Toda la UI en español técnico colombiano.
Plan completo aprobado: ver sección "Fases". Detenerse al final de cada fase, explicar cómo probarla y esperar visto bueno.

## Entorno
- Python 3.12 **oficial universal2 de python.org**: `/Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12`.
  Nunca Homebrew (compila desde fuente en este Intel) ni el base de Anaconda. Si falta, detenerse y pedir al usuario que lo instale.
- Entorno virtual propio del proyecto: `.venv/` (ignorado por git).
- Versiones exactas fijadas en `requirements.txt` (runtime) y `requirements-dev.txt` (pruebas/empaquetado).
- Proyecto fuera de iCloud: `~/Proyectos/softradar`. Repositorio privado GitHub `softradar` (gh).
- Datos GPR reales en `data/` (ignorada). Nunca se versionan .DZT/.DZG/.DT1/.HD/.RD3/.RD7/.RAD/.SGY, etc.

## Stack y licencias (sin GPL/AGPL: la app puede comercializarse)
| Componente | Librería | Licencia |
|---|---|---|
| GUI | PySide6 | LGPLv3 (enlace dinámico; documentar y permitir reemplazo de Qt) |
| Radargrama 2D | pyqtgraph | MIT |
| 3D / cortes | pyqtgraph.opengl | MIT |
| Numérico | NumPy, SciPy | BSD |
| Aceleración | Numba | BSD |
| Figuras de informe | Matplotlib | PSF-like, compatible BSD |
| TIFF | Pillow | HPND |
| DXF | ezdxf | MIT |
| Coordenadas | pyproj | MIT |
| KMZ | KML propio + zipfile | — (se evita simplekml, LGPL) |
| SEG-Y | lector propio | — (se evitan segyio y obspy, LGPL) |
| Empaquetado | PyInstaller | GPL con excepción de bootloader (apto comercial) |
| Pruebas | pytest, pytest-qt | MIT |

- No usar ni copiar readgssi (GPL). El lector DZT se escribe desde la especificación pública de GSSI. GPRPy (MIT) solo como referencia.
- Mantener `LICENSES/THIRD_PARTY.md` al día con cada dependencia.

## Arquitectura (`src/softradar/`)
- `core/`: `model.py` (Radargram: data float32 [muestras × trazas], dt_ns, x_m, marcas, gps, encabezado, t0_ns, v_m_ns) y `params.py` (ParamSpec: nombre, etiqueta_es, unidad, mín, máx, típico, tooltip_es; fuente única de la UI y la ayuda).
- `io/`: lectores por extensión (`dzt`+`dzg`, `dt1`, `mala` (rd3/rd7), `segy`, `ascii`), `gps.py` (NMEA,
  .GPS, .COR, `track_from_points`, `actual_name` para mayúsculas en macOS) y `registry.py` (extensiones;
  elegir .HD/.RAD abre el archivo de datos). Cada lector deja `header["summary"]` (filas en español) y
  `header["warnings"]`; los escritores (`write_dt1`, `write_mala`, `write_segy`, `write_ascii`) sirven a
  pruebas y exportación.
- `processing/`: un Step por filtro con `apply(rg) -> rg` **pura**, más `flow.py` (lista de pasos con caché por prefijo),
  `traces.py` (cambios del eje de trazas que mantienen x_m/marcas/GPS coherentes: todo paso que cambie
  trazas debe usarlo), `templates.py` (plantillas .srflow) y `batch.py` (lote, sin Qt).
  `base.STEP_ORDER` fija el orden de menús y manual: agregar ahí cada paso nuevo.
- `help/manual.py`: manual HTML generado desde StepDef/ParamSpec y plantillas (sin Qt).
- `analysis/`: `hyperbola.py` (modelo con radio, ajuste lineal t² + mínimos cuadrados), `picks.py` (PickSet,
  ajuste al pico, `records()` = filas de exportación), `georef.py` (perfil recto inicio/fin).
- `export/`: `crs.py` (CTM12/WGS84/UTM), `points.py` (CSV/KMZ/DXF), `project.py` (.srproj), `figure.py`.
- `ui/interpretation.py`: clase mixta de MainWindow (herramientas, georreferenciación, exportaciones,
  proyecto); `ui/analysis_panel.py` (pestañas Hipérbolas/Picks; comparte la pila de deshacer del flujo).
- Dominio vertical: `Radargram.domain` = time|depth. Presentación usa `y_axis/dy/y0/y_label`; `t_ns` lanza
  error en profundidad. Los pasos de tiempo tienen `depth_ok=False` y fallan tras «Conversión a profundidad».
- Picks en coordenadas del resultado del flujo (x_m, t_ns o z_m); su z se calcula con la v vigente.
- MainWindow guarda `raw_channels` + `overrides` + `georef`; `_rebuild_source()` los combina. Nunca
  modificar `channels` directamente.
- `analysis/`: ajuste de hipérbolas y picks.
- `export/`: figuras (matplotlib), CSV, KMZ, DXF, proyecto `.srproj` (zip con manifest JSON).
- `ui/`: ventanas, visor, panel de flujo (QUndoStack), panel de parámetros generado desde ParamSpec, worker en hilo.
- `processing/`, `io/`, `analysis/` y `export/` **no importan Qt**.

## Sistemas de coordenadas en exportaciones
- Las exportaciones con coordenadas (CSV, KMZ, DXF) ofrecen tres opciones:
  1. **Origen Nacional CTM12 – MAGNA-SIRGAS (EPSG:9377)**, del IGAC (Resolución 471 de 2020).
  2. **WGS84 geográficas** (EPSG:4326), en latitud y longitud en grados decimales.
  3. **UTM WGS84**, con la zona detectada automáticamente según la longitud (EPSG:326xx/327xx).
- Valor por defecto según el formato:
  - **DXF: CTM12 (EPSG:9377)**, porque es el sistema oficial de Colombia para planos y está en metros.
  - CSV: CTM12. Opcionalmente se agregan columnas WGS84.
  - KMZ: la geometría va **siempre** en WGS84, porque el estándar KML lo exige. Las coordenadas CTM12 o UTM van como atributos en la descripción de cada punto.
- Las transformaciones se hacen con `pyproj.Transformer` (`always_xy=True`). La lógica vive en `export/crs.py`, sin Qt.
- Al empaquetar hay que verificar que la base de datos de PROJ incluida reconoce EPSG:9377.
- Pruebas: un punto de control conocido WGS84 → CTM12 → WGS84, con un error de ida y vuelta menor a 1 mm.

## Convenciones
- Código e identificadores en inglés. Todo texto visible al usuario va en español técnico colombiano.
- Unidades explícitas en los nombres de parámetros: `window_ns`, `freq_mhz`, `v_m_ns`, `att_db_m`, `n_traces`, `dist_m`.
- Cada filtro incluye: qué hace (2-3 líneas), cuándo usarlo, cada parámetro con unidad y rango típico, y un tooltip por campo.
- Procesamiento en float32, en un hilo de trabajo, sin bloquear la UI. Numba para Kirchhoff, AGC y deconvolución.
- La UI muestra números con coma decimal (es-CO) y acepta coma o punto al escribir.
- Cada filtro tiene una prueba unitaria con datos sintéticos (ondícula de Ricker, hipérbola con velocidad conocida, capas).

## Empaquetado
- Dos builds nativos (x86_64 y arm64), no universal2: NumPy, SciPy, Numba y llvmlite publican ruedas por arquitectura.
- Script `packaging/build_macos.sh <x86_64|arm64>`. Para arm64 se usa un Mac Apple Silicon o GitHub Actions `macos-14`.
- Firma: Developer ID → `codesign --options runtime --timestamp` con entitlements `allow-jit` y `allow-unsigned-executable-memory` → `notarytool` → `stapler`. Sin cuenta de pago: firma ad-hoc más `xattr -dr com.apple.quarantine`.

## Fases
1. Lector DZT (SIR 3000) + visualización + tiempo cero, dewow, remoción de fondo, ganancias, pasabanda + exportar PNG.
2. Flujo no destructivo, deshacer/rehacer, plantillas, lote, ayuda completa, TIFF/PDF, wiggle, apilamiento, distancia.
3. Hipérbolas (v, εr, profundidad), migración Kirchhoff/Stolt, profundidad, picking, CSV/KMZ/DXF (con CTM12), `.srproj`.
4. DT1/HD, RD3/RAD/RD7, SEG-Y, ASCII; F-K, deconvolución, Hilbert, corrección topográfica, GPS.
5. 3D / time slices y empaquetado final Intel + ARM.

## Estado de avance
- [x] Plan aprobado (2026-11-17).
- [x] Requisito agregado: CTM12 (EPSG:9377) en las exportaciones con coordenadas; es el valor por defecto en DXF.
- [x] Paso 0 (2026-11-17): Python 3.12.10 universal2, `.venv`, dependencias fijadas, esqueleto `src/softradar/`,
      prueba de humo (8 pruebas: regla sin-Qt, CTM12, ventana), repo privado GitHub `softradar`.
- [x] Fase 1 (2026-11-17): lector DZT/DZG (SIR 3000), visor con marcas y eje de profundidad, espectro, tiempo cero
      (umbral/pico/manual, alinear trazas), dewow/DC, remoción de fondo, ganancias (AGC, SEC, lineal, potencia,
      por puntos), pasabanda, exportar PNG/TIFF/PDF, archivo de demostración. 55 pruebas. **Pendiente: visto bueno.**
- [x] Fase 1 aprobada por el usuario (2026-11-17).
- [x] Fase 2 (2026-11-17): deshacer/rehacer (QUndoStack con instantáneas, fusión de ediciones seguidas),
      arrastrar pasos, plantillas de fábrica y de usuario (.srflow), lote con registro CSV, manual (F1),
      wiggle en visor y figura, apilamiento, normalización de distancia por marcas / paso constante,
      recorte e inversión del perfil. 136 pruebas. **Pendiente: visto bueno.**
- [x] Fase 2 aprobada por el usuario (2026-11-17).
- [x] Fase 3 (2026-11-17): hipérbolas (ajuste por puntos o ápice+v, radio, media ponderada), migración
      Kirchhoff (Numba, peso cos²) y Stolt, conversión a profundidad (constante o capas), picking por capas
      (objetos/horizontes, ajuste al pico, polaridad fija en horizontes), georreferenciación manual por
      inicio/fin, CSV/KMZ/DXF con CTM12 por defecto, proyecto .srproj (con copia opcional del original).
      178 pruebas. **Pendiente: visto bueno.**
- [x] Fase 3 aprobada por el usuario (2026-11-17).
- [x] Fase 4 (2026-11-17): lectores DT1/HD (+.GPS, topografía), RD3/RD7/RAD (+.COR), SEG-Y propio (lector y
      escritor; Δt en ps), ASCII (matriz o x-t-amplitud, con diálogo); filtros F-K, deconvolución (Wiener
      predictiva/espiga), atributos de Hilbert, corrección topográfica (tiempo o profundidad, cota de
      referencia); distancia por GPS; mapa del recorrido; exportación de datos procesados (SEG-Y/ASCII).
      220 pruebas. DT1/RD3/RD7 verificados contra GPRPy; SEG-Y solo contra la especificación (no hay
      archivos reales ni lector independiente). **Pendiente: visto bueno.**
- [x] Fase 4 aprobada por el usuario (2026-11-17).
- [x] Fase 5 (2026-11-17): rejillas 3D (local con zigzag/desplazamientos, o GPS en CTM12), cortes en
      tiempo/profundidad (|A| media, RMS, envolvente), vista 3D (GLVolumeItem), exportación PNG+.pgw y KMZ;
      empaquetado: `packaging/build_macos.sh`, spec PyInstaller, autoprueba `--autoprueba`, ícono,
      entitlements, DMG, apertura desde Finder, GitHub Actions (arm64 + x86_64). x86_64 compilado y
      autoprobado en este Mac; arm64 pendiente de ejecutar en Actions. **Pendiente: visto bueno.**

## Comandos
- Preferencias y plantillas de usuario: `SOFTRADAR_DATA_DIR=<carpeta>` las aísla en un .ini (las pruebas lo
  hacen siempre vía `tests/conftest.py`). Sin ella: preferencias del sistema y
  `~/Library/Application Support/SoftRadar/Plantillas`. Los scripts de verificación manual deben definirla.
- Pruebas: `QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q`
- Lint: `.venv/bin/ruff check src tests`
- App: `.venv/bin/python -m softradar`
- Agregar/actualizar dependencia: `pip install --only-binary=:all: X==versión` y fijarla a mano en `requirements*.txt`
  (y en `LICENSES/THIRD_PARTY.md`). Siempre ruedas binarias: nada se compila desde fuente.

## Notas técnicas
- Empaquetado: macOS mínimo = máximo de las etiquetas de las ruedas (`packaging/min_macos.py`). Hoy x86_64
  exige macOS 15 (pyproj 3.8.0); bajar el mínimo en Intel requeriría fijar un pyproj con rueda más antigua.
- El .app incluye el .py de `processing/migration.py` (module_collection_mode) para que Numba ubique su
  caché; `NUMBA_CACHE_DIR` apunta a la carpeta de datos del usuario. matplotlib: backends PDF/SVG como
  hiddenimports (los importa al guardar; PyInstaller no los ve). La autoprueba detectó ambos casos.
- Firma: la identidad del llavero es «Apple Development» (no sirve para distribuir). Sin Developer ID se
  firma ad-hoc; el LÉAME del DMG explica «Abrir igualmente» (macOS 15+) y `xattr -dr`.
- Cortes por GPS: las celdas sobre una traza toman el valor medido (en el borde de la envolvente convexa
  la triangulación de puntos casi colineales da ceros); griddata en coordenadas locales (precisión).
- pyqtgraph está en `imageAxisOrder=row-major`: las imágenes se pasan como (filas = y, columnas = x).
- SEG-Y en GPR: Δt del encabezado se interpreta en picosegundos (advertencia); el usuario lo corrige con
  el override `dt_ns` (Archivo → Encabezado), que también reescala `t0_ns`.
- Deconvolución: ventana de diseño Tukey 10 % (una Hann completa deforma la autocorrelación).
- `Radargram.datum_m`: cota de referencia tras la corrección topográfica; `records()` calcula la cota
  de los picks como datum − z.
- Numba: `__main__` fija `NUMBA_CACHE_DIR` en la carpeta de datos del usuario (el .app no es escribible).
  La primera migración Kirchhoff compila (~2 s); luego queda en caché.
- Pruebas: `tests/conftest.py` responde automáticamente los QMessageBox (un modal colgaría pytest).
  Los scripts manuales de verificación deben salir con `os._exit` o marcar el proyecto como guardado.
- DZT: `rh_tag` no se valida (el SIR 3000 de campo escribe 0x0700; solo advertencia en el registro y en
  Encabezado). Se rechaza por criterios físicos: bits ∈ {8,16,32}, 4 ≤ muestras ≤ 32768, canales ≤ 16,
  0 < rango ≤ 100 000 ns, al menos una traza completa; bytes sobrantes al final → advertencia.
- Datos de campo de referencia: `data/PEL_____045…062.DZT` (copia de «12. Planta peldar GPR/3. Radargramas»),
  SIR 3000, 400 MHz, 512 muestras × 16 bits, 56 ns, 50 trazas/m, marcas cada 100 trazas. Lectura idéntica a
  GPRPy (2026-11-17). `tests/test_real_data.py` los usa y se omite si no están.
- Tiempo cero «primer pico» = primer máximo local de la envolvente (en 2 períodos desde el arribo) que alcanza el
  40 % del máximo. Antes (argmax en 1 período) saltaba entre lóbulos; en PEL_045…062 ahora queda 1,3–1,6 ns tras
  el arribo. En una Ricker sintética elige el lóbulo lateral (44,6 %), no el central.
- Tiempo cero automático: antes de detectar se aplica un pasaaltos (media móvil de 1 período de la antena)
  con relleno por reflexión impar (2·x0 − x) en los bordes. Sin él, un «wow» fuerte disparaba el detector en la
  muestra 0; con relleno «nearest» quedaba un residuo de ~3–6 % en el borde. Ventanas más largas adelantan el
  arribo detectado (dispersan la ondícula); 1 período adelanta ~0,2 períodos frente a la traza cruda.
- PROJ 9.8.1 (pyproj 3.8.0) nombra EPSG:9377 como "MAGNA-SIRGAS 2018 / Origen-Nacional". Bogotá (−74,0817; 4,6097)
  → E 4 880 061,56 / N 2 067 458,02.
- Se usa `PySide6-Essentials` (no el metapaquete `PySide6`) para reducir el tamaño del .app; incluye QtOpenGL.
- `colorama` es dependencia de pyqtgraph (no eliminar de requirements.txt).
