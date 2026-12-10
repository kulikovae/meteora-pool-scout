"""Command-line interface: pool-scout <command> [options]."""
from __future__ import annotations

import argparse
import json
import sys
import tomllib
from dataclasses import asdict
from typing import Sequence

from . import __version__
from .config import Config, ConfigError, load_config
from .fmt import pct, short_addr, table, usd
from .http import HttpError
from .meteora import Pool, pool_url
from .pipeline import find_pools

SORT_KEYS = {
    "fee24": lambda p: p.fee_yield("24h"),
    "pace": lambda p: p.fee_pace(),
}


def _add_scan_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--quote", help="quote token: SOL, USDC, USDT, ANY or a mint (default: SOL)")
    parser.add_argument("--min-tvl", type=float, help="minimum pool TVL in USD")
    parser.add_argument("--min-volume", dest="min_volume_24h", type=float, help="minimum 24h volume in USD")
    parser.add_argument(
        "--bin-step", type=int, action="append", help="only these bin steps (repeatable)"
    )
    parser.add_argument("--pages", type=int, help="API pages to fetch")
    parser.add_argument("--top", type=int, help="how many pools to show")


def _apply_scan_overrides(cfg: Config, args: argparse.Namespace) -> None:
    for name in ("quote", "min_tvl", "min_volume_24h", "pages", "top"):
        value = getattr(args, name, None)
        if value is not None:
            setattr(cfg.scan, name, value)
    if getattr(args, "bin_step", None):
        cfg.scan.bin_steps = args.bin_step


def render_pools(pools: Sequence[Pool]) -> str:
    headers = ["#", "Pair", "Step", "Fee", "TVL", "Vol 24h", "Fees 24h", "Fee/TVL 24h", "Pace/day", "Pool"]
    rows = [
        [
            i,
            p.name,
            p.bin_step,
            pct(p.base_fee_pct, 2),
            usd(p.tvl),
            usd(p.volume.get("24h")),
            usd(p.fees.get("24h")),
            pct(p.fee_yield("24h")),
            pct(p.fee_pace()),
            short_addr(p.address),
        ]
        for i, p in enumerate(pools, 1)
    ]
    links = "\n".join(f"#{i} {pool_url(p.address)}" for i, p in enumerate(pools, 1))
    return f"{table(headers, rows, align='rlrrrrrrrl')}\n\n{links}"


def cmd_scan(cfg: Config, args: argparse.Namespace) -> int:
    _apply_scan_overrides(cfg, args)
    pools = find_pools(cfg.scan)
    pools.sort(key=SORT_KEYS[args.sort], reverse=True)
    pools = pools[: cfg.scan.top]

    if args.json:
        print(json.dumps([asdict(p) for p in pools], indent=2))
    elif not pools:
        print("No pools matched the filters.", file=sys.stderr)
    else:
        print(render_pools(pools))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pool-scout",
        description="Find high-fee Meteora DLMM pools on Solana (read-only, no wallet).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", help="TOML config file (default: ./pool-scout.toml if present)")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="list pools with the best fee yield")
    _add_scan_args(scan)
    scan.add_argument(
        "--sort",
        choices=sorted(SORT_KEYS),
        default="fee24",
        help="fee24 = fees/TVL over 24h, pace = last hour's fees/TVL x 24",
    )
    scan.add_argument("--json", action="store_true", help="print JSON instead of a table")
    scan.set_defaults(func=cmd_scan)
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
