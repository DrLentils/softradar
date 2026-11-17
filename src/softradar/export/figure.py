"""Figuras para informe (PNG, TIFF, PDF) con matplotlib, sin pyplot (seguro en hilos)."""

from __future__ import annotations

import datetime as _dt
import os
import textwrap
from dataclasses import dataclass, field

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from mpl_toolkits.axes_grid1.anchored_artists import AnchoredSizeBar

from softradar import APP_NAME, __version__
from softradar.core.display import (
    COLORMAPS,
    DisplaySettings,
    clip_limits,
    nice_length,
    wiggle_indices,
    wiggle_offsets,
)
from softradar.core.fmt import fmt_num
from softradar.core.model import Radargram


@dataclass
class FigureOptions:
    title: str = ""
    width_cm: float = 25.0
    height_cm: float = 14.0
    dpi: int = 300
    flow_lines: list[str] = field(default_factory=list)
    display: DisplaySettings = field(default_factory=DisplaySettings)
    # Interpretación: capas (nombre, color, xs, ys, tipo) y curvas de hipérbolas (color, xs, ys, etiqueta)
    overlay_layers: list[tuple] = field(default_factory=list)
    overlay_curves: list[tuple] = field(default_factory=list)


def _comma_formatter(decimals: int = 1):
    from matplotlib.ticker import FuncFormatter

    def f(v, _pos):
        d = 0 if abs(v - round(v)) < 1e-9 else decimals
        return fmt_num(v, d)

    return FuncFormatter(f)


def _draw_wiggles(ax, rg: Radargram, lim: float, disp: DisplaySettings, dark: bool) -> None:
    """Trazas wiggle con relleno del semiciclo positivo (convención sísmica: «área variable»)."""
    idx = wiggle_indices(0, rg.n_traces, disp.wiggle_max_traces)
    x = rg.x_m
    spacing = (x[idx[1]] - x[idx[0]]) if idx.size > 1 else 1.0
    off = wiggle_offsets(rg.data, idx, lim, spacing)
    t = rg.y_axis
    color = "black" if not dark else "#202020"
    lw = 0.35 if idx.size > 60 else 0.6
    for k, i in enumerate(idx):
        xw = x[i] + off[:, k]
        ax.plot(xw, t, color=color, lw=lw, rasterized=False)
        ax.fill_betweenx(t, x[i], xw, where=off[:, k] > 0, color=color, lw=0, alpha=0.85 if dark else 1.0)


def _draw_overlays(ax, opts: FigureOptions) -> None:
    handles = []
    for name, color, xs, ys, kind in opts.overlay_layers:
        if len(xs) == 0:
            continue
        if kind == "horizon" and len(xs) > 1:
            ax.plot(xs, ys, color=color, lw=1.4, zorder=5)
        h = ax.scatter(xs, ys, s=22 if kind == "points" else 10, c=color, edgecolors="white", linewidths=0.6,
                       marker="o" if kind == "points" else "s", zorder=6, label=name)
        handles.append(h)
    for color, xs, ys, label in opts.overlay_curves:
        ax.plot(xs, ys, color=color, lw=1.0, ls="--", zorder=4)
        if label:
            i = int(np.argmin(ys))
            ax.annotate(label, (xs[i], ys[i]), xytext=(0, 4), textcoords="offset points", ha="center",
                        va="bottom", fontsize=6.5, color=color, zorder=7)
    if handles:
        ax.legend(handles=handles, loc="lower right", fontsize=7, framealpha=0.8)


def render_figure(rg: Radargram, opts: FigureOptions) -> Figure:
    disp = opts.display
    n_flow = len(opts.flow_lines)
    footer_cm = 0.45                          # pie con versión y fecha
    flow_cm = 0.42 * max(n_flow, 1)           # texto del flujo de procesamiento
    xlabel_cm = 1.3                           # marcas y etiqueta del eje de distancia
    extra_h_cm = footer_cm + flow_cm + xlabel_cm
    fig = Figure(figsize=(opts.width_cm / 2.54, (opts.height_cm + extra_h_cm) / 2.54), dpi=opts.dpi)
    FigureCanvasAgg(fig)
    total_h = opts.height_cm + extra_h_cm
    bottom = extra_h_cm / total_h
    # Márgenes en cm (los textos tienen tamaño fijo): así no se superponen en figuras angostas.
    w = opts.width_cm
    left_cm = 1.8
    depth_cm = 1.8 if disp.show_depth else 0.4   # marcas y etiqueta del eje de profundidad
    cbar_w_cm, cbar_txt_cm = 0.35, 2.0           # barra de color y sus marcas/etiqueta
    ax_w_cm = max(w - left_cm - depth_cm - cbar_w_cm - cbar_txt_cm, 0.3 * w)
    left = left_cm / w
    height = 1 - bottom - 0.12
    ax = fig.add_axes((left, bottom, ax_w_cm / w, height))
    cax = fig.add_axes(((left_cm + ax_w_cm + depth_cm) / w, bottom, cbar_w_cm / w, height))

    x = rg.x_m
    t = rg.y_axis
    dx = (x[-1] - x[0]) / max(rg.n_traces - 1, 1) if rg.n_traces > 1 else 1.0
    extent = (x[0] - dx / 2, x[-1] + dx / 2, t[-1] + rg.dy / 2, t[0] - rg.dy / 2)
    vmin, vmax = clip_limits(rg.data, disp.clip_pct, disp.gain_display)
    im = None
    if disp.view_mode != "wiggle":
        im = ax.imshow(
            rg.data, aspect="auto", cmap=COLORMAPS.get(disp.colormap, "gray"),
            vmin=vmin, vmax=vmax, extent=extent, interpolation="bilinear", rasterized=True,
        )
    if disp.view_mode in ("wiggle", "both"):
        _draw_wiggles(ax, rg, vmax, disp, dark=disp.view_mode == "both")
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    ax.set_xlabel("Distancia (m)" if rg.distance_calibrated else "Traza (n.º)")
    ax.set_ylabel(rg.y_label)
    ax.xaxis.set_major_formatter(_comma_formatter())
    ax.yaxis.set_major_formatter(_comma_formatter())
    ax.tick_params(labelsize=8)

    _draw_overlays(ax, opts)
    if disp.show_depth and not rg.is_depth:
        v = rg.v_m_ns
        sec = ax.secondary_yaxis("right", functions=(lambda tt: v * tt / 2.0, lambda d: 2.0 * d / v))
        sec.set_ylabel(f"Profundidad (m) — v = {fmt_num(v, 3)} m/ns, εr = {fmt_num(rg.epsr, 1)}", fontsize=8)
        sec.yaxis.set_major_formatter(_comma_formatter(2))
        sec.tick_params(labelsize=8)

    if im is not None:
        cb = fig.colorbar(im, cax=cax)
        cb.set_label("Amplitud (relativa)", fontsize=8)
        cb.ax.tick_params(labelsize=7)
        cb.ax.yaxis.set_major_formatter(_comma_formatter(0))
    else:
        cax.set_visible(False)

    if rg.distance_calibrated:
        length = nice_length(x[-1] - x[0])
        bar = AnchoredSizeBar(
            ax.transData, length, f"{fmt_num(length, 0 if length >= 1 else 2)} m", "lower left",
            pad=0.4, color="black", frameon=True, size_vertical=(t[-1] - t[0]) * 0.008,
            fontproperties={"size": 8},
        )
        bar.patch.set_alpha(0.75)
        ax.add_artist(bar)

    fname = os.path.basename(rg.source_path) or "(sin archivo)"
    title = opts.title or fname
    fig.text(left, 1 - 0.035 * 14 / total_h, title, fontsize=12, weight="bold", va="top")
    info = [fname]
    if rg.antenna_mhz:
        info.append(f"antena {fmt_num(rg.antenna_mhz, 0)} MHz")
    created = rg.header.get("created")
    if created:
        info.append(f"adquirido {created:%Y-%m-%d}")
    info.append(f"{rg.n_traces} trazas × {rg.n_samples} muestras")
    fig.text(left, 1 - 0.075 * 14 / total_h, " · ".join(info), fontsize=8, va="top", color="#333")

    lines = opts.flow_lines or ["(sin procesamiento)"]
    flow_txt = "Flujo de procesamiento: " + "  →  ".join(
        f"{i + 1}. {s}" for i, s in enumerate(lines)
    )
    wrapped = "\n".join(textwrap.wrap(flow_txt, width=int(opts.width_cm * 5.2)))
    fig.text(left, (footer_cm + flow_cm) / total_h, wrapped, fontsize=7, va="top", color="#222")
    fig.text(
        0.99, 0.01,
        f"{APP_NAME} {__version__} · {_dt.datetime.now():%Y-%m-%d %H:%M}",
        fontsize=6, ha="right", va="bottom", color="#777",
    )
    return fig


def export_figure(rg: Radargram, path: str, opts: FigureOptions) -> None:
    """Guarda la figura; el formato sale de la extensión (.png, .tif/.tiff, .pdf)."""
    fig = render_figure(rg, opts)
    ext = os.path.splitext(path)[1].lower()
    kwargs = {"dpi": opts.dpi}
    if ext in (".tif", ".tiff"):
        kwargs["pil_kwargs"] = {"compression": "tiff_lzw"}
    fig.savefig(path, **kwargs)
    fig.clf()
