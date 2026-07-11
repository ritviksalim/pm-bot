"""Cross-series structural locks: win-in-regulation implies advancing, so
buy ADVANCE YES(T) + GAME NO(T) locks when the combined cost clears fees.
Also covers the two-kind settlement matrix."""

from datetime import date

from arb.detect import find_opportunities
from arb.model import Fixture, Quote, SettlementKind
from arb.paper import PaperLedger

FX = Fixture(match_date=date(2026, 7, 9), team_a="USA", team_b="FRA")


def q(outcome, kind, bid, ask):
    return Quote(venue="kalshi", market_id=f"KX:{kind.value}:{outcome}", fixture=FX,
                 outcome=outcome, kind=kind, yes_bid=bid, yes_ask=ask, ts=0.0)


def structural_quotes():
    # ADVANCE USA ask 40; GAME USA bid 44 -> NO leg costs 56.
    # Cost 96 + fees (kalshi @40 = 2c, @56 = 2c) = 100... need cheaper:
    # ADVANCE USA ask 38: 38 + 56 = 94 + 4 fees = 98 -> 2c edge.
    return [
        q("USA", SettlementKind.ADVANCE_BINARY, 36, 38),
        q("FRA", SettlementKind.ADVANCE_BINARY, 60, 62),
        q("USA", SettlementKind.REGULATION_3WAY, 44, 46),
        q("DRAW", SettlementKind.REGULATION_3WAY, 25, 27),
        q("FRA", SettlementKind.REGULATION_3WAY, 29, 31),
    ]


def test_structural_lock_detected():
    opps = [o for o in find_opportunities(structural_quotes()) if o.kind == "arb_structural"]
    assert len(opps) == 1
    opp = opps[0]
    assert opp.edge_cents == 2
    sides = {(l.side, l.outcome, l.kind) for l in opp.legs}
    assert sides == {
        ("buy_yes", "USA", "advance"),
        ("buy_no", "USA", "3way"),
    }


def ub_quotes():
    # Advance market overpriced vs the game market: P(adv) must be <=
    # P(win reg) + P(tie), so buy GAME YES(USA) 30 + TIE 25 + ADV NO(USA)
    # (100-62=38) = 93 + fees (2+2+2) = 99 -> 1c edge.
    # FRA numbers chosen so no other lock type fires alongside.
    return [
        q("USA", SettlementKind.ADVANCE_BINARY, 62, 64),
        q("FRA", SettlementKind.ADVANCE_BINARY, 36, 40),
        q("USA", SettlementKind.REGULATION_3WAY, 28, 30),
        q("DRAW", SettlementKind.REGULATION_3WAY, 23, 25),
        q("FRA", SettlementKind.REGULATION_3WAY, 44, 48),
    ]


def test_upper_bound_structural_lock_detected():
    opps = find_opportunities(ub_quotes())
    ub = [o for o in opps if o.kind == "arb_structural_ub"]
    assert [o.kind for o in opps if o.kind.startswith("arb")] == ["arb_structural_ub"]
    assert len(ub) == 1
    assert ub[0].edge_cents == 1
    sides = {(l.side, l.outcome, l.kind) for l in ub[0].legs}
    assert sides == {
        ("buy_yes", "USA", "3way"),
        ("buy_yes", "DRAW", "3way"),
        ("buy_no", "USA", "advance"),
    }


def test_upper_bound_lock_needs_all_three_legs():
    quotes = [x for x in ub_quotes() if x.outcome != "DRAW"]  # no TIE ask
    assert [o for o in find_opportunities(quotes) if o.kind == "arb_structural_ub"] == []


def test_upper_bound_lock_settles_at_least_par_in_every_branch(tmp_path):
    ledger = PaperLedger(tmp_path / "p.db", size=100)
    opp = [o for o in find_opportunities(ub_quotes()) if o.kind == "arb_structural_ub"][0]
    ledger.book(opp)
    branches = {
        "win_in_regulation": {"advance": "USA", "3way": "USA"},
        "advance_via_pens": {"advance": "USA", "3way": "DRAW"},
        "eliminated_after_draw": {"advance": "FRA", "3way": "DRAW"},
        "eliminated_in_regulation": {"advance": "FRA", "3way": "FRA"},
    }
    pnls = {name: ledger.preview_settlement("2026-07-09", ["USA", "FRA"], winners)
            for name, winners in branches.items()}
    assert all(p > 0 for p in pnls.values()), pnls
    # tie-then-OTHER-team-advances is this lock's jackpot branch
    assert pnls["eliminated_after_draw"] > pnls["win_in_regulation"]


def test_structural_mirror_never_fires():
    # GAME YES + ADVANCE NO has a zero-payoff branch (lose reg, advance on
    # pens is impossible for the OTHER leg combo... the mirror is not a lock)
    # -> even absurdly cheap mirror prices must not fire as structural.
    quotes = [
        q("USA", SettlementKind.ADVANCE_BINARY, 90, 92),  # ADV NO cheap (8)
        q("USA", SettlementKind.REGULATION_3WAY, 3, 5),   # GAME YES cheap
    ]
    assert [o for o in find_opportunities(quotes) if o.kind == "arb_structural"] == []


def test_structural_requires_both_series_sides():
    quotes = [
        q("USA", SettlementKind.ADVANCE_BINARY, 36, 38),  # no GAME quote at all
    ]
    assert [o for o in find_opportunities(quotes) if o.kind == "arb_structural"] == []


def test_structural_settles_at_least_par_in_every_branch(tmp_path):
    ledger = PaperLedger(tmp_path / "p.db", size=100)
    opp = [o for o in find_opportunities(structural_quotes()) if o.kind == "arb_structural"][0]
    ledger.book(opp)
    teams = ["USA", "FRA"]
    branches = {
        "win_in_regulation": {"advance": "USA", "3way": "USA"},
        "advance_via_pens": {"advance": "USA", "3way": "DRAW"},
        "eliminated_after_draw": {"advance": "FRA", "3way": "DRAW"},
        "eliminated_in_regulation": {"advance": "FRA", "3way": "FRA"},
    }
    pnls = {name: ledger.preview_settlement("2026-07-09", teams, winners)
            for name, winners in branches.items()}
    assert all(p > 0 for p in pnls.values()), pnls  # a true lock
    # via-pens branch pays double on the GAME NO leg
    assert pnls["advance_via_pens"] > pnls["win_in_regulation"]


def test_settle_requires_result_for_every_leg_kind(tmp_path):
    ledger = PaperLedger(tmp_path / "p.db", size=100)
    opp = [o for o in find_opportunities(structural_quotes()) if o.kind == "arb_structural"][0]
    ledger.book(opp)
    try:
        ledger.settle("2026-07-09", ["USA", "FRA"], {"advance": "USA"})  # missing 3way
        raised = False
    except ValueError:
        raised = True
    assert raised


def test_auto_settle_uses_per_market_results(tmp_path):
    ledger = PaperLedger(tmp_path / "p.db", size=100)
    opp = [o for o in find_opportunities(structural_quotes()) if o.kind == "arb_structural"][0]
    ledger.book(opp)
    # USA advances via pens: ADVANCE-USA settles yes, GAME-USA settles no.
    results = {"KX:advance:USA": "yes", "KX:3way:USA": "no"}
    n = ledger.settle_auto(lambda ticker: results.get(ticker))
    assert n == 1
    rep = ledger.report()
    assert rep["settled_trades"] == 1
    assert rep["total_pnl_cents"] > 0


def test_auto_settle_waits_for_unsettled_markets(tmp_path):
    ledger = PaperLedger(tmp_path / "p.db", size=100)
    opp = [o for o in find_opportunities(structural_quotes()) if o.kind == "arb_structural"][0]
    ledger.book(opp)
    n = ledger.settle_auto(lambda ticker: None)  # nothing settled yet
    assert n == 0
    assert ledger.report()["open_trades"] == 1
