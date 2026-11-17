"""Plantillas de flujo: de fábrica (por tipo de estudio) y de usuario (archivos .srflow, JSON).

Las plantillas de fábrica guardan solo los parámetros que difieren de los sugeridos: al
aplicarlas, cada paso parte de ``StepDef.defaults(rg)`` (que se adapta a la antena y al rango
del archivo abierto) y luego se aplican esos ajustes. Las de usuario guardan todos los
parámetros tal como se afinaron.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Any

from softradar.core.model import Radargram
from softradar.processing.base import get_step
from softradar.processing.flow import Flow, StepConfig

FLOW_FORMAT = "softradar-flow"
FLOW_EXT = ".srflow"


class TemplateError(ValueError):
    pass


@dataclass(frozen=True)
class Template:
    name: str
    description: str
    steps: tuple[tuple[str, dict[str, Any]], ...]  # (id del paso, ajustes sobre lo sugerido)
    use_suggest: bool = True
    path: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def instantiate(self, rg: Radargram | None) -> Flow:
        steps = []
        for step_id, overrides in self.steps:
            step = get_step(step_id)
            params = step.defaults(rg) if self.use_suggest else step.defaults(None)
            params.update(overrides)
            steps.append(StepConfig(step_id, step.validate(params)))
        return Flow(steps)


BUILTIN_TEMPLATES: tuple[Template, ...] = (
    Template(
        "Básico recomendado",
        "Tiempo cero → dewow → remoción de fondo → pasabanda → ganancia SEC. Punto de partida "
        "general para cualquier antena.",
        (("time_zero", {}), ("dewow", {}), ("background", {}), ("bandpass", {}), ("gain_sec", {})),
    ),
    Template(
        "Redes y tuberías (objetos puntuales)",
        "Resalta hipérbolas: remoción de fondo global para borrar el bandeo horizontal y "
        "ganancia AGC corta para equilibrar reflectores débiles y fuertes.",
        (
            ("time_zero", {}),
            ("dewow", {}),
            ("background", {"mode": "global_mean"}),
            ("bandpass", {}),
            ("gain_agc", {}),
        ),
    ),
    Template(
        "Estratigrafía y capas",
        "Conserva reflectores horizontales continuos: sin remoción de fondo global (solo ventana "
        "amplia), apilamiento suave contra el ruido y ganancia SEC que respeta amplitudes relativas.",
        (
            ("time_zero", {}),
            ("dewow", {}),
            ("background", {"mode": "window", "n_traces": 501}),
            ("bandpass", {}),
            ("stack", {"mode": "running", "n_traces": 3}),
            ("gain_sec", {}),
        ),
    ),
    Template(
        "Concreto y estructuras (alta frecuencia)",
        "Para antenas de 900 MHz a 2,6 GHz sobre losas, muros y vigas: localización de "
        "varillas y ductos con remoción de fondo y AGC.",
        (
            ("time_zero", {"mode": "auto_peak"}),
            ("dewow", {}),
            ("background", {"mode": "global_median"}),
            ("bandpass", {}),
            ("gain_agc", {}),
        ),
    ),
    Template(
        "Adquisición por tiempo con marcas",
        "Perfiles levantados sin rueda odométrica: normaliza la distancia con las marcas de "
        "usuario y luego aplica el flujo básico.",
        (
            ("time_zero", {}),
            ("distance", {"mode": "marks"}),
            ("dewow", {}),
            ("background", {}),
            ("bandpass", {}),
            ("gain_sec", {}),
        ),
    ),
)


def builtin_template(name: str) -> Template:
    for t in BUILTIN_TEMPLATES:
        if t.name == name:
            return t
    raise KeyError(name)


# ----------------------------------------------------------------------------------- archivos

def flow_to_json(flow: Flow, name: str = "", description: str = "") -> str:
    from softradar import __version__

    doc = {
        "format": FLOW_FORMAT,
        "version": 1,
        "name": name,
        "description": description,
        "created": _dt.datetime.now().isoformat(timespec="seconds"),
        "app_version": __version__,
        "steps": flow.to_dict()["steps"],
    }
    return json.dumps(doc, ensure_ascii=False, indent=2)


def save_flow(path: str | os.PathLike, flow: Flow, name: str = "", description: str = "") -> None:
    tmp = os.fspath(path) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(flow_to_json(flow, name, description))
    os.replace(tmp, path)  # escritura atómica


def parse_flow(text: str, source: str = "") -> Template:
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as exc:
        raise TemplateError(f"El archivo no es JSON válido: {exc}") from exc
    if not isinstance(doc, dict) or doc.get("format") != FLOW_FORMAT:
        raise TemplateError("No es una plantilla de flujo de SoftRadar (falta «format: softradar-flow»).")
    if int(doc.get("version", 0)) > 1:
        raise TemplateError("La plantilla fue creada con una versión más reciente de SoftRadar.")
    steps = []
    for i, s in enumerate(doc.get("steps", []), start=1):
        sid = s.get("step")
        try:
            step = get_step(sid)
        except KeyError:
            raise TemplateError(f"Paso {i}: tipo de filtro desconocido «{sid}».") from None
        try:
            params = step.validate({**step.defaults(None), **s.get("params", {})})
        except (TypeError, ValueError) as exc:
            raise TemplateError(f"Paso {i} ({step.name}): {exc}") from exc
        steps.append((sid, params, bool(s.get("enabled", True))))
    name = doc.get("name") or os.path.splitext(os.path.basename(source))[0]
    return Template(
        name, doc.get("description", ""), tuple((sid, p) for sid, p, _ in steps),
        use_suggest=False, path=source, extra={"enabled": [e for _, _, e in steps]},
    )


def load_flow(path: str | os.PathLike) -> Template:
    with open(path, encoding="utf-8") as f:
        return parse_flow(f.read(), os.fspath(path))


def template_flow(tpl: Template, rg: Radargram | None) -> Flow:
    """Flujo listo para usar (respeta pasos desactivados de las plantillas de usuario)."""
    flow = tpl.instantiate(rg)
    for s, en in zip(flow.steps, tpl.extra.get("enabled", []), strict=False):
        s.enabled = en
    return flow


# ------------------------------------------------------------------------ plantillas de usuario

def user_data_dir() -> str:
    env = os.environ.get("SOFTRADAR_DATA_DIR")
    if env:
        return env
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/SoftRadar")
    if sys.platform.startswith("win"):
        return os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "SoftRadar")
    return os.path.expanduser("~/.local/share/softradar")


def user_templates_dir() -> str:
    d = os.path.join(user_data_dir(), "Plantillas")
    os.makedirs(d, exist_ok=True)
    return d


def safe_filename(name: str) -> str:
    s = re.sub(r"[^\w\-. áéíóúñÁÉÍÓÚÑ]", "_", name).strip(" .")
    return s or "plantilla"


def list_user_templates() -> list[Template]:
    out = []
    d = user_templates_dir()
    for fn in sorted(os.listdir(d)):
        if fn.lower().endswith(FLOW_EXT):
            try:
                out.append(load_flow(os.path.join(d, fn)))
            except (OSError, TemplateError):
                continue  # archivos dañados no impiden listar los demás
    return out
