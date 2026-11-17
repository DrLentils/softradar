"""Especificación declarativa de parámetros.

Un ``ParamSpec`` es la fuente única para: el formulario de la interfaz, el tooltip de cada campo,
la ayuda en español y la validación de valores (plantillas, lote).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

ParamKind = Literal["float", "int", "bool", "choice", "points"]


@dataclass(frozen=True)
class ParamSpec:
    name: str                 # identificador interno (inglés, con unidad: window_ns)
    label: str                # etiqueta visible (español)
    kind: ParamKind
    default: Any
    unit: str = ""            # ns, MHz, m/ns, dB/m, trazas, m, %...
    minimum: float | None = None
    maximum: float | None = None
    step: float = 1.0
    decimals: int = 2
    typical: str = ""         # rango típico, texto libre en español
    tooltip: str = ""         # explicación corta del campo
    choices: tuple[tuple[str, str], ...] = field(default_factory=tuple)  # (valor, etiqueta)
    visible_if: tuple[str, tuple[Any, ...]] | None = None  # (param, valores) que lo activan
    # Solo para kind="points": editor ("curve" = curva de ganancia, "table" = tabla), títulos de
    # columna, decimales por columna y número mínimo de filas.
    editor: str = "curve"
    columns: tuple[str, str] = ("Tiempo (ns)", "Ganancia (dB)")
    point_decimals: tuple[int, int] = (1, 1)
    min_points: int = 2

    def validate(self, value: Any) -> Any:
        """Convierte y limita el valor al rango permitido."""
        if self.kind == "float":
            v = float(value)
        elif self.kind == "int":
            v = int(round(float(value)))
        elif self.kind == "bool":
            return bool(value)
        elif self.kind == "choice":
            allowed = [c[0] for c in self.choices]
            if value not in allowed:
                raise ValueError(f"{self.label}: valor «{value}» no permitido ({allowed})")
            return value
        elif self.kind == "points":
            pts = sorted((float(t), float(g)) for t, g in value)
            if len(pts) < self.min_points:
                raise ValueError(f"{self.label}: se requieren al menos {self.min_points} filas")
            return [list(p) for p in pts]
        else:  # pragma: no cover
            raise ValueError(self.kind)
        if self.minimum is not None:
            v = max(v, type(v)(self.minimum))
        if self.maximum is not None:
            v = min(v, type(v)(self.maximum))
        return v

    def is_active(self, params: dict[str, Any]) -> bool:
        if self.visible_if is None:
            return True
        key, values = self.visible_if
        return params.get(key) in values
