"""Bid-Ask ladder math for Meteora DLMM.

In DLMM every bin is a fixed price step away from its neighbour:

    price(i) = p0 * (1 + bin_step / 10_000) ** i

A single-sided SOL Bid-Ask position sits in the bins *below* the active bin and puts
more SOL into the deeper bins, so it buys more of the token the further the price
dips. This module answers "how many bins do I need to cover a -60 % drop at this
bin step?" and estimates the average buy price if the whole ladder gets filled.

The Bid-Ask shape is approximated as linear (bin k below the price gets weight k);
Meteora's UI may round the per-bin amounts differently.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


def step_factor(bin_step: int) -> float:
    if bin_step <= 0:
        raise ValueError("bin step must be positive")
    return 1 + bin_step / 10_000


def bin_price(p0: float, bin_step: int, i: int) -> float:
    """Price of the bin `i` steps away from the bin at price p0 (negative = below)."""
    return p0 * step_factor(bin_step) ** i


def bins_for_drop(bin_step: int, drop: float) -> int:
    """Bins below the current price needed to reach a drop of `drop` (0.6 = -60 %)."""
    if not 0 < drop < 1:
        raise ValueError("drop must be between 0 and 1, e.g. 0.6 for -60%")
    exact = math.log(1 / (1 - drop)) / math.log(step_factor(bin_step))
    return math.ceil(exact - 1e-9)


@dataclass(frozen=True)
class BidAskPlan:
    bin_step: int
    drop: float  # requested depth, 0..1
    bins: int
    covered_drop: float  # actual depth of the lowest bin, 0..1 (>= drop)
    weights: tuple[float, ...]  # share of the deposit per bin, nearest bin first
    avg_fill: float  # average buy price if every bin fills, as a fraction of the current price

    def allocation(self, amount: float) -> list[float]:
        return [amount * w for w in self.weights]

    @property
    def deeper_half_share(self) -> float:
        """Share of the deposit sitting in the lower half of the range."""
        return sum(self.weights[self.bins // 2 :])


def bid_ask_plan(bin_step: int, drop: float) -> BidAskPlan:
    n = bins_for_drop(bin_step, drop)
    total = n * (n + 1) / 2
    weights = tuple(k / total for k in range(1, n + 1))
    ratios = [step_factor(bin_step) ** -k for k in range(1, n + 1)]
    # Tokens received per 1 SOL deposited, measured in units of the current price.
    tokens = sum(w / r for w, r in zip(weights, ratios))
    return BidAskPlan(
        bin_step=bin_step,
        drop=drop,
        bins=n,
        covered_drop=1 - ratios[-1],
        weights=weights,
        avg_fill=1 / tokens,
    )


def parse_drop(value: float) -> float:
    """Accept drops as percent (60 or -60) and return a fraction (0.6)."""
    return abs(float(value)) / 100
