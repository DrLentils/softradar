"""Manual de usuario en HTML (español técnico colombiano), generado en parte desde el código.

La ayuda de cada filtro sale de su ``StepDef`` (qué hace, cuándo usarlo y la tabla de
parámetros construida con los ``ParamSpec``), y la de plantillas de ``BUILTIN_TEMPLATES``:
así el manual no se desactualiza al cambiar un filtro. Sin Qt.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

from softradar import APP_NAME, __version__
from softradar.processing.base import all_steps
from softradar.processing.templates import BUILTIN_TEMPLATES

MOD = "⌘"  # en Windows/Linux: Ctrl

SHORTCUTS: tuple[tuple[str, str], ...] = (
    (f"{MOD}O", "Abrir radargrama"),
    (f"{MOD}E", "Exportar figura (PNG, TIFF o PDF)"),
    (f"{MOD}I", "Encabezado y parámetros de adquisición"),
    (f"{MOD}Z", "Deshacer el último cambio del flujo"),
    (f"⇧{MOD}Z", "Rehacer"),
    (f"{MOD}0", "Alternar entre datos originales y procesados"),
    (f"{MOD}R", "Restablecer el zoom"),
    (f"{MOD}L", "Procesamiento por lote"),
    ("F1", "Abrir este manual (en la sección del paso seleccionado)"),
    (f"{MOD}Q", "Salir"),
    ("Rueda del ratón", "Zoom sobre el radargrama (arrastrar = desplazar)"),
    ("Arrastrar un paso", "Cambiar el orden del flujo"),
)

CATEGORY_ORDER = ("Correcciones básicas", "Trazas y distancia", "Filtros de frecuencia", "Ganancias")


@dataclass(frozen=True)
class Section:
    anchor: str
    title: str
    html: str
    level: int = 1


def step_anchor(step_id: str) -> str:
    return f"paso-{step_id}"


def _p(*paras: str) -> str:
    return "".join(f"<p>{x}</p>" for x in paras)


def _table(header: tuple[str, ...], rows) -> str:
    th = "".join(f"<th align='left'>{escape(h)}</th>" for h in header)
    trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return (
        "<table cellspacing='0' cellpadding='4' border='1' style='border-collapse:collapse'>"
        f"<tr>{th}</tr>{trs}</table>"
    )


def _sections() -> list[Section]:
    s: list[Section] = []
    s.append(Section("inicio", "Inicio rápido", _p(
        f"<b>{APP_NAME}</b> procesa radargramas de georradar (GPR). El flujo de trabajo típico es:",
    ) + "<ol>"
        f"<li><b>Abrir</b> un archivo (.DZT de GSSI) con <i>Archivo → Abrir radargrama</i> ({MOD}O). "
        "Revise el encabezado (εr, frecuencia, trazas por metro) en <i>Archivo → Encabezado</i>.</li>"
        "<li><b>Cargar un flujo</b>: <i>Procesamiento → Plantillas</i> → «Básico recomendado» o la "
        "plantilla del tipo de estudio. Cada paso parte de valores sugeridos según la antena.</li>"
        "<li><b>Ajustar</b>: seleccione un paso y modifique sus parámetros; el radargrama se recalcula "
        "al instante. Compare con los datos originales con " + f"{MOD}0.</li>"
        "<li><b>Exportar</b> la figura para el informe (" + f"{MOD}E) o aplicar el mismo flujo a todo "
        "el levantamiento con <i>Procesamiento → Lote</i>.</li></ol>"
        + _p("Los datos originales nunca se modifican: el flujo es una receta que se aplica sobre ellos.")))

    s.append(Section("conceptos", "Conceptos básicos", _p(
        "<b>Tiempo doble de viaje (ns)</b>: tiempo que tarda el pulso en bajar hasta un reflector y "
        "volver a la antena. El eje vertical del radargrama está en este tiempo.",
        "<b>Velocidad (v) y constante dieléctrica (εr)</b>: la onda viaja a v = c/√εr, con c = 0,2998 "
        "m/ns. La profundidad es z = v·t/2. Un error del 10 % en v produce un error del 10 % en la "
        "profundidad: calibre v con hipérbolas o con un objeto de profundidad conocida.",
        "<b>Tiempo cero</b>: instante en que la onda sale de la superficie. Debe corregirse antes de "
        "medir profundidades; el equipo registra unos nanosegundos antes del arribo directo.",
        "<b>Frecuencia de la antena</b>: alta frecuencia (900 MHz – 2,6 GHz) da más resolución y menos "
        "penetración; baja frecuencia (100 – 270 MHz) penetra más con menos detalle. Muchos filtros "
        "sugieren sus parámetros a partir de ella (período T = 1000/f ns).",
        "<b>Resolución vertical</b> ≈ λ/4, con λ = v/f. Ejemplo: 400 MHz en suelo con v = 0,1 m/ns → "
        "λ = 0,25 m → se separan capas de unos 6 cm.",
        "<b>Marcas de usuario</b>: trazas señaladas en campo (botón de marca), normalmente a distancias "
        "conocidas. Se dibujan como líneas verticales punteadas M1, M2…",
    )))
    s.append(Section("permitividad", "Valores típicos de εr y velocidad", _table(
        ("Material", "εr", "v (m/ns)"),
        [
            ("Aire", "1", "0,30"), ("Hielo", "3 – 4", "0,15 – 0,17"), ("Arena seca", "3 – 5", "0,13 – 0,17"),
            ("Arena saturada", "20 – 30", "0,05 – 0,07"), ("Limo / arcilla seca", "5 – 20", "0,07 – 0,13"),
            ("Arcilla húmeda", "15 – 40", "0,05 – 0,08"), ("Concreto", "6 – 10", "0,09 – 0,12"),
            ("Asfalto", "3 – 6", "0,12 – 0,17"), ("Granito", "5 – 8", "0,11 – 0,13"),
            ("Caliza", "4 – 8", "0,11 – 0,15"), ("Agua dulce", "80", "0,033"),
        ],
    ) + _p("Valores orientativos: la humedad domina la velocidad. Mida en sitio siempre que pueda."),
        level=2))

    s.append(Section("interfaz", "La ventana principal", _p(
        "<b>Panel izquierdo</b>: arriba el <i>flujo de procesamiento</i> (pasos en orden de aplicación; "
        "la casilla activa o desactiva un paso sin borrarlo) y abajo los <i>parámetros</i> del paso "
        "seleccionado con su ayuda. Cada campo tiene una descripción emergente con su unidad y rango típico.",
        "<b>Radargrama</b>: rueda del ratón para zoom, arrastrar para desplazar, " + f"{MOD}R para "
        "restablecer. El eje derecho muestra la profundidad calculada con la velocidad del encabezado.",
        "<b>Espectro</b>: amplitud media por frecuencia, original (gris) y procesado (azul). Las líneas "
        "rojas marcan los cortes del pasabanda y la verde la frecuencia nominal de la antena.",
        "<b>Barra de estado</b>: posición del cursor (distancia, tiempo, profundidad, traza, amplitud) "
        "y tiempo de cálculo del flujo.",
    )))

    s.append(Section("flujo", "Flujo de procesamiento", _p(
        "El flujo es <b>no destructivo</b>: los datos del archivo no se alteran y cada cambio recalcula "
        "solo desde el paso modificado (los anteriores quedan en caché), por lo que el ajuste es inmediato.",
        "<b>Agregar</b> con el botón «Agregar paso» o el menú Procesamiento (se inserta debajo del "
        "seleccionado). <b>Reordenar</b> arrastrando o con ▲ ▼. <b>Desactivar</b> con la casilla para ver "
        "el efecto de un paso.",
        f"<b>Deshacer / rehacer</b> ({MOD}Z / ⇧{MOD}Z): cubre agregar, quitar, mover, activar y cambiar "
        "parámetros. Los cambios seguidos del mismo paso (por ejemplo, subir un valor varias veces) se "
        "agrupan en una sola acción. El historial está en <i>Edición → Historial</i>.",
        "<b>Orden recomendado</b>: tiempo cero → recorte/distancia → dewow → remoción de fondo → "
        "pasabanda → apilamiento → ganancia. Las ganancias van al final: amplifican todo lo que haya, "
        "incluido el ruido que los pasos anteriores deberían haber quitado.",
    )))

    s.append(Section("filtros", "Filtros y pasos", _p(
        "Cada paso indica qué hace, cuándo usarlo y sus parámetros (unidad, valor típico y rango "
        "permitido). «Valores sugeridos» restablece los parámetros recomendados para el archivo abierto.")))
    steps = all_steps()
    cats = sorted({st.category for st in steps},
                  key=lambda c: CATEGORY_ORDER.index(c) if c in CATEGORY_ORDER else 99)
    for cat in cats:
        s.append(Section(f"cat-{cat.lower().replace(' ', '-')}", cat, "", level=2))
        for st in (x for x in steps if x.category == cat):
            s.append(Section(step_anchor(st.id), st.name, st.help_html().replace(
                f"<h3>{escape(st.name)}</h3>", ""), level=3))

    tpl_rows = [(f"<b>{escape(t.name)}</b>", escape(t.description),
                 " → ".join(escape(_step_name(sid)) for sid, _ in t.steps)) for t in BUILTIN_TEMPLATES]
    s.append(Section("plantillas", "Plantillas de flujo", _p(
        "<b>De fábrica</b>: flujos de partida por tipo de estudio. Al cargarlas, cada paso toma los "
        "valores sugeridos para la antena y el rango del archivo abierto.",
    ) + _table(("Plantilla", "Para qué", "Pasos"), tpl_rows) + _p(
        "<b>De usuario</b>: <i>Procesamiento → Plantillas → Guardar flujo como plantilla…</i> guarda el "
        "flujo actual con todos sus parámetros (archivo .srflow, texto JSON). Aparecen en el mismo menú "
        "y pueden compartirse con otros usuarios (<i>Importar plantilla…</i>). Al cargar una plantilla "
        "se reemplaza el flujo actual (se puede deshacer).",
    )))

    s.append(Section("lote", "Procesamiento por lote", _p(
        f"<i>Procesamiento → Lote…</i> ({MOD}L) aplica el flujo actual (o una plantilla) a varios "
        "archivos y exporta una figura por canal con la misma presentación (paleta, recorte, modo de "
        "vista) y tamaño elegidos.",
        "En la carpeta de salida quedan, además de las figuras, un <b>registro CSV</b> (separado por «;», "
        "se abre directamente en Excel) con el estado de cada archivo, y una <b>copia del flujo</b> "
        "aplicado (.srflow) para documentar el procesamiento. Un archivo dañado no detiene el lote: "
        "queda marcado como FALLÓ en el registro.",
        "Use el lote con perfiles del mismo levantamiento (misma antena y configuración): los "
        "parámetros del flujo se aplican tal cual a todos los archivos. Por ejemplo, un tiempo cero "
        "manual o un recorte en distancia valen igual para todos.",
    )))

    s.append(Section("visualizacion", "Visualización", _p(
        "<b>Paleta</b>: gris para informes; las divergentes (sísmica, rojo-azul) distinguen la polaridad.",
        "<b>Recorte (clip)</b>: percentil de amplitud que satura el color. Valores menores aumentan el "
        "contraste (típico 98 – 99,5 %). <b>Contraste</b> multiplica la escala. Ninguno modifica los datos.",
        "<b>Modo de vista</b>: <i>Imagen</i> (densidad variable), <i>Trazas (wiggle)</i> (cada traza "
        "como curva, con el semiciclo positivo relleno) o <i>Imagen + trazas</i>. El wiggle permite "
        "leer formas de onda y polaridad; con muchas trazas visibles se dibuja una de cada k (al hacer "
        "zoom aparecen todas).",
    )))

    s.append(Section("exportar", "Exportación de figuras", _p(
        "PNG (informes y presentaciones), TIFF con compresión LZW (edición e impresión) y PDF "
        "(vectorial: ejes y textos nítidos a cualquier escala). La resolución indicada (150, 300 o 600 dpi) "
        "queda registrada en el archivo.",
        "La figura incluye ejes de distancia, tiempo y profundidad (con la velocidad usada), barra de "
        "color, barra de escala, nombre del archivo, antena, fecha de adquisición y el flujo aplicado "
        "con sus parámetros, para que el procesamiento sea reproducible.",
    )))

    s.append(Section("formatos", "Formatos de archivo", _p(
        "<b>GSSI .DZT</b> (SIR 3000, SIR 4000, StructureScan y compatibles), de 8, 16 o 32 bits y "
        "multicanal. Si existe un .DZG con el mismo nombre se leen las posiciones GPS.",
        "Si el encabezado tiene valores no estándar pero los datos son coherentes, el archivo se abre y "
        "se informa una <b>advertencia</b> (barra de estado y <i>Archivo → Encabezado</i>). Solo se "
        "rechazan archivos con valores físicamente imposibles (bits por muestra, número de muestras, "
        "rango de tiempo) o sin ninguna traza completa.",
        "<b>.srflow</b>: plantilla de flujo (JSON legible).",
    )))

    s.append(Section("atajos", "Atajos de teclado", _table(
        ("Atajo", "Acción"), [(escape(k), escape(v)) for k, v in SHORTCUTS]) + _p(
        f"En Windows y Linux, {MOD} es Ctrl.")))

    s.append(Section("problemas", "Solución de problemas", _table(("Síntoma", "Causa probable y solución"), [
        ("El radargrama se ve gris uniforme", "Falta ganancia o el recorte es muy alto: agregue una "
         "ganancia SEC o AGC, o baje el recorte a 98 %."),
        ("Bandas horizontales que tapan todo", "Ruido coherente de la antena: agregue «Remoción de fondo»."),
        ("Las hipérbolas desaparecieron", "La remoción de fondo con ventana estrecha o un apilamiento "
         "grande las borró: amplíe la ventana o reduzca N."),
        ("Profundidades incorrectas", "Velocidad mal definida (Archivo → Encabezado) o tiempo cero sin "
         "corregir."),
        ("«La normalización por marcas requiere al menos 2 marcas»", "El perfil no tiene marcas de "
         "usuario: use el modo «Paso constante» o defina trazas por metro en el encabezado."),
        ("Advertencia «Etiqueta de encabezado no estándar»", "Algunos equipos (p. ej. SIR 3000) escriben "
         "una etiqueta distinta; los datos se leen correctamente."),
        ("El procesamiento tarda", "Desactive pasos costosos mientras ajusta los demás; el cálculo se "
         "hace en segundo plano y no bloquea la ventana."),
    ])))

    s.append(Section("glosario", "Glosario", _table(("Término", "Definición"), [
        ("A-scan / traza", "Registro de amplitud contra tiempo en una posición."),
        ("B-scan / radargrama", "Sucesión de trazas a lo largo de un perfil."),
        ("AGC", "Control automático de ganancia: normaliza la amplitud en ventanas móviles."),
        ("SEC", "Ganancia exponencial que compensa la dispersión esférica y la atenuación."),
        ("Dewow", "Eliminación de la deriva de baja frecuencia («wow») de cada traza."),
        ("Apilamiento (stack)", "Promedio de trazas vecinas para reducir el ruido aleatorio."),
        ("Wiggle", "Presentación de cada traza como curva de amplitud."),
        ("Onda directa", "Señal que viaja de la antena emisora a la receptora por aire y superficie."),
        ("εr", "Constante dieléctrica relativa (permitividad relativa) del medio."),
    ])))

    s.append(Section("acerca", f"Acerca de {APP_NAME}", _p(
        f"{APP_NAME} {__version__}. Construido con PySide6 (Qt, LGPLv3), pyqtgraph, NumPy, SciPy y "
        "Matplotlib. Licencias de terceros: LICENSES/THIRD_PARTY.md.")))
    return s


def _step_name(step_id: str) -> str:
    for st in all_steps():
        if st.id == step_id:
            return st.name
    return step_id


def sections() -> list[Section]:
    return _sections()


def manual_html(secs: list[Section] | None = None) -> str:
    secs = secs if secs is not None else _sections()
    body = []
    for sec in secs:
        tag = {1: "h2", 2: "h3", 3: "h4"}[sec.level]
        body.append(f"<a name='{sec.anchor}'></a><{tag}>{escape(sec.title)}</{tag}>{sec.html}")
    return (
        "<html><head><meta charset='utf-8'><style>"
        "body{font-family:-apple-system,'Helvetica Neue',Arial,sans-serif;font-size:13px;line-height:1.45}"
        "h2{margin-top:22px;border-bottom:1px solid #bbb} h3{margin-top:16px} h4{margin-top:14px}"
        "td,th{vertical-align:top}"
        f"</style><title>Manual de {APP_NAME}</title></head><body>"
        f"<h1>Manual de {APP_NAME} {__version__}</h1>" + "".join(body) + "</body></html>"
    )
