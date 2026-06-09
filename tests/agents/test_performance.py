from tarsky.agents.performance import (
    InMemoryPerformanceRepository,
    PerformanceContext,
    PerformanceService,
)
from tarsky.domain.models import MarketCategory, Side


def test_small_sample_weight_shrinks_to_neutral():
    service = PerformanceService(InMemoryPerformanceRepository())
    context = PerformanceContext(
        category=MarketCategory.LINEAR,
        liquidity_tier="high",
        regime="trend",
        direction=Side.LONG,
    )
    service.record(
        agent_id="milk",
        context=context,
        samples=3,
        net_return=0.40,
        wins=3,
    )

    weight = service.raw_weight_for("milk", context)

    assert 0.9 <= weight <= 1.1


def test_weights_are_normalized_across_engines():
    service = PerformanceService(InMemoryPerformanceRepository())
    context = PerformanceContext(
        category=MarketCategory.SPOT,
        liquidity_tier="medium",
        regime="range",
        direction=Side.LONG,
    )
    service.record("milk", context, samples=50, net_return=0.20, wins=35)
    service.record("blitz", context, samples=50, net_return=-0.10, wins=20)

    weights = service.normalized_weights(["milk", "blitz"], context)

    assert abs(sum(weights.values()) - 1) < 1e-9
    assert weights["milk"] > weights["blitz"]
