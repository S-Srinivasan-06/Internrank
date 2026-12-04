"""Durable, aggregate search statistics and the admin authorization check."""
from datetime import datetime, timedelta, timezone
import logging

import httpx
from fastapi import HTTPException

from . import accounts, config

logger = logging.getLogger("internrank.analytics")


def enabled():
    return bool(config.ACCOUNTS and config.SUPABASE_ANALYTICS_SECRET_KEY.startswith("sb_secret_"))


def require_admin(authorization):
    if not enabled():
        raise HTTPException(404, "Admin analytics is disabled.")
    token, owner = accounts.identity(authorization)
    if owner in config.ADMIN_USER_IDS:
        return
    rows = accounts._request("GET", "/rest/v1/account_admin_roles", token,
                             params={"select": "user_id", "user_id": f"eq.{owner}"})
    if not isinstance(rows, list) or not any(row["user_id"] == owner for row in rows):
        raise HTTPException(403, "This account does not have admin access.")


def _request(method, path, **kwargs):
    with httpx.Client(timeout=3) as client:
        response = client.request(method, config.SUPABASE_URL + "/rest/v1/" + path,
                                  headers={"apikey": config.SUPABASE_ANALYTICS_SECRET_KEY}, **kwargs)
        response.raise_for_status()
        return response.json() if response.content else None


def record(expansion, result, duration_ms):
    if not enabled():
        return
    if expansion not in {"llm", "synonym_map", "edited"}:
        expansion = "other"
    event = {
        "expansion_source": expansion,
        "failed": result is None,
        "empty_result": result is not None and not (result["match"] or result["needs_verification"]),
        "browsed": bool(result and result["browse"]),
        "source_warning": bool(result and result["warnings"]),
        "duration_ms": duration_ms,
    }
    try:
        _request("POST", "rpc/record_search_analytics", json=event)
    except httpx.HTTPError:
        logger.warning("Search analytics could not be recorded")


def daily(days):
    since = datetime.now(timezone.utc).date() - timedelta(days=days - 1)
    try:
        return _request("GET", "search_analytics_daily",
                        params={"day": f"gte.{since.isoformat()}", "select": "*", "order": "day.desc,expansion"})
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Analytics storage is unavailable.") from exc
