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

# Signatures shared by the real helpers and the fakes used in tests
GetJson = Callable[..., Any]  # (url, params=None) -> parsed JSON
PostJson = Callable[..., Any]  # (url, body) -> parsed JSON


class HttpError(RuntimeError):
    def __init__(self, url: str, status: int | None, message: str):
        detail = f"HTTP {status} {message}" if status is not None else message
        super().__init__(f"{url}: {detail}")
        self.url = url
        self.status = status


def build_url(base: str, params: Mapping[str, Any] | None = None) -> str:
    clean = {k: v for k, v in (params or {}).items() if v is not None}
    return f"{base}?{urllib.parse.urlencode(clean)}" if clean else base


def _request(
    url: str,
    *,
    body: Any = None,
    timeout: float = 15.0,
    retries: int = 3,
    backoff: float = 1.5,
) -> Any:
    """Send a GET (or a JSON POST when `body` is given), decode the JSON reply.

    Rate limits (429) and 5xx answers are retried with exponential backoff.
    """
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)

    last_error: HttpError | None = None
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_error = HttpError(url, exc.code, str(exc.reason))
            if exc.code not in RETRY_STATUSES:
                raise last_error from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = HttpError(url, None, str(getattr(exc, "reason", exc)))
        if attempt < retries:
            time.sleep(backoff * (2**attempt))
    assert last_error is not None
    raise last_error


def get_json(url: str, params: Mapping[str, Any] | None = None, **kwargs: Any) -> Any:
    """GET a URL (with optional query params) and decode the JSON body."""
    return _request(build_url(url, params), **kwargs)


def post_json(url: str, body: Any, **kwargs: Any) -> Any:
    """POST a JSON body and decode the JSON reply."""
    return _request(url, body=body, **kwargs)
