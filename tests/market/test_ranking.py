from tarsky.market.ranking import rank_candidates


def test_ranker_returns_at_most_25_and_is_deterministic(candidate_factory):
    candidates = [
        candidate_factory(
            instrument=candidate_factory().instrument.model_copy(
                update={"symbol": f"C{i}USDT", "base_coin": f"C{i}"}
            ),
            ticker=candidate_factory().ticker.model_copy(update={"symbol": f"C{i}USDT"}),
            pre_score=float(i),
        )
        for i in range(40)
    ]
    first = rank_candidates(candidates, limit=25)
    second = rank_candidates(list(reversed(candidates)), limit=25)
    assert [item.symbol for item in first] == [item.symbol for item in second]
    assert len(first) == 25
    assert first[0].symbol == "C39USDT"


def test_ranker_rewards_liquidity_and_tight_spread(candidate_factory):
    liquid = candidate_factory(pre_score=0, turnover_usdt=10_000_000, spread_bps=2)
    weak = candidate_factory(
        instrument=candidate_factory().instrument.model_copy(
            update={"symbol": "WEAKUSDT", "base_coin": "WEAK"}
        ),
        ticker=candidate_factory().ticker.model_copy(update={"symbol": "WEAKUSDT"}),
        pre_score=0,
        turnover_usdt=1_000_000,
        spread_bps=30,
    )
    assert rank_candidates([weak, liquid], limit=2)[0].symbol == "BTCUSDT"
