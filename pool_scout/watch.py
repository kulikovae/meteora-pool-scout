"""Watch mode: re-scan on an interval and send an alert when a pool heats up.

A pool triggers an alert when its score, fee pace and volume momentum all pass the
[watch] thresholds. Each pool is alerted at most once per cooldown window; the
timestamps live in a small JSON state file so restarts don't re-send old alerts.
"""
from __future__ import annotations

import html
import json
import time
from pathlib import Path
from typing import Callable, Iterable

from .bins import bins_for_drop, parse_drop
from .config import Config, WatchConfig
from .fmt import hours, pct, signed_pct, usd
from .http import HttpError
from .meteora import pool_url
from .pipeline import ScanResult, scan
from .scoring import ScoredPool, momentum
from .telegram import TelegramError

Notify = Callable[[str], None]
Scanner = Callable[..., ScanResult]


class State:
    """Last alert time per pool address, optionally persisted to a JSON file."""

    def __init__(self, path: str | Path | None = None, alerts: dict[str, float] | None = None):
        self.path = Path(path) if path else None
        self.alerts: dict[str, float] = dict(alerts or {})

    @classmethod
    def load(cls, path: str | Path | None) -> "State":
        if path and Path(path).is_file():
            try:
                data = json.loads(Path(path).read_text())
                alerts = {str(k): float(v) for k, v in data.get("alerts", {}).items()}
                return cls(path, alerts)
            except (ValueError, AttributeError, TypeError):
                pass  # corrupted state: start fresh rather than crash the watcher
        return cls(path)

    def save(self) -> None:
        if self.path:
            self.path.write_text(json.dumps({"alerts": self.alerts}, indent=2, sort_keys=True))

    def in_cooldown(self, address: str, now: float, cooldown_hours: float) -> bool:
        last = self.alerts.get(address)
        return last is not None and now - last < cooldown_hours * 3600

    def mark(self, address: str, now: float) -> None:
        self.alerts[address] = now

    def prune(self, now: float, keep_hours: float) -> None:
        self.alerts = {a: t for a, t in self.alerts.items() if now - t < keep_hours * 3600}


def is_alert(scored: ScoredPool, cfg: WatchConfig) -> bool:
    return (
        scored.score >= cfg.min_score
        and scored.pool.fee_pace() >= cfg.min_fee_pace
        and momentum(scored.pool) >= cfg.min_momentum
    )


def select_alerts(pools: Iterable[ScoredPool], cfg: WatchConfig, state: State, now: float) -> list[ScoredPool]:
    hits = [
        s
        for s in pools
        if is_alert(s, cfg) and not state.in_cooldown(s.pool.address, now, cfg.cooldown_hours)
    ]
    return hits[: cfg.max_alerts]


def format_alert(scored: ScoredPool, cfg: WatchConfig, now: float) -> str:
    """Telegram HTML message for one pool."""
    pool = scored.pool
    esc = html.escape
    ladder = " · ".join(
        f"-{d:g}% → {bins_for_drop(pool.bin_step, parse_drop(d))}" for d in cfg.drops
    ) if pool.bin_step > 0 else "n/a"
    lines = [
        f"🔥 <b>{esc(pool.name)}</b> · score {scored.score:.0f}",
        f"Fee pace {pct(pool.fee_pace())}/day · 24h {pct(pool.fee_yield('24h'))} · volume {momentum(pool):.1f}x",
        f"TVL {usd(pool.tvl)} · MCap {usd(scored.market_cap) if scored.market_cap else '-'}"
        f" · 1h {signed_pct(scored.price_change_h1)} · age {hours(scored.age_hours(now))}",
        f"Bin step {pool.bin_step} · Bid-Ask bins: {ladder}",
    ]
    if scored.flags:
        lines.append(f"Flags: {esc(', '.join(scored.flags))}")
    lines.append(pool_url(pool.address))
    return "\n".join(lines)


def run_once(
    cfg: Config,
    *,
    notify: Notify,
    state: State,
    now: float | None = None,
    scanner: Scanner = scan,
) -> list[ScoredPool]:
    """One scan + alert round. Returns the pools that were alerted."""
    now = time.time() if now is None else now
    result = scanner(cfg, sort="score", now=now)
    alerts = select_alerts(result.pools, cfg.watch, state, now)
    for scored in alerts:
        notify(format_alert(scored, cfg.watch, now))
        state.mark(scored.pool.address, now)
    state.prune(now, keep_hours=max(cfg.watch.cooldown_hours, 1) * 4)
    state.save()
    return alerts


def run_forever(
    cfg: Config,
    *,
    notify: Notify,
    state: State,
    rounds: int | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.time,
    log: Callable[[str], None] = print,
    scanner: Scanner = scan,
) -> None:
    """Repeat run_once every interval. Network errors are logged, not fatal."""
    done = 0
    while rounds is None or done < rounds:
        started = clock()
        try:
            alerts = run_once(cfg, notify=notify, state=state, now=started, scanner=scanner)
            log(f"[{time.strftime('%H:%M:%S', time.localtime(started))}] {len(alerts)} alert(s)")
        except HttpError as exc:
            log(f"scan failed, retrying next round: {exc}")
        except TelegramError as exc:
            log(f"alert not delivered, will retry next round: {exc}")
        done += 1
        if rounds is None or done < rounds:
            sleep(max(0.0, cfg.watch.interval_minutes * 60 - (clock() - started)))
