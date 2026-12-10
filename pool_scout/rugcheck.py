"""Token risk reports from the public RugCheck API (https://api.rugcheck.xyz).

Only the summary endpoint is used:
    GET /v1/tokens/{mint}/report/summary
    -> {tokenProgram, tokenType, risks: [{name, value, description, score, level}],
        score, score_normalised, lpLockedPct}

`score_normalised` is RugCheck's risk score: the higher, the riskier.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from .http import GetJson, HttpError
from .http import get_json as _default_get_json
from .meteora import QUOTE_MINTS

API_URL = "https://api.rugcheck.xyz"
REQUEST_DELAY = 0.25  # seconds between calls; the public API is rate-limited

# Majors and stables are not worth a request (and would only add noise).
SKIP_MINTS = frozenset(QUOTE_MINTS.values())


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Risk:
    name: str
    level: str  # lowercased, e.g. "danger" or "warn"
    description: str = ""
    value: str = ""
    score: int = 0


@dataclass(frozen=True)
class RiskReport:
    mint: str
    score: int
    score_normalised: int  # higher = riskier
    lp_locked_pct: float | None
    risks: tuple[Risk, ...] = ()

    @property
    def danger(self) -> tuple[Risk, ...]:
        return tuple(r for r in self.risks if r.level == "danger")

    @property
    def warnings(self) -> tuple[Risk, ...]:
        return tuple(r for r in self.risks if r.level in ("warn", "warning"))


def parse_summary(mint: str, raw: Any) -> RiskReport:
    raw = raw if isinstance(raw, dict) else {}
    risks = tuple(
        Risk(
            name=str(item.get("name") or "unknown"),
            level=str(item.get("level") or "").lower(),
            description=str(item.get("description") or ""),
            value=str(item.get("value") or ""),
            score=int(_num(item.get("score"))),
        )
        for item in raw.get("risks") or ()
        if isinstance(item, dict)
    )
    lp_locked = raw.get("lpLockedPct")
    return RiskReport(
        mint=mint,
        score=int(_num(raw.get("score"))),
        score_normalised=int(_num(raw.get("score_normalised"))),
        lp_locked_pct=_num(lp_locked) if lp_locked is not None else None,
        risks=risks,
    )


def fetch_report(mint: str, *, get_json: GetJson | None = None) -> RiskReport | None:
    """The token's risk summary, or None if RugCheck has no report or is unavailable."""
    get = get_json or _default_get_json
    try:
        raw = get(f"{API_URL}/v1/tokens/{mint}/report/summary")
    except HttpError:
        return None
    if not isinstance(raw, dict) or raw.get("error"):
        return None
    return parse_summary(mint, raw)


def fetch_reports(
    mints: Iterable[str],
    *,
    delay: float = REQUEST_DELAY,
    get_json: GetJson | None = None,
    sleep: Callable[[float], None] | None = None,
) -> dict[str, RiskReport | None]:
    """Reports for each unique mint (quote tokens are skipped), politely spaced out."""
    pause = sleep or time.sleep
    reports: dict[str, RiskReport | None] = {}
    for i, mint in enumerate(dict.fromkeys(m for m in mints if m and m not in SKIP_MINTS)):
        if i and delay > 0:
            pause(delay)
        reports[mint] = fetch_report(mint, get_json=get_json)
    return reports
