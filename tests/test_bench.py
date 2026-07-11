"""The latency bench must be deterministic and produce the schema the
optimization workflow keys on."""

from bench.latency_bench import run_bench, synth_messages


def test_synth_messages_deterministic_and_valid():
    a = synth_messages(10, 200, seed=7)
    b = synth_messages(10, 200, seed=7)
    assert a == b
    assert len(a) == 200


def test_bench_schema(tmp_path):
    result = run_bench(n_markets=10, n_messages=300, db_path=tmp_path / "b.db")
    stages = result["stages"]
    assert set(stages) == {"parse", "apply", "quotes", "detect", "ledger", "e2e"}
    for s in stages.values():
        assert s["n"] == 300
        assert 0 < s["p50_us"] <= s["p90_us"] <= s["p99_us"]
    shares = [s["p99_share_pct"] for k, s in stages.items() if k != "e2e"]
    assert abs(sum(shares) - 100) < 1.0
