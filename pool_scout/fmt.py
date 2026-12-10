"""Plain-text formatting helpers for terminal output."""
from __future__ import annotations

import math
from typing import Any, Sequence


def usd(value: float | None) -> str:
    if value is None:
        return "-"
    v = float(value)
    sign = "-" if v < 0 else ""
    v = abs(v)
    for limit, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if v >= limit:
            return f"{sign}${v / limit:.1f}{suffix}"
    return f"{sign}${v:.0f}"


def pct(value: float | None, digits: int = 1) -> str:
    return "-" if value is None else f"{value:.{digits}f}%"


def signed_pct(value: float | None) -> str:
    return "-" if value is None else f"{value:+.0f}%"


def hours(value: float | None) -> str:
    if value is None:
        return "-"
    if value < 1:
        return f"{value * 60:.0f}m"
    if value < 48:
        return f"{value:.0f}h"
    return f"{value / 24:.0f}d"


def price(value: float | None) -> str:
    """Prices from $60k down to memecoin dust, with ~4 significant digits."""
    if not value:
        return "-"
    if value >= 1:
        return f"{value:,.4f}".rstrip("0").rstrip(".")
    decimals = 3 - math.floor(math.log10(value))
    return f"{value:.{decimals}f}"


def amount(value: float) -> str:
    return f"{value:.4g}"


def short_addr(address: str, keep: int = 4) -> str:
    return address if len(address) <= 2 * keep + 2 else f"{address[:keep]}..{address[-keep:]}"


def table(headers: Sequence[str], rows: Sequence[Sequence[Any]], align: str = "") -> str:
    """Render rows as an aligned text table. `align` holds 'l'/'r' per column."""
    cells = [[str(c) for c in row] for row in rows]
    widths = [max([len(h)] + [len(r[i]) for r in cells]) for i, h in enumerate(headers)]
    align = align.ljust(len(headers), "l")

    def line(values: Sequence[str]) -> str:
        parts = [
            v.rjust(w) if a == "r" else v.ljust(w) for v, w, a in zip(values, widths, align)
        ]
        return "  ".join(parts).rstrip()

    out = [line(headers), line(["-" * w for w in widths])]
    out.extend(line(r) for r in cells)
    return "\n".join(out)
