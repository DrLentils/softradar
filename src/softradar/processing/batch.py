"""Procesamiento por lote: aplica un flujo a varios archivos y exporta una figura por canal.

Sin Qt: la interfaz lo ejecuta en un hilo y recibe el avance por ``progress``.
Además de las figuras deja en la carpeta de salida un registro CSV (separador «;», para Excel
en configuración regional colombiana) y una copia del flujo aplicado (.srflow).
"""

from __future__ import annotations

import csv
import datetime as _dt
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from softradar.core.display import DisplaySettings
from softradar.core.fmt import fmt_num
from softradar.export.figure import FigureOptions, export_figure
from softradar.io.registry import read_any
from softradar.processing.flow import Flow, FlowRunner
from softradar.processing.templates import save_flow

FIGURE_FORMATS = {"png": "PNG", "tif": "TIFF", "pdf": "PDF"}


@dataclass
class BatchOptions:
    out_dir: str
    fig_format: str = "png"
    width_cm: float = 25.0
    height_cm: float = 12.0
    dpi: int = 300
    display: DisplaySettings = field(default_factory=DisplaySettings)
    overwrite: bool = False


@dataclass
class BatchItem:
    path: str
    channel: int = 0
    ok: bool = False
    message: str = ""
    outputs: list[str] = field(default_factory=list)
    seconds: float = 0.0
    n_traces: int = 0
    n_samples: int = 0


@dataclass
class BatchReport:
    items: list[BatchItem]
    log_path: str
    flow_path: str
    cancelled: bool = False

    @property
    def n_ok(self) -> int:
        return sum(1 for i in self.items if i.ok)

    @property
    def n_failed(self) -> int:
        return sum(1 for i in self.items if not i.ok)


ProgressFn = Callable[[int, int, str], None]  # (archivo actual, total, nombre)


def _unique(path: str, overwrite: bool) -> str:
    if overwrite or not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    k = 1
    while os.path.exists(f"{base}_{k}{ext}"):
        k += 1
    return f"{base}_{k}{ext}"


def run_batch(
    paths: list[str],
    flow: Flow,
    opts: BatchOptions,
    progress: ProgressFn | None = None,
    cancel: threading.Event | None = None,
) -> BatchReport:
    if opts.fig_format not in FIGURE_FORMATS:
        raise ValueError(f"Formato de figura no soportado: {opts.fig_format}")
    os.makedirs(opts.out_dir, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    flow_path = os.path.join(opts.out_dir, f"SoftRadar_lote_{stamp}.srflow")
    save_flow(flow_path, flow, name=f"Lote {stamp}", description="Flujo aplicado en el lote")
    flow_lines = flow.describe()
    items: list[BatchItem] = []
    cancelled = False
    for k, path in enumerate(paths):
        if cancel is not None and cancel.is_set():
            cancelled = True
            break
        if progress:
            progress(k, len(paths), os.path.basename(path))
        t = time.perf_counter()
        try:
            chans = read_any(path)
        except Exception as exc:  # noqa: BLE001 — un archivo malo no detiene el lote
            items.append(BatchItem(path, 0, False, f"No se pudo leer: {exc}", seconds=time.perf_counter() - t))
            continue
        base = os.path.splitext(os.path.basename(path))[0]
        for c, rg in enumerate(chans):
            t = time.perf_counter()
            item = BatchItem(path, c)
            try:
                out = FlowRunner().run(rg, flow, cancel=cancel)
                suffix = f"_canal{c + 1}" if len(chans) > 1 else ""
                fig_path = _unique(os.path.join(opts.out_dir, f"{base}{suffix}.{opts.fig_format}"), opts.overwrite)
                export_figure(out, fig_path, FigureOptions(
                    title=f"{base}{suffix}", width_cm=opts.width_cm, height_cm=opts.height_cm,
                    dpi=opts.dpi, flow_lines=flow_lines, display=opts.display,
                ))
                item.ok, item.message, item.outputs = True, "Correcto", [fig_path]
                item.n_traces, item.n_samples = out.n_traces, out.n_samples
            except Exception as exc:  # noqa: BLE001
                if cancel is not None and cancel.is_set():
                    cancelled = True
                    item.message = "Cancelado"
                else:
                    item.message = f"Error: {exc}"
            item.seconds = time.perf_counter() - t
            items.append(item)
            if cancelled:
                break
        if cancelled:
            break
    if progress:
        progress(len(paths), len(paths), "")

    log_path = os.path.join(opts.out_dir, f"SoftRadar_lote_{stamp}.csv")
    with open(log_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Archivo", "Canal", "Estado", "Mensaje", "Trazas", "Muestras", "Segundos", "Salida"])
        for it in items:
            w.writerow([
                os.path.basename(it.path), it.channel + 1, "OK" if it.ok else "FALLÓ", it.message,
                it.n_traces or "", it.n_samples or "", fmt_num(it.seconds, 2),
                " | ".join(os.path.basename(o) for o in it.outputs),
            ])
    return BatchReport(items, log_path, flow_path, cancelled)
