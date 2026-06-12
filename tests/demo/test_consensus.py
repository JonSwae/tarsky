from tarsky.demo.consensus import DemoConsensus
from tarsky.domain.models import AgentSignal, MarketCategory, Side


def signal(
    agent_id: str,
    side: Side,
    confidence: float,
    *,
    abstain_reason: str | None = None,
) -> AgentSignal:
    return AgentSignal(
        agent_id=agent_id,
        symbol="BTCUSDT",
        category=MarketCategory.LINEAR,
        side=side,
        confidence=confidence,
        generated_at_ms=1,
        abstain_reason=abstain_reason,
    )


def test_two_independent_families_can_approve_short():
    result = DemoConsensus().select(
        [
            signal("milk", Side.SHORT, 0.8),
            signal("blitz", Side.SHORT, 0.7),
            signal("original_tars", Side.LONG, 0.6),
        ]
    )

    assert result.side is Side.SHORT
    assert set(result.engine_families) == {"milk", "blitz"}
    assert result.reason == "independent_family_consensus"


def test_two_independent_families_can_approve_long_symmetrically():
    result = DemoConsensus().select(
        [
            signal("krieg", Side.LONG, 0.75),
            signal("learning_tars", Side.LONG, 0.7),
            signal("milk", Side.SHORT, 0.5),
        ]
    )

    assert result.side is Side.LONG
    assert set(result.engine_families) == {"krieg", "tars"}


def test_original_and_learning_tars_count_as_one_family():
    result = DemoConsensus().select(
        [
            signal("original_tars", Side.LONG, 0.8),
            signal("learning_tars", Side.LONG, 0.9),
        ]
    )

    assert result.side is Side.FLAT
    assert result.reason == "insufficient_independent_families"
    assert result.family_signals["tars"].agent_id == "learning_tars"


def test_single_actionable_engine_cannot_open_demo_position():
    result = DemoConsensus().select(
        [
            signal("milk", Side.SHORT, 0.9),
            signal("krieg", Side.FLAT, 0),
            signal("blitz", Side.FLAT, 0, abstain_reason="engine_error"),
        ]
    )

    assert result.side is Side.FLAT
    assert result.reason == "insufficient_independent_families"


def test_health_degraded_signal_is_excluded():
    result = DemoConsensus().select(
        [
            signal("milk", Side.LONG, 0.8),
            signal("blitz", Side.LONG, 0.9),
        ],
        health={"milk": "ready", "blitz": "degraded"},
    )

    assert result.side is Side.FLAT
    assert result.excluded_agents == ("blitz",)


def test_performance_weights_break_opposed_two_by_two_vote():
    signals = [
        signal("milk", Side.LONG, 0.7),
        signal("krieg", Side.LONG, 0.7),
        signal("blitz", Side.SHORT, 0.7),
        signal("original_tars", Side.SHORT, 0.7),
    ]

    result = DemoConsensus().select(
        signals,
        weights={
            "milk": 0.35,
            "krieg": 0.35,
            "blitz": 0.15,
            "original_tars": 0.15,
        },
    )

    assert result.side is Side.LONG
    assert result.engine_families == ("milk", "krieg")


def test_equal_opposed_consensus_abstains():
    result = DemoConsensus().select(
        [
            signal("milk", Side.LONG, 0.8),
            signal("krieg", Side.LONG, 0.8),
            signal("blitz", Side.SHORT, 0.8),
            signal("original_tars", Side.SHORT, 0.8),
        ]
    )

    assert result.side is Side.FLAT
    assert result.reason == "ambiguous_family_consensus"


def test_unknown_agent_uses_its_own_independent_family():
    result = DemoConsensus().select(
        [
            signal("future_agent", Side.SHORT, 0.8),
            signal("milk", Side.SHORT, 0.7),
        ]
    )

    assert result.side is Side.SHORT
    assert set(result.engine_families) == {"future_agent", "milk"}
