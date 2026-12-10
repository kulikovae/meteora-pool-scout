"""Command-line interface: pool-scout <command> [options]."""
from __future__ import annotations

import argparse
import json
import sys
import time
import tomllib
from dataclasses import asdict
from typing import Any, Sequence

from . import __version__
from .config import Config, ConfigError, load_config
from .fmt import hours, pct, signed_pct, table, usd
from .http import HttpError
from .meteora import pool_url
from .pipeline import SORT_KEYS, scan
from .scoring import ScoredPool, momentum


def _add_scan_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--quote", help="quote token: SOL, USDC, USDT, ANY or a mint (default: SOL)")
    parser.add_argument("--min-tvl", type=float, help="minimum pool TVL in USD")
    parser.add_argument("--min-volume", dest="min_volume_24h", type=float, help="minimum 24h volume in USD")
    parser.add_argument(
        "--bin-step", type=int, action="append", help="only these bin steps (repeatable)"
    )
    parser.add_argument("--min-mcap", type=float, help="minimum token market cap in USD")
    parser.add_argument("--min-age", dest="min_age_hours", type=float, help="minimum token age in hours")
    parser.add_argument(
        "--no-market-data",
        dest="market_data",
        action="store_false",
        default=None,
        help="skip Dexscreener enrichment (faster, fewer flags)",
    )
    parser.add_argument(
        "--no-risk",
        dest="risk_enabled",
        action="store_false",
        default=None,
        help="skip the RugCheck / freeze-authority filter",
    )
    parser.add_argument("--pages", type=int, help="API pages to fetch")
    parser.add_argument("--top", type=int, help="how many pools to show")


def _apply_scan_overrides(cfg: Config, args: argparse.Namespace) -> None:
    for name in ("quote", "min_tvl", "min_volume_24h", "min_mcap", "min_age_hours", "market_data", "pages", "top"):
        value = getattr(args, name, None)
        if value is not None:
            setattr(cfg.scan, name, value)
    if getattr(args, "bin_step", None):
        cfg.scan.bin_steps = args.bin_step
    if getattr(args, "risk_enabled", None) is not None:
        cfg.risk.enabled = args.risk_enabled


def render_pools(scored: Sequence[ScoredPool], now: float) -> str:
    headers = ["#", "Pair", "Score", "Step", "Fee", "TVL", "Vol 24h", "Fee/TVL 24h", "Pace/day", "Mom", "MCap", "1h", "Age", "Rug", "Flags"]
    rows = [
        [
            i,
            s.pool.name,
            f"{s.score:.0f}",
            s.pool.bin_step,
            pct(s.pool.base_fee_pct, 2),
            usd(s.pool.tvl),
            usd(s.pool.volume.get("24h")),
            pct(s.pool.fee_yield("24h")),
            pct(s.pool.fee_pace()),
            f"{momentum(s.pool):.1f}x",
            usd(s.market_cap) if s.market_cap else "-",
            signed_pct(s.price_change_h1),
            hours(s.age_hours(now)),
            s.risk.score_normalised if s.risk else "-",
            ", ".join(s.flags),
        ]
        for i, s in enumerate(scored, 1)
    ]
    links = "\n".join(f"#{i} {pool_url(s.pool.address)}" for i, s in enumerate(scored, 1))
    return f"{table(headers, rows, align='rlrrrrrrrrrrrrl')}\n\n{links}"


def scored_to_dict(s: ScoredPool, now: float) -> dict[str, Any]:
    return {
        "score": round(s.score, 2),
        "components": {k: round(v, 4) for k, v in s.components.items()},
        "flags": s.flags,
        "url": pool_url(s.pool.address),
        "market_cap": s.market_cap,
        "age_hours": s.age_hours(now),
        "pool": asdict(s.pool),
        "market": asdict(s.market) if s.market else None,
        "risk": asdict(s.risk) if s.risk else None,
    }


def render_excluded(excluded: Sequence[tuple[ScoredPool, list[str]]]) -> str:
    lines = [f"Excluded {len(excluded)} pool(s) as rug risks:"]
    lines += [f"  {s.pool.name:<16} {'; '.join(reasons)}" for s, reasons in excluded]
    return "\n".join(lines)


def cmd_scan(cfg: Config, args: argparse.Namespace) -> int:
    _apply_scan_overrides(cfg, args)
    now = time.time()
    result = scan(cfg, sort=args.sort, now=now)
    scored = result.pools[: cfg.scan.top]

    if args.json:
        print(json.dumps([scored_to_dict(s, now) for s in scored], indent=2))
    elif not scored:
        print("No pools matched the filters.", file=sys.stderr)
    else:
        print(render_pools(scored, now))
    if args.show_excluded and result.excluded:
        print(render_excluded(result.excluded), file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pool-scout",
        description="Find high-fee Meteora DLMM pools on Solana (read-only, no wallet).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", help="TOML config file (default: ./pool-scout.toml if present)")
    sub = parser.add_subparsers(dest="command", required=True)

    scan_parser = sub.add_parser("scan", help="rank pools by fee yield, momentum and turnover")
    _add_scan_args(scan_parser)
    scan_parser.add_argument(
        "--sort",
        choices=sorted(SORT_KEYS),
        default="score",
        help="score = combined score (default), fee24 = fees/TVL over 24h, pace = last hour's fees/TVL x 24",
    )
    scan_parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    scan_parser.add_argument(
        "--show-excluded", action="store_true", help="list pools dropped as rug risks (to stderr)"
    )
    scan_parser.set_defaults(func=cmd_scan)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        cfg = load_config(args.config)
    except (OSError, ConfigError, tomllib.TOMLDecodeError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    try:
        return args.func(cfg, args)
    except HttpError as exc:
        print(f"network error: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
