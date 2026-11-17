"""Formato numérico es-CO: coma decimal y punto de miles."""

from __future__ import annotations


def fmt_num(value: float, decimals: int = 2, thousands: bool = False) -> str:
    s = f"{value:,.{decimals}f}" if thousands else f"{value:.{decimals}f}"
    return s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def parse_num(text: str) -> float:
    """Acepta coma o punto como separador decimal."""
    t = text.strip().replace(" ", "")
    if "," in t and "." in t:
        # el último separador es el decimal
        if t.rfind(",") > t.rfind("."):
            t = t.replace(".", "").replace(",", ".")
        else:
            t = t.replace(",", "")
    else:
        t = t.replace(",", ".")
    return float(t)
