"""Client for the Meteora DLMM data API (https://dlmm.datapi.meteora.ag).

Only public, read-only endpoints are used. Parsing is defensive: missing or
malformed fields fall back to zero/empty instead of crashing the scan.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from .http import GetJson
from .http import get_json as _default_get_json

API_URL = "https://dlmm.datapi.meteora.ag"
APP_URL = "https://app.meteora.ag/dlmm"

SOL_MINT = "So11111111111111111111111111111111111111112"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
USDT_MINT = "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"
QUOTE_MINTS = {"SOL": SOL_MINT, "USDC": USDC_MINT, "USDT": USDT_MINT}

# Time windows returned by the API for volume / fees / fee_tvl_ratio.
WINDOWS = ("30m", "1h", "2h", "4h", "12h", "24h")


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _windows(raw: Any) -> dict[str, float]:
    if not isinstance(raw, dict):
        return {}
    return {str(k): _num(v) for k, v in raw.items()}


def resolve_quote(quote: str | None) -> str | None:
    """Map 'SOL' / 'USDC' / 'USDT' to a mint; 'ANY' or empty means no quote filter."""
    if not quote or quote.upper() == "ANY":
        return None
    if quote.upper() in QUOTE_MINTS:
        return QUOTE_MINTS[quote.upper()]
    if len(quote) >= 32:  # looks like a raw mint address
        return quote
    raise ValueError(f"unknown quote token {quote!r}: use SOL, USDC, USDT, ANY or a mint address")


def pool_url(address: str) -> str:
    return f"{APP_URL}/{address}"


@dataclass(frozen=True)
class Token:
    address: str
    symbol: str
    name: str = ""
    price_usd: float = 0.0
    market_cap: float = 0.0
    holders: int = 0
    is_verified: bool = False
    freeze_authority_disabled: bool | None = None

    @classmethod
    def from_api(cls, raw: Any) -> "Token":
        raw = raw if isinstance(raw, dict) else {}
        freeze = raw.get("freeze_authority_disabled")
        return cls(
            address=str(raw.get("address") or ""),
            symbol=str(raw.get("symbol") or "?"),
            name=str(raw.get("name") or ""),
            price_usd=_num(raw.get("price")),
            market_cap=_num(raw.get("market_cap")),
            holders=int(_num(raw.get("holders"))),
            is_verified=bool(raw.get("is_verified", False)),
            freeze_authority_disabled=freeze if isinstance(freeze, bool) else None,
        )


@dataclass(frozen=True)
class Pool:
    address: str
    name: str
    token_x: Token
    token_y: Token
    bin_step: int
    base_fee_pct: float
    dynamic_fee_pct: float
    tvl: float
    current_price: float  # price of token X in token Y
    created_at: int  # unix time as returned by the API (s or ms)
    volume: dict[str, float] = field(default_factory=dict)
    fees: dict[str, float] = field(default_factory=dict)
    fee_tvl_ratio: dict[str, float] = field(default_factory=dict)  # percent
    is_blacklisted: bool = False
    tags: tuple[str, ...] = ()

    @classmethod
    def from_api(cls, raw: dict[str, Any]) -> "Pool":
        config = raw.get("pool_config") if isinstance(raw.get("pool_config"), dict) else {}
        token_x = Token.from_api(raw.get("token_x"))
        token_y = Token.from_api(raw.get("token_y"))
        return cls(
            address=str(raw["address"]),
            name=str(raw.get("name") or f"{token_x.symbol}-{token_y.symbol}"),
            token_x=token_x,
            token_y=token_y,
            bin_step=int(_num(config.get("bin_step", raw.get("bin_step")))),
            base_fee_pct=_num(config.get("base_fee_pct", raw.get("base_fee_percentage"))),
            dynamic_fee_pct=_num(raw.get("dynamic_fee_pct")),
            tvl=_num(raw.get("tvl", raw.get("liquidity"))),
            current_price=_num(raw.get("current_price")),
            created_at=int(_num(raw.get("created_at"))),
            volume=_windows(raw.get("volume")),
            fees=_windows(raw.get("fees")),
            fee_tvl_ratio=_windows(raw.get("fee_tvl_ratio")),
            is_blacklisted=bool(raw.get("is_blacklisted", False)),
            tags=tuple(str(t) for t in raw.get("tags") or ()),
        )

    def fee_yield(self, window: str = "24h") -> float:
        """Fees earned over the window divided by TVL, in percent."""
        if window in self.fee_tvl_ratio:
            return self.fee_tvl_ratio[window]
        if self.tvl > 0:
            return self.fees.get(window, 0.0) / self.tvl * 100
        return 0.0

    def fee_pace(self) -> float:
        """Last hour's fee yield extrapolated to a full day, % per day."""
        return self.fee_yield("1h") * 24

    def base_token(self, quote_mint: str | None) -> Token:
        """The non-quote side of the pair (for SOL pairs: the memecoin)."""
        if quote_mint and self.token_x.address == quote_mint:
            return self.token_y
        return self.token_x

    def age_hours(self, now: float) -> float | None:
        ts = float(self.created_at)
        if ts <= 0:
            return None
        if ts > 1e12:  # milliseconds
            ts /= 1000
        return max(0.0, (now - ts) / 3600)


def fetch_pools(
    *,
    min_tvl: float = 0.0,
    min_volume_24h: float = 0.0,
    sort_by: str = "fee_tvl_ratio_24h:desc",
    pages: int = 1,
    page_size: int = 200,
    query: str | None = None,
    get_json: GetJson | None = None,
) -> list[Pool]:
    """Fetch pools from GET /pools, letting the API pre-filter and sort."""
    get = get_json or _default_get_json
    filters = ["is_blacklisted=false"]
    if min_tvl > 0:
        filters.append(f"tvl>={min_tvl:.0f}")
    if min_volume_24h > 0:
        filters.append(f"volume_24h>={min_volume_24h:.0f}")
    params = {
        "page_size": page_size,
        "sort_by": sort_by,
        "filter_by": " && ".join(filters),
        "query": query,
    }

    pools: dict[str, Pool] = {}  # keyed by address: pages can overlap while data moves
    for page in range(1, max(1, pages) + 1):
        data = get(f"{API_URL}/pools", {**params, "page": page})
        items = data.get("data", []) if isinstance(data, dict) else (data or [])
        for raw in items:
            try:
                pool = Pool.from_api(raw)
            except (KeyError, TypeError, ValueError):
                continue
            pools.setdefault(pool.address, pool)
        total_pages = int(_num(data.get("pages"), page)) if isinstance(data, dict) else page
        if not items or page >= total_pages:
            break
    return list(pools.values())


def fetch_pool(address: str, *, get_json: GetJson | None = None) -> Pool:
    """A single pool from GET /pools/{address}."""
    get = get_json or _default_get_json
    data = get(f"{API_URL}/pools/{address}")
    if isinstance(data, dict) and isinstance(data.get("data"), dict):
        data = data["data"]
    if not isinstance(data, dict) or "address" not in data:
        raise ValueError(f"pool {address} not found")
    return Pool.from_api(data)


def filter_pools(
    pools: Iterable[Pool],
    *,
    quote_mint: str | None = None,
    bin_steps: Iterable[int] = (),
    min_tvl: float = 0.0,
    min_volume_24h: float = 0.0,
) -> list[Pool]:
    """Client-side filters (the API filter is applied too, this is the safety net)."""
    steps = set(bin_steps or ())
    selected = []
    for pool in pools:
        if pool.is_blacklisted:
            continue
        if quote_mint and quote_mint not in (pool.token_x.address, pool.token_y.address):
            continue
        if steps and pool.bin_step not in steps:
            continue
        if pool.tvl < min_tvl or pool.volume.get("24h", 0.0) < min_volume_24h:
            continue
        selected.append(pool)
    return selected
