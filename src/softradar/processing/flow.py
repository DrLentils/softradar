"""Flujo de procesamiento: lista ordenada de pasos con caché de resultados intermedios.

``Flow`` es datos puros (serializable a JSON). ``FlowRunner`` ejecuta un flujo sobre un radargrama
y reutiliza los resultados del prefijo que no cambió: editar el paso k solo recalcula desde k.
"""

from __future__ import annotations

import json
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any

from softradar.core.model import Radargram
from softradar.processing.base import get_step


@dataclass
class StepConfig:
    step_id: str
    params: dict[str, Any]
    enabled: bool = True
    uid: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    def key(self) -> str:
        return json.dumps([self.step_id, self.params, self.enabled], sort_keys=True)

    def to_dict(self) -> dict[str, Any]:
        return {"step": self.step_id, "params": self.params, "enabled": self.enabled}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> StepConfig:
        step = get_step(d["step"])
        return cls(d["step"], step.validate(d.get("params", {})), bool(d.get("enabled", True)))


@dataclass
class Flow:
    steps: list[StepConfig] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"version": 1, "steps": [s.to_dict() for s in self.steps]}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Flow:
        return cls([StepConfig.from_dict(s) for s in d.get("steps", [])])

    def describe(self) -> list[str]:
        """Una línea por paso activo, para informes."""
        return [get_step(s.step_id).describe(s.params) for s in self.steps if s.enabled]


class Cancelled(Exception):
    pass


class FlowRunner:
    """Ejecuta flujos con caché por prefijo. No es reentrante: un trabajo a la vez."""

    def __init__(self) -> None:
        self._source_id: int | None = None
        self._cache: list[tuple[str, Radargram]] = []  # (clave acumulada, resultado tras el paso)
        self._lock = threading.Lock()

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()
            self._source_id = None

    def run(
        self,
        source: Radargram,
        flow: Flow,
        upto: int | None = None,
        cancel: threading.Event | None = None,
    ) -> Radargram:
        """Aplica los pasos [0, upto) (todos si upto es None)."""
        with self._lock:
            if self._source_id != id(source):
                self._cache.clear()
                self._source_id = id(source)
            steps = flow.steps if upto is None else flow.steps[:upto]
            keys: list[str] = []
            acc = ""
            for s in steps:
                acc = acc + "|" + s.key()
                keys.append(acc)
            # prefijo reutilizable
            n_ok = 0
            while n_ok < min(len(keys), len(self._cache)) and self._cache[n_ok][0] == keys[n_ok]:
                n_ok += 1
            rg = self._cache[n_ok - 1][1] if n_ok else source
            if n_ok == len(steps):
                return rg  # todo en caché; no se descartan entradas posteriores
            new_cache = self._cache[:n_ok]
            for i in range(n_ok, len(steps)):
                if cancel is not None and cancel.is_set():
                    self._cache = new_cache
                    raise Cancelled()
                s = steps[i]
                if s.enabled:
                    rg = get_step(s.step_id).apply(rg, s.params)
                new_cache.append((keys[i], rg))
            # Las entradas posteriores del caché anterior ya no sirven (el prefijo cambió).
            self._cache = new_cache
            return rg
