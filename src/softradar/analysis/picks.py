"""Picking (interpretación): capas de objetos puntuales u horizontes sobre el radargrama.

Las coordenadas de un pick son las del radargrama procesado que se ve en pantalla: posición
``x_m`` y tiempo ``t_ns`` (dominio de tiempo) o profundidad ``z_m`` (dominio de profundidad).
La profundidad de un pick en tiempo se calcula al consultar, con la velocidad vigente, para que
un cambio posterior de velocidad (p. ej. medida con hipérbolas) se refleje en las exportaciones.
Sin Qt.
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field

import numpy as np

from softradar.core.model import Radargram

LAYER_COLORS = ("#d62728", "#1f77b4", "#2ca02c", "#ff7f0e", "#9467bd", "#8c564b", "#e377c2", "#17becf")
KINDS = {"points": "Objetos puntuales", "horizon": "Horizonte (capa)"}
SNAP_MODES = {"none": "Sin ajuste", "abs": "Máximo de |amplitud|", "max": "Pico positivo", "min": "Pico negativo"}


@dataclass
class Pick:
    x_m: float
    t_ns: float | None = None   # dominio de tiempo
    z_m: float | None = None    # dominio de profundidad (si se marcó sobre la sección en profundidad)
    trace: int = 0
    amplitude: float = 0.0
    note: str = ""

    def depth(self, v_m_ns: float) -> float:
        if self.z_m is not None:
            return float(self.z_m)
        return float(v_m_ns) * float(self.t_ns or 0.0) / 2.0

    def y(self, depth_domain: bool, v_m_ns: float) -> float:
        """Coordenada vertical para dibujar en el dominio pedido."""
        if depth_domain:
            return self.depth(v_m_ns)
        if self.t_ns is not None:
            return float(self.t_ns)
        return 2.0 * float(self.z_m or 0.0) / float(v_m_ns)


@dataclass
class PickLayer:
    name: str
    kind: str = "points"            # points | horizon
    color: str = LAYER_COLORS[0]
    visible: bool = True
    picks: list[Pick] = field(default_factory=list)

    def sorted_picks(self) -> list[Pick]:
        return sorted(self.picks, key=lambda p: p.x_m) if self.kind == "horizon" else list(self.picks)


@dataclass
class PickSet:
    layers: list[PickLayer] = field(default_factory=list)
    active: int = -1

    # ------------------------------------------------------------------ capas
    def add_layer(self, name: str, kind: str = "points") -> PickLayer:
        if kind not in KINDS:
            raise ValueError(kind)
        layer = PickLayer(self.unique_name(name), kind, LAYER_COLORS[len(self.layers) % len(LAYER_COLORS)])
        self.layers.append(layer)
        self.active = len(self.layers) - 1
        return layer

    def unique_name(self, name: str) -> str:
        names = {la.name for la in self.layers}
        if name not in names:
            return name
        k = 2
        while f"{name} {k}" in names:
            k += 1
        return f"{name} {k}"

    def active_layer(self) -> PickLayer | None:
        return self.layers[self.active] if 0 <= self.active < len(self.layers) else None

    def n_picks(self) -> int:
        return sum(len(la.picks) for la in self.layers)

    # ------------------------------------------------------------- persistencia
    def to_dict(self) -> dict:
        return {"active": self.active, "layers": [
            {**{k: v for k, v in asdict(la).items() if k != "picks"},
             "picks": [asdict(p) for p in la.picks]} for la in self.layers]}

    @classmethod
    def from_dict(cls, d: dict) -> PickSet:
        layers = []
        for ld in d.get("layers", []):
            picks = [Pick(**{k: p[k] for k in Pick.__dataclass_fields__ if k in p}) for p in ld.get("picks", [])]
            layers.append(PickLayer(ld["name"], ld.get("kind", "points"), ld.get("color", LAYER_COLORS[0]),
                                    bool(ld.get("visible", True)), picks))
        return cls(layers, int(d.get("active", len(layers) - 1)))

    def copy(self) -> PickSet:
        return copy.deepcopy(self)


# ---------------------------------------------------------------------------------- operaciones

def nearest_trace(rg: Radargram, x_m: float) -> int:
    x = np.asarray(rg.x_m, dtype=np.float64)
    return int(np.clip(np.argmin(np.abs(x - x_m)), 0, rg.n_traces - 1))


def snap_sample(trace: np.ndarray, i: int, half_window: int, mode: str) -> int:
    """Muestra del extremo más cercano dentro de ±half_window (sin cambio si mode = none)."""
    if mode == "none" or half_window <= 0:
        return int(i)
    lo, hi = max(0, i - half_window), min(trace.size, i + half_window + 1)
    seg = trace[lo:hi]
    if seg.size == 0:
        return int(i)
    if mode == "max":
        k = int(np.argmax(seg))
    elif mode == "min":
        k = int(np.argmin(seg))
    else:
        k = int(np.argmax(np.abs(seg)))
    return lo + k


def make_pick(rg: Radargram, x_m: float, y: float, snap: str = "abs", half_window_ns: float | None = None) -> Pick:
    """Pick en (x, y) del radargrama (y en ns o m según su dominio), ajustado al pico cercano."""
    tr = nearest_trace(rg, x_m)
    i = int(np.clip(round((y - rg.y0) / rg.dy), 0, rg.n_samples - 1))
    if half_window_ns is None:
        period_ns = 1000.0 / rg.antenna_mhz if rg.antenna_mhz else 10 * (rg.dt_ns or 1.0)
        half_window_ns = period_ns / 2.0
    if rg.is_depth:
        hw = int(round(rg.v_m_ns * half_window_ns / 2.0 / rg.dz_m))
    else:
        hw = int(round(half_window_ns / rg.dt_ns))
    i = snap_sample(rg.data[:, tr], i, hw, snap)
    yv = rg.y0 + i * rg.dy
    amp = float(rg.data[i, tr])
    x = float(rg.x_m[tr])
    return Pick(x, z_m=yv, trace=tr, amplitude=amp) if rg.is_depth else Pick(x, t_ns=yv, trace=tr, amplitude=amp)


def remove_nearest(layer: PickLayer, x_m: float, y: float, depth_domain: bool, v_m_ns: float,
                   tol_x: float, tol_y: float) -> Pick | None:
    """Quita el pick más cercano dentro de las tolerancias (distancia normalizada)."""
    best, best_d = None, 1.0
    for p in layer.picks:
        d = np.hypot((p.x_m - x_m) / tol_x, (p.y(depth_domain, v_m_ns) - y) / tol_y)
        if d <= best_d:
            best, best_d = p, d
    if best is not None:
        layer.picks.remove(best)
    return best


@dataclass(frozen=True)
class PointRecord:
    """Fila de exportación (pick o hipérbola) con todo lo necesario para CSV/KMZ/DXF."""
    layer: str
    kind: str
    index: int
    trace: int
    x_m: float
    t_ns: float | None
    z_m: float
    amplitude: float
    v_m_ns: float
    lon: float | None = None
    lat: float | None = None
    elev_m: float | None = None
    note: str = ""

    @property
    def cota_m(self) -> float | None:
        """Cota del punto (elevación del terreno − profundidad), si hay elevación."""
        if self.elev_m is None or not np.isfinite(self.elev_m):
            return None
        return float(self.elev_m - self.z_m)


def positions_at(rg: Radargram, x_m: np.ndarray):
    """lon, lat, elev (WGS84) interpolados en las posiciones x del radargrama (None sin GPS)."""
    if rg.gps is None:
        return None
    x = np.asarray(rg.x_m, dtype=np.float64)
    order = np.argsort(x)
    xs = x[order]
    out = []
    for arr in (rg.gps.lon, rg.gps.lat, rg.gps.elev_m):
        a = np.asarray(arr, dtype=np.float64)[order]
        out.append(np.interp(np.asarray(x_m, dtype=np.float64), xs, a))
    return out


def records(picks: PickSet, rg: Radargram, hyperbolas=(), include_hidden: bool = False) -> list[PointRecord]:
    """Filas de exportación de todas las capas visibles (y las hipérbolas medidas)."""
    v = float(rg.v_m_ns)
    rows: list[tuple] = []
    for la in picks.layers:
        if not la.visible and not include_hidden:
            continue
        for k, p in enumerate(la.sorted_picks(), start=1):
            rows.append((la.name, la.kind, k, p.trace, p.x_m, p.t_ns, p.depth(v), p.amplitude, v, p.note))
    for k, h in enumerate(hyperbolas, start=1):
        rows.append(("Hipérbolas", "hyperbola", k, nearest_trace(rg, h.x0_m), h.x0_m, h.t0_ns, h.depth_m, 0.0,
                     h.v_m_ns, h.label or f"εr = {h.epsr:.2f}"))
    if not rows:
        return []
    pos = positions_at(rg, np.array([r[4] for r in rows]))
    out = []
    for i, r in enumerate(rows):
        lon = lat = el = None
        if pos is not None:
            lon, lat, el = float(pos[0][i]), float(pos[1][i]), float(pos[2][i])
            el = el if np.isfinite(el) else None
        if rg.has_datum:  # tras la corrección topográfica la profundidad se mide desde la cota de referencia
            el = float(rg.datum_m)
        out.append(PointRecord(*r[:9], lon=lon, lat=lat, elev_m=el, note=r[9]))
    return out
