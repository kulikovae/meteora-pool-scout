"""Shared test helpers: fixtures and a fake HTTP layer (tests never hit the network)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


def dexscreener_handler(url: str, params: dict) -> list:
    """Serve fixture pairs that mention any token address in /tokens/v1/<chain>/<a,b,c>."""
    wanted = set(url.rsplit("/", 1)[-1].split(","))
    return [
        pair
        for pair in load_fixture("dexscreener_pairs.json")
        if {pair["baseToken"]["address"], pair["quoteToken"]["address"]} & wanted
    ]


def rugcheck_handler(url: str, params: dict) -> dict:
    """Serve /v1/tokens/<mint>/report/summary from fixtures; unknown mints get a 404."""
    from pool_scout.http import HttpError

    mint = url.split("/v1/tokens/", 1)[1].split("/", 1)[0]
    summaries = load_fixture("rugcheck_summaries.json")
    if mint not in summaries:
        raise HttpError(url, 404, "Not Found")
    return summaries[mint]


class FakeHttp:
    """Callable stand-in for http.get_json that records calls and routes by URL."""

    def __init__(self, routes: dict[str, Callable[[str, dict], Any] | Any]):
        self.routes = routes
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, url: str, params: dict | None = None, **_: Any) -> Any:
        params = dict(params or {})
        self.calls.append((url, params))
        for prefix, handler in self.routes.items():
            if url.startswith(prefix):
                return handler(url, params) if callable(handler) else handler
        raise AssertionError(f"unexpected request: {url}")
