from tarsky.agents.selector import EngineSelector
from tarsky.domain.models import Side


def test_dominant_qualified_engine_is_selected_alone(signal_factory):
    result = EngineSelector().select(
        [
            signal_factory("milk", "long", 0.8),
            signal_factory("krieg", "long", 0.6),
        ],
        weights={"milk": 0.8, "krieg": 0.2},
        sample_counts={"milk": 50, "krieg": 50},
    )

    assert result.selected_engine_ids == ("milk",)
    assert result.side is Side.LONG


def test_conflicting_weighted_votes_can_abstain(signal_factory):
    result = EngineSelector().select(
        [
            signal_factory("milk", "long", 0.7),
            signal_factory("krieg", "short", 0.7),
        ],
        weights={"milk": 0.5, "krieg": 0.5},
        sample_counts={"milk": 40, "krieg": 40},
    )

    assert result.side is Side.FLAT
    assert result.abstain_reason == "directional_consensus"


def test_cold_start_uses_equal_weights(signal_factory):
    result = EngineSelector().select(
        [
            signal_factory("milk", "long", 0.8),
            signal_factory("blitz", "long", 0.6),
        ]
    )

    assert result.side is Side.LONG
    assert result.weights == {"milk": 0.5, "blitz": 0.5}
