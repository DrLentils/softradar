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
    (f"{MOD}G", "Rejilla 3D y cortes en tiempo"),
    (f"{MOD}S", "Guardar proyecto (.srproj)"),
    (f"⇧{MOD}S", "Guardar proyecto como…"),
    ("V / Esc", "Herramienta Navegar (zoom y desplazamiento)"),
    ("P", "Herramienta Picking (clic agrega, clic derecho borra)"),
    ("H", "Herramienta Hipérbola (velocidad, εr, profundidad)"),
    ("F1", "Abrir este manual (en la sección del paso seleccionado)"),
    (f"{MOD}Q", "Salir"),
    ("Rueda del ratón", "Zoom sobre el radargrama (arrastrar = desplazar)"),
    ("Arrastrar un paso", "Cambiar el orden del flujo"),
)

CATEGORY_ORDER = ("Correcciones básicas", "Trazas y distancia", "Filtros de frecuencia", "Ganancias",
                  "Migración")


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

    s.append(Section("hiperbolas", "Hipérbolas: velocidad, εr y profundidad", _p(
        "Un objeto pequeño (tubería, varilla, piedra) produce una hipérbola: su forma depende solo de la "
        "velocidad del medio por encima del objeto. Ajustarla da la <b>velocidad</b>, la <b>constante "
        "dieléctrica</b> (εr = (c/v)²) y la <b>profundidad</b> al techo del objeto (z = v·t0/2).",
        "Active la herramienta <b>Hipérbola (H)</b>. En <i>Ajuste por puntos</i> marque 3 o más puntos "
        "sobre ambas ramas (el clic se ajusta al pico de amplitud; clic derecho quita el punto más "
        "cercano): la curva se ajusta por mínimos cuadrados y se informa el error RMS. En <i>Ápice y "
        "velocidad</i> haga clic en el ápice y cambie la velocidad o εr hasta que la curva calce.",
        "Para tuberías indique el <b>radio</b>: suponer un reflector puntual sobrestima la velocidad "
        "(unos 3 % para un tubo de 10 cm de diámetro a 0,6 m). Guarde cada medición; la tabla muestra "
        "la <b>velocidad media ponderada</b> (las de menor error pesan más) y su dispersión.",
        "<b>Usar esta velocidad</b> la aplica al radargrama: eje de profundidad, profundidad de los picks "
        "y valor sugerido de migración y conversión a profundidad. Corrija antes el tiempo cero: si no, "
        "las profundidades quedan desplazadas.",
    )))
    s.append(Section("picking", "Picking e interpretación", _p(
        "La interpretación se organiza en <b>capas</b>: de <i>objetos puntuales</i> (tuberías, anomalías) "
        "o de <i>horizontes</i> (techo de una capa, nivel freático, losa), cada una con su color. Con la "
        "herramienta <b>Picking (P)</b>, clic izquierdo agrega un pick a la capa seleccionada y clic "
        "derecho borra el más cercano. Todo se puede deshacer.",
        "El clic se ajusta al extremo de amplitud más cercano (± medio período de la antena) para que los "
        "picks sean reproducibles; elija pico positivo, negativo, |amplitud| o sin ajuste.",
        "Los picks se hacen sobre el <b>resultado del flujo</b> (no sobre «Original»). Su profundidad se "
        "calcula con la velocidad vigente: si después mide una velocidad mejor, las profundidades "
        "exportadas se actualizan. Si cambia el tiempo cero o la distancia en el flujo, los picks ya "
        "marcados no se mueven: haga la interpretación con el flujo definitivo.",
    )))
    s.append(Section("georref", "GPS y georreferenciación", _p(
        "Si junto al archivo de datos existe su archivo de posiciones (.DZG de GSSI, .GPS de pulseEKKO o .COR "
        "de MALÅ) cada traza toma su posición, interpolada entre las lecturas del GPS. <i>Ver → Mapa del "
        "recorrido</i> muestra el perfil en planta (CTM12) con las marcas y los picks.",
        "<b>Distancia desde el GPS</b>: en «Normalización de distancia», el modo «Por GPS» mide la distancia "
        "recorrida (suavizando el ruido del receptor y descartando las trazas tomadas sin avanzar) y "
        "remuestrea a paso constante. Útil cuando no hubo rueda odométrica.",
        "<b>Corrección topográfica</b>: usa la elevación del GPS (o la topografía del .DT1, o una tabla de "
        "nivelación) para llevar todas las trazas a una cota de referencia.",
        "Para perfiles sin GPS "
        "use <i>Archivo → Georreferenciar perfil…</i>: indique las coordenadas del inicio y del fin del "
        "perfil (levantado en línea recta) en CTM12, UTM o WGS84, y opcionalmente la elevación del "
        "terreno. El diálogo compara la longitud de la recta con la del perfil: una diferencia mayor "
        "al 5 % indica coordenadas erradas o distancia mal calibrada.",
    )))
    s.append(Section("coordenadas", "Exportación de la interpretación (CSV, KMZ, DXF)", _p(
        "<i>Archivo → Exportar interpretación</i> exporta los picks de las capas visibles y las hipérbolas "
        "guardadas, con distancia, tiempo, profundidad, amplitud y velocidad. Con coordenadas se agregan "
        "Este/Norte, elevación del terreno y <b>cota</b> (elevación − profundidad).",
    ) + _table(("Formato", "Sistema por defecto", "Notas"), [
        ("CSV", "CTM12 (EPSG:9377)", "Formato Excel Colombia («;» y coma decimal) o estándar para SIG; "
         "columnas WGS84 opcionales; recorrido del perfil opcional."),
        ("KMZ", "WGS84 (obligatorio en KML)", "Cada punto lleva como atributos sus coordenadas CTM12 o UTM, "
         "profundidad y cota. Los horizontes se dibujan como líneas."),
        ("DXF", "CTM12 (EPSG:9377)", "Planta: X/Y = Este/Norte, Z = cota (o −profundidad). Sección: "
         "X = distancia, Y = −profundidad (no requiere coordenadas). Una capa de AutoCAD por capa de picks."),
    ]) + _p(
        "<b>Origen Nacional CTM12</b> (MAGNA-SIRGAS, EPSG:9377) es el sistema oficial del IGAC "
        "(Resolución 471 de 2020). <b>UTM</b> se elige automáticamente según la longitud (Colombia: "
        "zonas 17 a 19 Norte).",
    )))
    s.append(Section("datos", "Exportación de datos procesados", _p(
        "<i>Archivo → Exportar datos procesados</i> guarda el resultado del flujo para otros programas: "
        "<b>SEG-Y</b> rev. 1 (IEEE float; Δt en picosegundos; coordenadas en segundos de arco si hay GPS o "
        "distancia del perfil si no) o <b>texto</b> (matriz con metadatos «# dt_ns = …» que SoftRadar vuelve "
        "a leer exactamente).",
    )))
    s.append(Section("proyectos", "Proyectos (.srproj)", _p(
        f"<i>Archivo → Guardar proyecto</i> ({MOD}S) guarda en un solo archivo el flujo, las correcciones "
        "de adquisición (velocidad, frecuencia, trazas por metro), la georreferenciación, la presentación, "
        "los picks y las hipérbolas. Nunca guarda datos procesados: al abrirlo se recalcula todo desde el "
        "original, que se identifica por su huella SHA-256.",
        "Con <i>Incluir los datos originales al guardar</i> (activado por defecto, hasta 200 MB) el proyecto "
        "lleva una copia del archivo de campo y su GPS: se puede enviar y abrir en otro equipo. Sin la "
        "copia, el original se busca en su ruta, junto al proyecto o donde usted indique; si cambió desde "
        "que se guardó el proyecto, se advierte.",
        "El título de la ventana muestra • cuando hay cambios sin guardar; al cerrar o abrir otro "
        "archivo se ofrece guardar.",
    )))

    s.append(Section("rejillas", "Rejillas 3D y cortes en tiempo", _p(
        f"<i>Procesamiento → Rejilla 3D y cortes en tiempo…</i> ({MOD}G) combina perfiles paralelos en un "
        "volumen y muestra <b>cortes horizontales</b> (time slices): mapas en planta de la energía reflejada "
        "en una ventana de tiempo o profundidad. Revelan la continuidad de tuberías, cimientos, cavidades o "
        "losas que en un perfil aislado son solo una hipérbola.",
        "<b>Rejilla local</b>: agregue los perfiles en orden (línea 1, 2, 3…), indique la separación entre "
        "líneas y si se recorrieron en <i>zigzag</i> (las líneas pares en sentido contrario se invierten). "
        "«Paso entre líneas» menor que la separación interpola entre perfiles. Para exportar con "
        "coordenadas, ubique la rejilla: inicio de la línea 1 en CTM12 y rumbo de las líneas.",
        "<b>GPS</b>: con posiciones por traza (cualquier geometría) los cortes se interpolan en CTM12; las "
        "celdas más lejanas que la «distancia máxima» de toda traza quedan sin dato (transparentes).",
        "Cada perfil se procesa con el flujo actual (o una plantilla). El corte resume la ventana "
        "«centro ± espesor/2» con la amplitud absoluta media, la RMS o la envolvente. Elija un espesor de "
        "uno a dos períodos de la antena.",
        "<b>Exportar</b>: PNG del corte (con archivo de mundo .pgw en CTM12 si la rejilla está ubicada, "
        "para abrirlo en un SIG o AutoCAD), todos los cortes como serie de PNG, o un KMZ con los cortes "
        "superpuestos en Google Earth. La pestaña <i>Vista 3D</i> muestra el volumen con transparencia "
        "(requiere OpenGL).",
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

    s.append(Section("formatos", "Formatos de archivo", _table(("Equipo / formato", "Archivos", "GPS"), [
        ("GSSI (SIR 3000, SIR 4000, StructureScan)", ".DZT (8, 16 o 32 bits, multicanal)", ".DZG"),
        ("Sensors & Software (pulseEKKO, Noggin)", ".DT1 + .HD (puede abrir cualquiera de los dos)",
         ".GPS; topografía del .DT1"),
        ("MALÅ (ProEx, RAMAC, GX)", ".RD3 (16 bits) o .RD7 (32 bits) + .RAD", ".COR"),
        ("SEG-Y (exportación de otros programas)", ".SGY / .SEGY (IBM, IEEE, enteros; big o little-endian)",
         "Coordenadas del encabezado de traza"),
        ("Texto", ".TXT, .ASC, .DAT, .CSV (matriz o distancia-tiempo-amplitud)", "—"),
    ]) + _p(
        "<b>SEG-Y en GPR</b>: el campo de intervalo de muestreo está en µs en el estándar, insuficiente para "
        "GPR; por convención se interpreta en <b>picosegundos</b> (se advierte en el encabezado). Si el "
        "radargrama queda estirado o comprimido, corrija el intervalo en <i>Archivo → Encabezado</i>.",
        "<b>Texto</b>: al abrirlo se muestra una vista previa para indicar la organización (muestras en filas "
        "o en columnas, o tres columnas distancia-tiempo-amplitud), el intervalo de muestreo y la distancia "
        "entre trazas. Admite «;», tabulación, «,» o espacios y coma decimal. Las opciones se guardan en el "
        "proyecto.",
        "Si el encabezado tiene valores no estándar pero los datos son coherentes, el archivo se abre y "
        "se informa una <b>advertencia</b> (barra de estado y <i>Archivo → Encabezado</i>). Solo se "
        "rechazan archivos con valores físicamente imposibles (bits por muestra, número de muestras, "
        "rango de tiempo) o sin ninguna traza completa.",
        "<b>.srflow</b>: plantilla de flujo (JSON legible). <b>.srproj</b>: proyecto (zip con manifest JSON "
        "y, opcionalmente, los datos originales).",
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
        ("Las hipérbolas no colapsan al migrar", "Velocidad incorrecta: «sonrisas» = velocidad baja; cruces "
         "en X = velocidad alta. Mídala con la herramienta Hipérbola. La distancia debe estar calibrada y con "
         "espaciamiento constante (Normalización de distancia)."),
        ("«… trabaja en tiempo: colóquelo antes de Conversión a profundidad»", "La conversión a profundidad "
         "debe ser el último paso (solo admite después apilamiento o distancia)."),
        ("El KMZ o el DXF en planta no están disponibles", "El perfil no tiene coordenadas: cargue el .DZG "
         "o use Archivo → Georreferenciar perfil."),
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
        ("Migración", "Proceso que colapsa las hipérbolas de difracción en su ápice y ubica los reflectores "
         "inclinados en su posición real."),
        ("Cota", "Elevación de un punto: elevación del terreno menos la profundidad."),
        ("F-K", "Dominio frecuencia–número de onda: cada pendiente del radargrama es una recta por el origen."),
        ("Deconvolución", "Filtro que intenta deshacer el efecto de la ondícula (resolución) o de las "
         "reverberaciones (predictiva)."),
        ("Corte en tiempo (time slice)", "Mapa en planta de la amplitud en una ventana de tiempo o "
         "profundidad, construido a partir de perfiles paralelos."),
        ("Envolvente", "Amplitud instantánea de la traza analítica (Hilbert): energía sin oscilación."),
        ("CTM12", "Origen Nacional, proyección cartográfica única de Colombia (MAGNA-SIRGAS, EPSG:9377)."),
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
