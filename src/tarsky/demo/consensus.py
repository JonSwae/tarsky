from __future__ import annotations

from collections.abc import Iterable, Mapping

from tarsky.demo.models import DemoConsensusResult
from tarsky.domain.models import AgentSignal, Side


ENGINE_FAMILY = {
    "milk": "milk",
    "krieg": "krieg",
    "blitz": "blitz",
    "original_tars": "tars",
    "learning_tars": "tars",
}


class DemoConsensus:
    def __init__(self, *, minimum_families: int = 2) -> None:
        if minimum_families < 2:
            raise ValueError("demo consensus requires at least two families")
        self.minimum_families = minimum_families

    def select(
        self,
        signals: Iterable[AgentSignal],
        *,
        weights: Mapping[str, float] | None = None,
        health: Mapping[str, str] | None = None,
    ) -> DemoConsensusResult:
        supplied_weights = weights or {}
        supplied_health = health or {}
        family_signals: dict[str, AgentSignal] = {}
        excluded: list[str] = []

        for signal in signals:
            if (
                signal.abstain_reason
                or supplied_health.get(signal.agent_id, "ready") != "ready"
            ):
                excluded.append(signal.agent_id)
                continue
            if signal.side is Side.FLAT:
                continue
            family = ENGINE_FAMILY.get(signal.agent_id, signal.agent_id)
            current = family_signals.get(family)
            if current is None or self._strength(
                signal, supplied_weights
            ) > self._strength(current, supplied_weights):
                family_signals[family] = signal

        directional = {
            Side.LONG: [
                (family, signal)
                for family, signal in family_signals.items()
                if signal.side is Side.LONG
            ],
            Side.SHORT: [
                (family, signal)
                for family, signal in family_signals.items()
                if signal.side is Side.SHORT
            ],
        }
        eligible = {
            side: values
            for side, values in directional.items()
            if len(values) >= self.minimum_families
        }
        if not eligible:
            return self._flat(
                family_signals,
                excluded,
                "insufficient_independent_families",
            )

        scores = {
            side: sum(
                self._strength(signal, supplied_weights)
                for _, signal in values
            )
            for side, values in eligible.items()
        }
        if len(scores) == 2:
            long_score = scores[Side.LONG]
            short_score = scores[Side.SHORT]
            if abs(long_score - short_score) <= 1e-12:
                return self._flat(
                    family_signals,
                    excluded,
                    "ambiguous_family_consensus",
                )

        winning_side = max(
            scores,
            key=lambda side: (scores[side], side.value),
        )
        winners = eligible[winning_side]
        total_weight = sum(
            self._weight(signal, supplied_weights)
            for _, signal in winners
        )
        confidence = (
            sum(
                self._weight(signal, supplied_weights) * signal.confidence
                for _, signal in winners
            )
            / total_weight
            if total_weight > 0
            else 0
        )
        return DemoConsensusResult(
            side=winning_side,
            confidence=confidence,
            engine_ids=tuple(signal.agent_id for _, signal in winners),
            engine_families=tuple(family for family, _ in winners),
            family_signals=family_signals,
            excluded_agents=tuple(excluded),
            reason="independent_family_consensus",
        )

    @staticmethod
    def _weight(
        signal: AgentSignal,
        weights: Mapping[str, float],
    ) -> float:
        return max(0.0, float(weights.get(signal.agent_id, 1.0)))

    @classmethod
    def _strength(
        cls,
        signal: AgentSignal,
        weights: Mapping[str, float],
    ) -> float:
        return cls._weight(signal, weights) * signal.confidence

    @staticmethod
    def _flat(
        family_signals: dict[str, AgentSignal],
        excluded: list[str],
        reason: str,
    ) -> DemoConsensusResult:
        return DemoConsensusResult(
            side=Side.FLAT,
            confidence=0,
            family_signals=family_signals,
            excluded_agents=tuple(excluded),
            reason=reason,
        )
