"""Definición de pasos de procesamiento y registro global.

Cada paso (``StepDef``) agrupa: la función pura que transforma el radargrama, la especificación
de sus parámetros y los textos de ayuda en español (qué hace / cuándo usarlo).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from html import escape
from typing import Any

from softradar.core.fmt import fmt_num
from softradar.core.model import Radargram
from softradar.core.params import ParamSpec

StepFunc = Callable[[Radargram, dict[str, Any]], Radargram]
SuggestFunc = Callable[[Radargram], dict[str, Any]]


@dataclass(frozen=True)
class StepDef:
    id: str
    name: str                 # nombre visible (español)
    category: str             # agrupación en el menú
    what: str                 # qué hace (2-3 líneas)
    when: str                 # cuándo usarlo
    params: tuple[ParamSpec, ...]
    func: StepFunc
    suggest: SuggestFunc | None = None  # valores iniciales según los datos (p. ej. frecuencia de antena)
    notes: str = ""
    extra: dict[str, Any] = field(default_factory=dict)
    depth_ok: bool = False    # True si también funciona sobre radargramas en profundidad

    def spec(self, name: str) -> ParamSpec:
        for p in self.params:
            if p.name == name:
                return p
        raise KeyError(name)

    def defaults(self, rg: Radargram | None = None) -> dict[str, Any]:
        d = {p.name: p.default for p in self.params}
        if rg is not None and self.suggest is not None:
            d.update(self.suggest(rg))
        return self.validate(d)

    def validate(self, params: dict[str, Any]) -> dict[str, Any]:
        out = {}
        for p in self.params:
            out[p.name] = p.validate(params.get(p.name, p.default))
        return out

    def apply(self, rg: Radargram, params: dict[str, Any]) -> Radargram:
        if rg.is_depth and not self.depth_ok:
            raise ValueError(
                f"«{self.name}» trabaja en tiempo: colóquelo antes de «Conversión a profundidad»."
            )
        return self.func(rg, self.validate(params))

    def describe(self, params: dict[str, Any]) -> str:
        """Resumen de una línea para informes: «Dewow (ventana 2,50 ns)»."""
        parts = []
        for p in self.params:
            if not p.is_active(params):
                continue
            v = params.get(p.name, p.default)
            if p.kind == "float":
                s = f"{fmt_num(v, p.decimals)} {p.unit}".strip()
            elif p.kind == "int":
                s = f"{v} {p.unit}".strip()
            elif p.kind == "bool":
                s = "sí" if v else "no"
            elif p.kind == "choice":
                s = dict(p.choices).get(v, str(v))
            else:
                u = [x.strip() for x in p.unit.split(",")] + ["", ""]
                d0, d1 = p.point_decimals
                s = "; ".join(f"{fmt_num(a, d0)} {u[0]}→{fmt_num(b, d1)} {u[1]}".replace("  ", " ")
                              for a, b in v)
            parts.append(f"{p.label.lower()} {s}")
        return f"{self.name} ({', '.join(parts)})" if parts else self.name

    def help_html(self) -> str:
        rows = []
        for p in self.params:
            rng = ""
            if p.minimum is not None and p.maximum is not None and p.kind in ("float", "int"):
                rng = f"{fmt_num(p.minimum, p.decimals if p.kind == 'float' else 0)} – " \
                      f"{fmt_num(p.maximum, p.decimals if p.kind == 'float' else 0)}"
            rows.append(
                "<tr>"
                f"<td><b>{escape(p.label)}</b></td>"
                f"<td>{escape(p.unit) or '—'}</td>"
                f"<td>{escape(p.typical) or '—'}</td>"
                f"<td>{escape(p.tooltip)}{'<br><i>Permitido: ' + rng + '</i>' if rng else ''}</td>"
                "</tr>"
            )
        notes = f"<p><i>{escape(self.notes)}</i></p>" if self.notes else ""
        return (
            f"<h3>{escape(self.name)}</h3>"
            f"<p><b>Qué hace:</b> {escape(self.what)}</p>"
            f"<p><b>Cuándo usarlo:</b> {escape(self.when)}</p>"
            + (
                "<table cellspacing='0' cellpadding='3' border='1' style='border-collapse:collapse'>"
                "<tr><th>Parámetro</th><th>Unidad</th><th>Típico</th><th>Descripción</th></tr>"
                + "".join(rows)
                + "</table>"
                if rows
                else ""
            )
            + notes
        )


REGISTRY: dict[str, StepDef] = {}


def register(step: StepDef) -> StepDef:
    if step.id in REGISTRY:
        raise ValueError(f"Paso duplicado: {step.id}")
    REGISTRY[step.id] = step
    return step


def get_step(step_id: str) -> StepDef:
    _ensure_loaded()
    return REGISTRY[step_id]


# Orden recomendado de aplicación (menús y manual); los pasos no listados van al final.
STEP_ORDER = (
    "time_zero", "profile_edit", "distance", "dewow", "background", "topo_correction",
    "bandpass", "fk_filter", "deconvolution", "stack",
    "gain_sec", "gain_agc", "gain_linear", "gain_power", "gain_points",
    "migration_kirchhoff", "migration_stolt", "depth_conversion", "hilbert",
)


def all_steps() -> list[StepDef]:
    _ensure_loaded()
    rank = {sid: i for i, sid in enumerate(STEP_ORDER)}
    return sorted(REGISTRY.values(), key=lambda s: rank.get(s.id, len(rank)))


def _ensure_loaded() -> None:
    # Importar los módulos registra sus pasos.
    from softradar.processing import (  # noqa: F401
        background,
        bandpass,
        decon,
        depth,
        dewow,
        distance,
        fk,
        gain,
        hilbert,
        migration,
        stack,
        timezero,
        topo,
    )
