"""Minimal Telegram Bot API client for alerts.

The bot token is read from the environment and never written to logs or errors:
it is part of the request URL, so failures are re-raised without that URL.
"""
from __future__ import annotations

import os
from typing import Mapping

from .http import HttpError, PostJson
from .http import post_json as _default_post_json

API_URL = "https://api.telegram.org"
TOKEN_ENV = "TELEGRAM_BOT_TOKEN"
CHAT_ENV = "TELEGRAM_CHAT_ID"
MAX_MESSAGE_LEN = 4096


class TelegramError(RuntimeError):
    pass


def credentials_from_env(env: Mapping[str, str] = os.environ) -> tuple[str, str]:
    token, chat_id = env.get(TOKEN_ENV, "").strip(), env.get(CHAT_ENV, "").strip()
    if not token or not chat_id:
        raise TelegramError(f"set {TOKEN_ENV} and {CHAT_ENV} to send Telegram alerts (or use --dry-run)")
    return token, chat_id


def send_message(token: str, chat_id: str, text: str, *, post_json: PostJson | None = None) -> None:
    post = post_json or _default_post_json
    payload = {
        "chat_id": chat_id,
        "text": text[:MAX_MESSAGE_LEN],
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        reply = post(f"{API_URL}/bot{token}/sendMessage", payload)
    except HttpError as exc:
        reason = f"HTTP {exc.status}" if exc.status is not None else "network error"
        raise TelegramError(f"Telegram API request failed ({reason})") from None
    if not isinstance(reply, dict) or not reply.get("ok"):
        description = reply.get("description") if isinstance(reply, dict) else None
        raise TelegramError(f"Telegram API error: {description or 'unknown error'}")
