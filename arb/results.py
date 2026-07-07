"""Kalshi settled-market results for auto-settlement (public, read-only)."""

from __future__ import annotations

import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from probes.venues import KALSHI_PROD, USER_AGENT  # noqa: E402


def fetch_market_result(ticker: str, base: str = KALSHI_PROD) -> str | None:
    """Return "yes"/"no" for a settled Kalshi market, None if not settled
    (or not fetchable). Only meaningful for live-feed trades whose leg
    market_id is a real Kalshi ticker."""
    try:
        r = httpx.get(f"{base}/markets/{ticker}", timeout=10.0,
                      headers={"User-Agent": USER_AGENT})
        if r.status_code != 200:
            return None
        market = r.json().get("market") or {}
        result = market.get("result")
        return result if result in ("yes", "no") else None
    except httpx.HTTPError:
        return None
