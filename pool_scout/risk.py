"""Rug-risk policy: decide which scored pools to drop, flag or penalise.

Uses two sources:
- Meteora token metadata (freeze authority, holder count), available for every pool
- RugCheck reports, fetched for the best-ranked candidates only
"""
from __future__ import annotations

from .config import RiskConfig
from .rugcheck import RiskReport
from .scoring import ScoredPool


def assess(scored: ScoredPool, report: RiskReport | None, cfg: RiskConfig, *, checked: bool = True) -> list[str]:
    """Attach the report, add flags and penalties to `scored` in place.

    Returns the reasons to exclude the pool; an empty list means keep it.
    """
    reasons: list[str] = []
    token = scored.base

    if cfg.require_no_freeze and token.freeze_authority_disabled is False:
        reasons.append("freeze authority enabled")
    if cfg.min_holders and 0 < token.holders < cfg.min_holders:
        reasons.append(f"only {token.holders} holders")

    if not checked:
        return reasons
    if report is None:
        scored.flags.append("rug: unchecked")
        return reasons

    scored.risk = report
    if report.danger:
        names = ", ".join(r.name for r in report.danger)
        if cfg.exclude_danger:
            reasons.append(f"danger: {names}")
        else:
            scored.flags.append(f"rug: {len(report.danger)} danger")
    if cfg.max_score and report.score_normalised > cfg.max_score:
        reasons.append(f"rugcheck score {report.score_normalised} > {cfg.max_score}")
    if report.warnings:
        scored.flags.append(f"rug: {len(report.warnings)} warn")
        scored.score *= max(cfg.min_warn_multiplier, 1 - cfg.warn_penalty * len(report.warnings))
    return reasons
