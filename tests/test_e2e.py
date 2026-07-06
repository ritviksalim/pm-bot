"""End-to-end: scan two feeds with a planted arb -> one booked paper trade."""

import json
import subprocess
import sys


def test_scan_once_with_planted_arb(tmp_path):
    kalshi_csv = tmp_path / "kalshi.csv"
    kalshi_csv.write_text(
        "date,team_a,team_b,outcome,kind,yes_bid,yes_ask\n"
        "2026-07-06,USA,BEL,USA,advance,60,62\n"
        "2026-07-06,USA,BEL,BEL,advance,36,38\n"
    )
    rh_csv = tmp_path / "rh.csv"
    rh_csv.write_text(
        "date,team_a,team_b,outcome,kind,yes_bid,yes_ask\n"
        "2026-07-06,USA,BEL,USA,advance,63,65\n"
        "2026-07-06,USA,BEL,BEL,advance,28,30\n"
    )
    db = tmp_path / "paper.db"

    run = lambda *args: subprocess.run(
        [sys.executable, "-m", "arb", *args, "--db", str(db)],
        capture_output=True, text=True, cwd="/home/user/repo",
    )

    scan = run("scan", "--once", "--kalshi-csv", str(kalshi_csv), "--rh-csv", str(rh_csv))
    assert scan.returncode == 0, scan.stderr
    assert "arb_long" in scan.stdout

    settle = run("settle", "2026-07-06", "USA", "BEL", "--winner", "USA")
    assert settle.returncode == 0, settle.stderr

    report = run("report", "--json")
    assert report.returncode == 0, report.stderr
    rep = json.loads(report.stdout)
    assert rep["settled_trades"] == 1
    assert rep["total_pnl_cents"] > 0
