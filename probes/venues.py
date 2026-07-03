"""Shared venue constants and World Cup market discovery for the Phase 2 probes.

Scope: FIFA World Cup 2026 match markets, binary win/lose outcomes only.
All access here is public, unauthenticated market data — no accounts, no keys,
no orders (Phase 1 legality gate has not cleared).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import httpx

KALSHI_PROD = "https://api.elections.kalshi.com/trade-api/v2"
KALSHI_DEMO = "https://demo-api.kalshi.co/trade-api/v2"  # docs also cite external-api.demo.kalshi.co
KALSHI_WS = "wss://api.elections.kalshi.com/trade-api/ws/v2"
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
CLOB_WS = "wss://ws-subscriptions-clob.polymarket.com/ws"

# Verified WC-2026 identifiers (research 2026-07-03, see research/phase2/comparison-matrix.md):
# - Kalshi series: KXWCGAME = match result, 3-way event (Team A / Tie / Team B legs,
#   settles at end of regulation); KXWCADVANCE = true binary "team advances" (incl. ET/pens).
# - Polymarket Gamma: tag_id 102232 = "FIFA World Cup".
KALSHI_WC_SERIES = ["KXWCGAME", "KXWCADVANCE"]
GAMMA_WC_TAG_ID = 102232

# Title/ticker patterns that identify World Cup *match* (win/lose) markets, as
# opposed to futures ("to win the World Cup"), props, or totals. Tune after
# inspecting live listings — discovery prints what it matched and why.
WC_TITLE_RE = re.compile(r"world cup", re.IGNORECASE)
MATCH_HINT_RE = re.compile(r"\b(vs\.?|beat|win.*match|advance)\b", re.IGNORECASE)
FUTURES_HINT_RE = re.compile(
    r"(win the|champion|winner of the|to reach|golden boot|top scorer)", re.IGNORECASE
)

USER_AGENT = "pm-bot-phase2-probe/0.1 (read-only research)"


@dataclass
class DiscoveredMarket:
    venue: str
    market_id: str  # Kalshi ticker or Polymarket CLOB token_id
    title: str
    extra: dict = field(default_factory=dict)


def _client(timeout: float = 15.0) -> httpx.Client:
    return httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT})


def discover_wc_markets_kalshi(base: str = KALSHI_PROD, max_pages: int = 5) -> list[DiscoveredMarket]:
    """Fetch open markets in the known WC series (KXWCGAME + KXWCADVANCE).

    Uses only the public GET /markets endpoint. If Kalshi requires auth for
    this (401/403), we report and return empty — do not add keys here.
    """
    found: list[DiscoveredMarket] = []
    with _client() as c:
        for series in KALSHI_WC_SERIES:
            cursor = ""
            for _ in range(max_pages):
                params = {"status": "open", "limit": 1000, "series_ticker": series}
                if cursor:
                    params["cursor"] = cursor
                r = c.get(f"{base}/markets", params=params)
                if r.status_code in (401, 403):
                    print(f"[kalshi] {r.status_code} on public /markets — auth or geo wall; stopping")
                    return found
                r.raise_for_status()
                body = r.json()
                for m in body.get("markets", []):
                    found.append(
                        DiscoveredMarket(
                            venue="kalshi",
                            market_id=m["ticker"],
                            title=m.get("title", ""),
                            extra={
                                "series": series,
                                "event_ticker": m.get("event_ticker"),
                                "close_time": m.get("close_time"),
                                # KXWCADVANCE is the true win/lose binary; KXWCGAME legs
                                # are binaries inside a 3-way (win/tie/lose) event.
                                "is_true_binary": series == "KXWCADVANCE",
                            },
                        )
                    )
                cursor = body.get("cursor") or ""
                if not cursor:
                    break
    return found


def discover_wc_markets_polymarket(max_pages: int = 10) -> list[DiscoveredMarket]:
    """Page open Gamma events under the FIFA World Cup tag (id 102232).

    Falls back to title-regex filtering over top-volume events if the tag
    query returns nothing (tag ids can change; slugs are unreliable).
    Each Gamma market carries two CLOB token ids (YES/NO outcome tokens);
    we record both so the book probes can subscribe to either side.
    """
    found: list[DiscoveredMarket] = []
    with _client() as c:
        for use_tag in (True, False):
            for page in range(max_pages):
                params = {
                    "closed": "false",
                    "order": "volume24hr",
                    "ascending": "false",
                    "limit": 100,
                    "offset": page * 100,
                }
                if use_tag:
                    params["tag_id"] = GAMMA_WC_TAG_ID
                r = c.get(f"{GAMMA}/events", params=params)
                r.raise_for_status()
                events = r.json()
                if not events:
                    break
                for ev in events:
                    text = f"{ev.get('title', '')} {ev.get('slug', '')}"
                    if not use_tag and (not WC_TITLE_RE.search(text) or FUTURES_HINT_RE.search(text)):
                        continue
                    for m in ev.get("markets", []):
                        try:
                            token_ids = json.loads(m.get("clobTokenIds") or "[]")
                        except json.JSONDecodeError:
                            token_ids = []
                        if not token_ids:
                            continue
                        found.append(
                            DiscoveredMarket(
                                venue="polymarket",
                                market_id=token_ids[0],
                                title=m.get("question", ev.get("title", "")),
                                extra={
                                    "event_slug": ev.get("slug"),
                                    "condition_id": m.get("conditionId"),
                                    "all_token_ids": token_ids,
                                    "is_match_like": bool(MATCH_HINT_RE.search(text)),
                                },
                            )
                        )
            if found:  # tag pass worked; skip the regex fallback sweep
                break
    return found
