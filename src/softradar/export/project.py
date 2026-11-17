"""Proyecto SoftRadar (.srproj): zip con ``manifest.json`` y, opcionalmente, los datos originales.

El proyecto guarda la receta completa, nunca datos procesados: archivo original (ruta + SHA-256),
canal, correcciones de adquisición, georreferenciación manual, flujo, presentación, picks e
hipérbolas. Al abrir se busca el original: copia incluida → ruta absoluta → ruta relativa al
proyecto → mismo nombre junto al proyecto. Sin Qt.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import zipfile
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from softradar import __version__
from softradar.core.model import Radargram

PROJECT_FORMAT = "softradar-project"
PROJECT_EXT = ".srproj"
EMBED_LIMIT_BYTES = 200 * 1024 * 1024


class ProjectError(ValueError):
    pass


@dataclass
class Project:
    source_path: str = ""
    channel: int = 0
    source_sha256: str = ""
    source_size: int = 0
    overrides: dict[str, Any] = field(default_factory=dict)   # v_m_ns, antenna_mhz, spm
    georef: dict[str, Any] | None = None                       # LineGeoref.to_dict()
    flow: dict[str, Any] = field(default_factory=lambda: {"version": 1, "steps": []})
    display: dict[str, Any] = field(default_factory=dict)
    picks: dict[str, Any] = field(default_factory=lambda: {"layers": [], "active": -1})
    hyperbolas: list[dict[str, Any]] = field(default_factory=list)
    notes: str = ""
    embedded: str = ""             # nombre del original dentro del zip ("" = no incluido)

    def to_manifest(self) -> dict[str, Any]:
        return {
            "format": PROJECT_FORMAT, "version": 1, "app_version": __version__,
            "saved": _dt.datetime.now().isoformat(timespec="seconds"),
            "source": {"path": self.source_path, "channel": self.channel, "sha256": self.source_sha256,
                       "size": self.source_size, "embedded": self.embedded},
            "overrides": self.overrides, "georef": self.georef, "flow": self.flow, "display": self.display,
            "picks": self.picks, "hyperbolas": self.hyperbolas, "notes": self.notes,
        }

    @classmethod
    def from_manifest(cls, m: dict[str, Any]) -> Project:
        if m.get("format") != PROJECT_FORMAT:
            raise ProjectError("El archivo no es un proyecto de SoftRadar.")
        if int(m.get("version", 0)) > 1:
            raise ProjectError("El proyecto fue creado con una versión más reciente de SoftRadar.")
        src = m.get("source", {})
        return cls(
            source_path=src.get("path", ""), channel=int(src.get("channel", 0)),
            source_sha256=src.get("sha256", ""), source_size=int(src.get("size", 0)),
            overrides=m.get("overrides") or {}, georef=m.get("georef"),
            flow=m.get("flow") or {"version": 1, "steps": []}, display=m.get("display") or {},
            picks=m.get("picks") or {"layers": [], "active": -1}, hyperbolas=m.get("hyperbolas") or [],
            notes=m.get("notes", ""), embedded=src.get("embedded", ""),
        )


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _companions(path: str) -> list[str]:
    """Archivos asociados que viajan con el original (GPS .DZG)."""
    base, _ = os.path.splitext(path)
    return [base + e for e in (".DZG", ".dzg") if os.path.exists(base + e)][:1]


def save_project(path: str, proj: Project, embed_source: bool = False) -> None:
    if proj.source_path and os.path.exists(proj.source_path):
        proj.source_path = os.path.abspath(proj.source_path)
        proj.source_sha256 = file_sha256(proj.source_path)
        proj.source_size = os.path.getsize(proj.source_path)
    if embed_source and proj.source_size > EMBED_LIMIT_BYTES:
        raise ProjectError("El archivo original supera 200 MB: guarde el proyecto sin incluirlo.")
    proj.embedded = os.path.basename(proj.source_path) if embed_source and proj.source_path else ""
    manifest = proj.to_manifest()
    manifest["source"]["relative"] = (
        os.path.relpath(proj.source_path, os.path.dirname(os.path.abspath(path))) if proj.source_path else "")
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2, default=_json_default))
        if proj.embedded:
            z.write(proj.source_path, "datos/" + proj.embedded)
            for c in _companions(proj.source_path):
                z.write(c, "datos/" + os.path.basename(c))
    os.replace(tmp, path)


def _json_default(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))


@dataclass
class LoadedProject:
    project: Project
    source: str | None              # ruta del original encontrado (None = hay que ubicarlo)
    warnings: list[str]


def load_project(path: str, cache_dir: str | None = None) -> LoadedProject:
    try:
        with zipfile.ZipFile(path) as z:
            manifest = json.loads(z.read("manifest.json").decode("utf-8"))
            proj = Project.from_manifest(manifest)
            names = set(z.namelist())
            warnings: list[str] = []
            if proj.embedded and "datos/" + proj.embedded in names:
                from softradar.processing.templates import user_data_dir

                cache = cache_dir or os.path.join(user_data_dir(), "proyectos", proj.source_sha256[:16] or "x")
                os.makedirs(cache, exist_ok=True)
                for n in names:
                    if n.startswith("datos/") and not n.endswith("/"):
                        target = os.path.join(cache, os.path.basename(n))
                        if not os.path.exists(target):
                            with open(target, "wb") as f:
                                f.write(z.read(n))
                return LoadedProject(proj, os.path.join(cache, proj.embedded), warnings)
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError) as exc:
        raise ProjectError(f"El proyecto está dañado o no es un .srproj: {exc}") from exc

    proj_dir = os.path.dirname(os.path.abspath(path))
    candidates = [proj.source_path]
    rel = manifest.get("source", {}).get("relative", "")
    if rel:
        candidates.append(os.path.normpath(os.path.join(proj_dir, rel)))
    if proj.source_path:
        candidates.append(os.path.join(proj_dir, os.path.basename(proj.source_path)))
    for c in candidates:
        if c and os.path.exists(c):
            if proj.source_sha256 and file_sha256(c) != proj.source_sha256:
                warnings.append(f"El archivo {os.path.basename(c)} cambió desde que se guardó el proyecto "
                                "(SHA-256 distinto); los picks podrían no coincidir.")
            return LoadedProject(proj, c, warnings)
    return LoadedProject(proj, None, [f"No se encontró el archivo original «{os.path.basename(proj.source_path)}»."])


def apply_overrides(rg: Radargram, overrides: dict[str, Any]) -> Radargram:
    """Correcciones de adquisición del usuario (velocidad, frecuencia, trazas por metro)."""
    changes: dict[str, Any] = {}
    if overrides.get("dt_ns") and abs(float(overrides["dt_ns"]) - rg.dt_ns) > 1e-12:
        f = float(overrides["dt_ns"]) / rg.dt_ns
        changes["dt_ns"] = float(overrides["dt_ns"])
        changes["t0_ns"] = rg.t0_ns * f  # el tiempo cero sigue en la misma muestra
    if overrides.get("v_m_ns"):
        changes["v_m_ns"] = float(overrides["v_m_ns"])
    if "antenna_mhz" in overrides:
        changes["antenna_mhz"] = overrides["antenna_mhz"] or None
    if "spm" in overrides and overrides["spm"] is not None:
        spm = float(overrides["spm"])
        if spm > 0:
            changes["x_m"] = np.arange(rg.n_traces) / spm
            changes["distance_calibrated"] = True
        else:
            changes["x_m"] = np.arange(rg.n_traces, dtype=float)
            changes["distance_calibrated"] = False
    return rg.replace(**changes) if changes else rg
