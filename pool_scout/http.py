"""Tiny JSON-over-HTTP helper built on urllib, so the tool has no third-party deps."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Mapping

from . import __version__

USER_AGENT = f"meteora-pool-scout/{__version__}"
RETRY_STATUSES = {429, 500, 502, 503, 504}

# Signature shared by get_json and the fakes used in tests: (url, params=None) -> parsed JSON
GetJson = Callable[..., Any]


class HttpError(RuntimeError):
    def __init__(self, url: str, status: int | None, message: str):
        super().__init__(f"{url}: {status if status is not None else ''} {message}".strip())
        self.url = url
        self.status = status


def build_url(base: str, params: Mapping[str, Any] | None = None) -> str:
    clean = {k: v for k, v in (params or {}).items() if v is not None}
    return f"{base}?{urllib.parse.urlencode(clean)}" if clean else base


def get_json(
    url: str,
    params: Mapping[str, Any] | None = None,
    *,
    timeout: float = 15.0,
    retries: int = 3,
    backoff: float = 1.5,
) -> Any:
    """GET a URL and decode the JSON body, retrying on rate limits and 5xx."""
    full = build_url(url, params)
    request = urllib.request.Request(
        full, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    last_error: HttpError | None = None
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_error = HttpError(full, exc.code, str(exc.reason))
            if exc.code not in RETRY_STATUSES:
                raise last_error from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = HttpError(full, None, str(getattr(exc, "reason", exc)))
        if attempt < retries:
            time.sleep(backoff * (2**attempt))
    assert last_error is not None
    raise last_error
