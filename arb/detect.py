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

from functools import lru_cache

from arb.fees import taker_fee_cents
from arb.model import DRAW, Leg, Opportunity, Quote, SettlementKind
from arb.pairing import group_quotes

# Venues whose prices are data only, never programmatically tradeable
# (fixed-odds sportsbooks surfaced via The Odds API). They may raise a
# cross-venue *discrepancy* signal against an executable venue, but must
# never become a leg of a booked lock.
_SIGNAL_VENUE_PREFIX = "odds:"


def _executable(q: Quote) -> bool:
    return not q.venue.startswith(_SIGNAL_VENUE_PREFIX)


@lru_cache(maxsize=None)
def _fee1(venue: str, price_cents: int) -> int:
    """Cached count=1 taker fee — pure in (venue, price), and the hot path
    evaluates every lock at count=1 (see module docstring)."""
    return taker_fee_cents(venue, price_cents, 1)


def _maker_fee1(venue: str, price_cents: int) -> int:
    """Maker fee for a resting order: $0 on Kalshi general markets
    (fees.kalshi_maker_fee_cents); other venues fall back to the taker fee —
    overstating fees can only hide marginal signals, never invent them."""
    return 0 if venue == "kalshi" else _fee1(venue, price_cents)


def _max_size(leg_qtys) -> int | None:
    """Contracts executable at the quoted best levels: min across legs,
    floored; None as soon as any leg's feed carries no depth."""
    smallest = None
    for qty in leg_qtys:
        if qty is None:
            return None
        if smallest is None or qty < smallest:
            smallest = qty
    return None if smallest is None else int(smallest)


def find_opportunities(
    quotes: list[Quote],
    discrepancy_threshold_cents: int = 3,
    cross_venue_only: bool = False,
) -> list[Opportunity]:
    """Detect locks (net-of-fee) and cross-venue discrepancy signals.

    Locks are built only from executable venues (`odds:*` sportsbook prices
    are signal-only and never a leg). With `cross_venue_only=True` the result
    keeps only inter-book opportunities — every single-venue (intra-book) lock
    is dropped."""
    opps: list[Opportunity] = []
    opps.extend(_structural_locks([q for q in quotes if _executable(q)]))
    for (_, kind), group in group_quotes(quotes).items():
        fixture = group[0].fixture
        expected = fixture.expected_outcomes(kind)
        ts = max(q.ts for q in group)

        best_ask: dict[str, Quote] = {}
        best_bid: dict[str, Quote] = {}
        for q in group:
            if not _executable(q):
                continue  # signal-only venues feed discrepancy, not locks
            if q.yes_ask is not None:
                cur = best_ask.get(q.outcome)
                if cur is None or q.yes_ask < cur.yes_ask:
                    best_ask[q.outcome] = q
            if q.yes_bid is not None:
                cur = best_bid.get(q.outcome)
                if cur is None or q.yes_bid > cur.yes_bid:
                    best_bid[q.outcome] = q

        # Long lock — needs an executable ask on every outcome. Fees are
        # non-negative, so cost >= 100 can never lock; legs are only
        # materialized once the exact edge is known positive.
        long_fired = False
        if set(best_ask) == set(expected):
            cost = sum(q.yes_ask for q in best_ask.values())
            if cost < 100:
                fees = sum(_fee1(q.venue, q.yes_ask) for q in best_ask.values())
                edge = 100 - cost - fees
                if edge > 0:
                    legs = tuple(
                        Leg(
                            venue=q.venue,
                            market_id=q.market_id,
                            outcome=q.outcome,
                            side="buy_yes",
                            price_cents=q.yes_ask,
                            fee_cents_per_contract=_fee1(q.venue, q.yes_ask),
                            kind=kind.value,
                        )
                        for q in best_ask.values()
                    )
                    opps.append(Opportunity(
                        "arb_long", fixture, kind, legs, edge, fees, ts,
                        max_size=_max_size(q.yes_ask_qty for q in best_ask.values())))
                    long_fired = True

        # Short lock — sell every outcome = buy NO at (100 - bid) each.
        # n outcomes: NO legs cost sum(100-bid), payoff (n-1)*100, so a
        # lock needs sum(bids) > 100 even before fees.
        if set(best_bid) == set(expected):
            proceeds = sum(q.yes_bid for q in best_bid.values())
            if proceeds > 100:
                fees = sum(_fee1(q.venue, 100 - q.yes_bid) for q in best_bid.values())
                edge = proceeds - 100 - fees
                if edge > 0:
                    legs = tuple(
                        Leg(
                            venue=q.venue,
                            market_id=q.market_id,
                            outcome=q.outcome,
                            side="buy_no",
                            price_cents=100 - q.yes_bid,
                            fee_cents_per_contract=_fee1(q.venue, 100 - q.yes_bid),
                            kind=kind.value,
                        )
                        for q in best_bid.values()
                    )
                    opps.append(Opportunity(
                        "arb_short", fixture, kind, legs, edge, fees, ts,
                        max_size=_max_size(q.yes_bid_qty for q in best_bid.values())))

        # Maker-legged near-lock: no taker arb, but the long set locks if ONE
        # leg rests at bid+1 (maker fee applies; $0 on Kalshi) and fills.
        # Signal only — resting carries leg risk, so it is never booked as an
        # arb; the paper ledger tracks it as a fill-or-expire trial.
        if (not long_fired and set(best_ask) == set(expected)
                and set(best_bid) == set(expected)):
            best = None  # (edge, rest_outcome, rest_price, fees)
            for rest_o in expected:
                rest_price = best_bid[rest_o].yes_bid + 1
                if rest_price >= best_ask[rest_o].yes_ask:
                    continue  # spread too tight to improve on the ask
                cost = rest_price + sum(
                    q.yes_ask for o, q in best_ask.items() if o != rest_o)
                if cost >= 100:
                    continue
                fees = (_maker_fee1(best_bid[rest_o].venue, rest_price)
                        + sum(_fee1(q.venue, q.yes_ask)
                              for o, q in best_ask.items() if o != rest_o))
                edge = 100 - cost - fees
                if edge > 0 and (best is None or edge > best[0]):
                    best = (edge, rest_o, rest_price, fees)
            if best is not None:
                edge, rest_o, rest_price, fees = best
                rest_q = best_bid[rest_o]
                legs = (Leg(rest_q.venue, rest_q.market_id, rest_o, "buy_yes",
                            rest_price, _maker_fee1(rest_q.venue, rest_price),
                            kind.value, role="maker_rest"),) + tuple(
                    Leg(q.venue, q.market_id, o, "buy_yes", q.yes_ask,
                        _fee1(q.venue, q.yes_ask), kind.value)
                    for o, q in best_ask.items() if o != rest_o)
                opps.append(Opportunity(
                    "maker_near_lock", fixture, kind, legs, edge, fees, ts))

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

    if cross_venue_only:
        # Inter-book only: drop any opportunity whose legs sit on one venue.
        opps = [o for o in opps if len({l.venue for l in o.legs}) >= 2]
    return opps


def _structural_locks(quotes: list[Quote]) -> list[Opportunity]:
    """Cross-series locks per fixture/team, both sides of the constraint
    P(win reg) <= P(advance) <= P(win reg) + P(tie):
      lower bound violated -> ADVANCE YES(T) + GAME NO(T)  ("arb_structural")
      upper bound violated -> GAME YES(T) + TIE + ADVANCE NO(T)
                              ("arb_structural_ub"; branches pay 100/100/200/100)
    Across whatever venues quote the two series (in practice: within Kalshi)."""
    opps: list[Opportunity] = []
    by_fixture: dict[str, list[Quote]] = {}
    for q in quotes:
        by_fixture.setdefault(q.fixture.key(), []).append(q)

    for group in by_fixture.values():
        fixture = group[0].fixture
        tie = min(
            (q for q in group
             if q.kind is SettlementKind.REGULATION_3WAY
             and q.outcome == DRAW and q.yes_ask is not None),
            key=lambda q: q.yes_ask, default=None,
        )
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
            if adv is not None and game is not None:
                no_price = 100 - game.yes_bid
                # Fees are non-negative, so cost >= 100 can never lock.
                if adv.yes_ask + no_price < 100:
                    fees = _fee1(adv.venue, adv.yes_ask) + _fee1(game.venue, no_price)
                    # Minimum payoff across branches is 100c (win-reg /
                    # eliminated); the advance-via-pens branch pays 200c —
                    # pure upside, ignored for the lock threshold.
                    edge = 100 - (adv.yes_ask + no_price) - fees
                    if edge > 0:
                        legs = (
                            Leg(adv.venue, adv.market_id, team, "buy_yes", adv.yes_ask,
                                _fee1(adv.venue, adv.yes_ask),
                                SettlementKind.ADVANCE_BINARY.value),
                            Leg(game.venue, game.market_id, team, "buy_no", no_price,
                                _fee1(game.venue, no_price),
                                SettlementKind.REGULATION_3WAY.value),
                        )
                        opps.append(Opportunity(
                            "arb_structural", fixture, SettlementKind.ADVANCE_BINARY,
                            legs, edge, fees, max(adv.ts, game.ts),
                            max_size=_max_size((adv.yes_ask_qty, game.yes_bid_qty)),
                        ))

            # Upper bound: advance overpriced. Buy GAME YES(T) + TIE +
            # ADVANCE NO(T); payoffs: T wins reg 100, tie&T advances 100,
            # tie&other advances 200 (jackpot), other wins reg 100.
            adv_bid = max(
                (q for q in group
                 if q.kind is SettlementKind.ADVANCE_BINARY
                 and q.outcome == team and q.yes_bid is not None),
                key=lambda q: q.yes_bid, default=None,
            )
            game_ask = min(
                (q for q in group
                 if q.kind is SettlementKind.REGULATION_3WAY
                 and q.outcome == team and q.yes_ask is not None),
                key=lambda q: q.yes_ask, default=None,
            )
            if adv_bid is None or game_ask is None or tie is None:
                continue
            adv_no_price = 100 - adv_bid.yes_bid
            cost = game_ask.yes_ask + tie.yes_ask + adv_no_price
            if cost >= 100:
                continue
            fees = (_fee1(game_ask.venue, game_ask.yes_ask)
                    + _fee1(tie.venue, tie.yes_ask)
                    + _fee1(adv_bid.venue, adv_no_price))
            edge = 100 - cost - fees
            if edge > 0:
                legs = (
                    Leg(game_ask.venue, game_ask.market_id, team, "buy_yes",
                        game_ask.yes_ask, _fee1(game_ask.venue, game_ask.yes_ask),
                        SettlementKind.REGULATION_3WAY.value),
                    Leg(tie.venue, tie.market_id, DRAW, "buy_yes",
                        tie.yes_ask, _fee1(tie.venue, tie.yes_ask),
                        SettlementKind.REGULATION_3WAY.value),
                    Leg(adv_bid.venue, adv_bid.market_id, team, "buy_no",
                        adv_no_price, _fee1(adv_bid.venue, adv_no_price),
                        SettlementKind.ADVANCE_BINARY.value),
                )
                opps.append(Opportunity(
                    "arb_structural_ub", fixture, SettlementKind.ADVANCE_BINARY,
                    legs, edge, fees, max(game_ask.ts, tie.ts, adv_bid.ts),
                    max_size=_max_size((game_ask.yes_ask_qty, tie.yes_ask_qty,
                                        adv_bid.yes_bid_qty)),
                ))
    return opps
