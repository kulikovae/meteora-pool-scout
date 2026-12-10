"""Token market data from the public Dexscreener API (https://docs.dexscreener.com)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from .http import GetJson
from .http import get_json as _default_get_json

API_URL = "https://api.dexscreener.com"
BATCH_SIZE = 30  # max token addresses per /tokens/v1 request


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _get(obj: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


@dataclass(frozen=True)
class TokenMarket:
    """A token's market across all of its DEX pairs on the chain."""

    address: str
    symbol: str
    price_usd: float
    market_cap: float
    liquidity_usd: float  # summed over pairs
    volume_h1: float  # summed over pairs
    volume_h24: float
    price_change_h1: float  # % from the most liquid pair
    price_change_h24: float
    buys_h1: int
    sells_h1: int
    created_at_ms: int | None  # earliest pair
    pairs: int

    def age_hours(self, now: float) -> float | None:
        if not self.created_at_ms:
            return None
        return max(0.0, (now - self.created_at_ms / 1000) / 3600)


def summarize(address: str, pairs: Iterable[dict[str, Any]]) -> TokenMarket | None:
    """Aggregate the pairs where `address` is the base token."""
    own = [p for p in pairs if isinstance(p, dict) and _get(p, "baseToken", "address") == address]
    if not own:
        return None
    main = max(own, key=lambda p: _num(_get(p, "liquidity", "usd")))
    created = [int(_num(p.get("pairCreatedAt"))) for p in own if _num(p.get("pairCreatedAt")) > 0]
    return TokenMarket(
        address=address,
        symbol=str(_get(main, "baseToken", "symbol") or "?"),
        price_usd=_num(main.get("priceUsd")),
        market_cap=_num(main.get("marketCap")) or _num(main.get("fdv")),
        liquidity_usd=sum(_num(_get(p, "liquidity", "usd")) for p in own),
        volume_h1=sum(_num(_get(p, "volume", "h1")) for p in own),
        volume_h24=sum(_num(_get(p, "volume", "h24")) for p in own),
        price_change_h1=_num(_get(main, "priceChange", "h1")),
        price_change_h24=_num(_get(main, "priceChange", "h24")),
        buys_h1=sum(int(_num(_get(p, "txns", "h1", "buys"))) for p in own),
        sells_h1=sum(int(_num(_get(p, "txns", "h1", "sells"))) for p in own),
        created_at_ms=min(created) if created else None,
        pairs=len(own),
    )


def fetch_token_markets(
    addresses: Iterable[str],
    *,
    chain: str = "solana",
    get_json: GetJson | None = None,
) -> dict[str, TokenMarket]:
    """Market summaries keyed by token address. Unknown tokens are simply absent."""
    get = get_json or _default_get_json
    unique = list(dict.fromkeys(a for a in addresses if a))
    markets: dict[str, TokenMarket] = {}
    for start in range(0, len(unique), BATCH_SIZE):
        batch = unique[start : start + BATCH_SIZE]
        data = get(f"{API_URL}/tokens/v1/{chain}/{','.join(batch)}")
        pairs = data if isinstance(data, list) else _get(data, "pairs") or []
        for address in batch:
            market = summarize(address, pairs)
            if market:
                markets[address] = market
    return markets
