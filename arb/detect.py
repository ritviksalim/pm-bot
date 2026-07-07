"""Arbitrage detection over normalized quotes.

Long lock:  buy YES on every outcome of a complete set; profitable when
            sum(best asks) + taker fees < 100c (exactly one outcome pays 100).
Short lock: buy NO on every outcome (sell each YES at bid); profitable when
            sum(best bids) > 100c + taker fees on the NO legs.
Structural: winning in regulation implies advancing, so for any team T
            buy ADVANCE YES(T) + GAME NO(T); every branch pays >= 100c
            (win-reg: 100+0, advance via ET/pens: 100+100, out: 0+100).
            Lock when ask_adv + (100 - bid_game) + fees < 100c. The mirror
            direction has a zero-payoff branch and is never a lock.
Discrepancy: same outcome quoted on 2+ venues with mid gap >= threshold but
            no executable lock — logged as signal, never booked as arb.

Edges are per contract, net of fees, computed at count=1 (venues' ceil
rounding makes per-contract fees the conservative unit).
"""

from __future__ import annotations

from arb.fees import taker_fee_cents
from arb.model import Leg, Opportunity, Quote, SettlementKind
from arb.pairing import group_quotes


def find_opportunities(
    quotes: list[Quote],
    discrepancy_threshold_cents: int = 3,
) -> list[Opportunity]:
    opps: list[Opportunity] = []
    opps.extend(_structural_locks(quotes))
    for (_, kind), group in group_quotes(quotes).items():
        fixture = group[0].fixture
        expected = fixture.expected_outcomes(kind)
        ts = max(q.ts for q in group)

        best_ask: dict[str, Quote] = {}
        best_bid: dict[str, Quote] = {}
        for q in group:
            if q.yes_ask is not None:
                cur = best_ask.get(q.outcome)
                if cur is None or q.yes_ask < cur.yes_ask:
                    best_ask[q.outcome] = q
            if q.yes_bid is not None:
                cur = best_bid.get(q.outcome)
                if cur is None or q.yes_bid > cur.yes_bid:
                    best_bid[q.outcome] = q

        # Long lock — needs an executable ask on every outcome.
        if set(best_ask) == set(expected):
            legs = tuple(
                Leg(
                    venue=q.venue,
                    market_id=q.market_id,
                    outcome=q.outcome,
                    side="buy_yes",
                    price_cents=q.yes_ask,
                    fee_cents_per_contract=taker_fee_cents(q.venue, q.yes_ask, 1),
                    kind=kind.value,
                )
                for q in best_ask.values()
            )
            cost = sum(l.price_cents for l in legs)
            fees = sum(l.fee_cents_per_contract for l in legs)
            edge = 100 - cost - fees
            if edge > 0:
                opps.append(Opportunity("arb_long", fixture, kind, legs, edge, fees, ts))

        # Short lock — sell every outcome = buy NO at (100 - bid) each.
        if set(best_bid) == set(expected):
            legs = tuple(
                Leg(
                    venue=q.venue,
                    market_id=q.market_id,
                    outcome=q.outcome,
                    side="buy_no",
                    price_cents=100 - q.yes_bid,
                    fee_cents_per_contract=taker_fee_cents(q.venue, 100 - q.yes_bid, 1),
                    kind=kind.value,
                )
                for q in best_bid.values()
            )
            # n outcomes: NO legs cost sum(100-bid), payoff (n-1)*100.
            fees = sum(l.fee_cents_per_contract for l in legs)
            edge = sum(q.yes_bid for q in best_bid.values()) - 100 - fees
            if edge > 0:
                opps.append(Opportunity("arb_short", fixture, kind, legs, edge, fees, ts))

        # Discrepancy alerts per outcome across venues (mid-gap, gross).
        by_outcome: dict[str, list[Quote]] = {}
        for q in group:
            if q.mid is not None:
                by_outcome.setdefault(q.outcome, []).append(q)
        for outcome, qs in by_outcome.items():
            if len({q.venue for q in qs}) < 2:
                continue
            lo = min(qs, key=lambda q: q.mid)
            hi = max(qs, key=lambda q: q.mid)
            gap = round(hi.mid - lo.mid)
            if lo.venue != hi.venue and gap >= discrepancy_threshold_cents:
                legs = (
                    Leg(lo.venue, lo.market_id, outcome, "buy_yes", lo.yes_ask, 0, kind.value),
                    Leg(hi.venue, hi.market_id, outcome, "buy_no", 100 - hi.yes_bid, 0, kind.value),
                )
                opps.append(Opportunity("discrepancy", fixture, kind, legs, gap, 0, ts))
    return opps


def _structural_locks(quotes: list[Quote]) -> list[Opportunity]:
    """ADVANCE YES(T) + GAME NO(T) locks per fixture/team, across whatever
    venues quote the two series (in practice: within Kalshi)."""
    opps: list[Opportunity] = []
    by_fixture: dict[str, list[Quote]] = {}
    for q in quotes:
        by_fixture.setdefault(q.fixture.key(), []).append(q)

    for group in by_fixture.values():
        fixture = group[0].fixture
        for team in fixture.teams():
            adv = min(
                (q for q in group
                 if q.kind is SettlementKind.ADVANCE_BINARY
                 and q.outcome == team and q.yes_ask is not None),
                key=lambda q: q.yes_ask, default=None,
            )
            game = max(
                (q for q in group
                 if q.kind is SettlementKind.REGULATION_3WAY
                 and q.outcome == team and q.yes_bid is not None),
                key=lambda q: q.yes_bid, default=None,
            )
            if adv is None or game is None:
                continue
            no_price = 100 - game.yes_bid
            legs = (
                Leg(adv.venue, adv.market_id, team, "buy_yes", adv.yes_ask,
                    taker_fee_cents(adv.venue, adv.yes_ask, 1),
                    SettlementKind.ADVANCE_BINARY.value),
                Leg(game.venue, game.market_id, team, "buy_no", no_price,
                    taker_fee_cents(game.venue, no_price, 1),
                    SettlementKind.REGULATION_3WAY.value),
            )
            fees = sum(l.fee_cents_per_contract for l in legs)
            # Minimum payoff across branches is 100c (win-reg / eliminated);
            # the advance-via-pens branch pays 200c — pure upside, ignored
            # for the lock threshold.
            edge = 100 - (adv.yes_ask + no_price) - fees
            if edge > 0:
                opps.append(Opportunity(
                    "arb_structural", fixture, SettlementKind.ADVANCE_BINARY,
                    legs, edge, fees, max(adv.ts, game.ts),
                ))
    return opps
