from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from tarsky.domain.models import AgentSignal, MarketCategory, Side


class EnsembleSelection(BaseModel):
    model_config = ConfigDict(frozen=True)

    symbol: str
    category: MarketCategory
    side: Side
    confidence: float
    generated_at_ms: int
    selected_engine_ids: tuple[str, ...] = ()
    weights: dict[str, float]
    dissent: tuple[str, ...] = ()
    abstentions: tuple[str, ...] = ()
    expected_return: float | None = None
    stop_distance_pct: float | None = None
    target_distance_pct: float | None = None
    abstain_reason: str | None = None

    def to_signal(self) -> AgentSignal:
        diagnostics: dict[str, Any] = {
            "selected_engine_ids": list(self.selected_engine_ids),
            "weights": self.weights,
            "dissent": list(self.dissent),
            "abstentions": list(self.abstentions),
        }
        return AgentSignal(
            agent_id="tarsky",
            symbol=self.symbol,
            category=self.category,
            side=self.side,
            confidence=self.confidence,
            generated_at_ms=self.generated_at_ms,
            expected_return=self.expected_return,
            stop_distance_pct=self.stop_distance_pct,
            target_distance_pct=self.target_distance_pct,
            abstain_reason=self.abstain_reason,
            diagnostics=diagnostics,
        )


class EngineSelector:
    def __init__(
        self,
        *,
        qualification_samples: int = 30,
        consensus_threshold: float = 0.60,
        dominance_margin: float = 0.15,
    ) -> None:
        self.qualification_samples = qualification_samples
        self.consensus_threshold = consensus_threshold
        self.dominance_margin = dominance_margin

    def select(
        self,
        signals: list[AgentSignal],
        *,
        weights: dict[str, float] | None = None,
        sample_counts: dict[str, int] | None = None,
    ) -> EnsembleSelection:
        if not signals:
            raise ValueError("at least one signal is required")
        weights = self._normalize_weights(signals, weights)
        sample_counts = sample_counts or {}
        abstentions = tuple(
            signal.agent_id for signal in signals if signal.side is Side.FLAT
        )
        actionable = [signal for signal in signals if signal.side is not Side.FLAT]
        base = signals[0]
        if not actionable:
            return self._flat(
                base,
                weights,
                abstentions,
                reason="all_engines_abstained",
            )

        ranked = sorted(
            actionable,
            key=lambda signal: (
                -weights.get(signal.agent_id, 0),
                -signal.confidence,
                signal.agent_id,
            ),
        )
        if self._is_dominant(ranked, weights, sample_counts):
            winner = ranked[0]
            return self._selection(
                base,
                winner.side,
                winner.confidence,
                (winner.agent_id,),
                weights,
                actionable,
                abstentions,
                expected_return=winner.expected_return,
                stop_distance_pct=winner.stop_distance_pct,
                target_distance_pct=winner.target_distance_pct,
            )

        votes = {Side.LONG: 0.0, Side.SHORT: 0.0}
        for signal in actionable:
            votes[signal.side] += weights[signal.agent_id] * signal.confidence
        total_vote = sum(votes.values())
        winning_side = max(votes, key=votes.get)
        consensus = votes[winning_side] / total_vote if total_vote else 0
        if consensus < self.consensus_threshold:
            return self._flat(
                base,
                weights,
                abstentions,
                reason="directional_consensus",
                dissent=tuple(signal.agent_id for signal in actionable),
            )

        agreeing = [signal for signal in actionable if signal.side is winning_side]
        agreeing_weight = sum(weights[signal.agent_id] for signal in agreeing)
        confidence = sum(
            weights[signal.agent_id] * signal.confidence for signal in agreeing
        ) / max(agreeing_weight, 1e-12)
        return self._selection(
            base,
            winning_side,
            confidence,
            tuple(signal.agent_id for signal in agreeing),
            weights,
            actionable,
            abstentions,
            expected_return=self._weighted_optional(
                agreeing, weights, "expected_return"
            ),
            stop_distance_pct=self._weighted_optional(
                agreeing, weights, "stop_distance_pct"
            ),
            target_distance_pct=self._weighted_optional(
                agreeing, weights, "target_distance_pct"
            ),
        )

    def _is_dominant(
        self,
        ranked: list[AgentSignal],
        weights: dict[str, float],
        sample_counts: dict[str, int],
    ) -> bool:
        winner = ranked[0]
        if sample_counts.get(winner.agent_id, 0) < self.qualification_samples:
            return False
        runner_up_weight = (
            weights.get(ranked[1].agent_id, 0) if len(ranked) > 1 else 0
        )
        return (
            weights.get(winner.agent_id, 0) - runner_up_weight
            >= self.dominance_margin
        )

    @staticmethod
    def _normalize_weights(
        signals: list[AgentSignal],
        weights: dict[str, float] | None,
    ) -> dict[str, float]:
        agent_ids = list(dict.fromkeys(signal.agent_id for signal in signals))
        raw = {
            agent_id: max(0.0, (weights or {}).get(agent_id, 1.0))
            for agent_id in agent_ids
        }
        total = sum(raw.values())
        if total <= 0:
            return {agent_id: 1 / len(agent_ids) for agent_id in agent_ids}
        return {agent_id: value / total for agent_id, value in raw.items()}

    @staticmethod
    def _weighted_optional(
        signals: list[AgentSignal],
        weights: dict[str, float],
        field: str,
    ) -> float | None:
        values = [
            (signal, getattr(signal, field))
            for signal in signals
            if getattr(signal, field) is not None
        ]
        if not values:
            return None
        total = sum(weights[signal.agent_id] for signal, _ in values)
        return sum(
            weights[signal.agent_id] * float(value)
            for signal, value in values
        ) / max(total, 1e-12)

    def _selection(
        self,
        base: AgentSignal,
        side: Side,
        confidence: float,
        selected_engine_ids: tuple[str, ...],
        weights: dict[str, float],
        actionable: list[AgentSignal],
        abstentions: tuple[str, ...],
        **optional: float | None,
    ) -> EnsembleSelection:
        selected = set(selected_engine_ids)
        return EnsembleSelection(
            symbol=base.symbol,
            category=base.category,
            side=side,
            confidence=max(0, min(1, confidence)),
            generated_at_ms=base.generated_at_ms,
            selected_engine_ids=selected_engine_ids,
            weights=weights,
            dissent=tuple(
                signal.agent_id
                for signal in actionable
                if signal.agent_id not in selected
            ),
            abstentions=abstentions,
            **optional,
        )

    @staticmethod
    def _flat(
        base: AgentSignal,
        weights: dict[str, float],
        abstentions: tuple[str, ...],
        *,
        reason: str,
        dissent: tuple[str, ...] = (),
    ) -> EnsembleSelection:
        return EnsembleSelection(
            symbol=base.symbol,
            category=base.category,
            side=Side.FLAT,
            confidence=0,
            generated_at_ms=base.generated_at_ms,
            weights=weights,
            dissent=dissent,
            abstentions=abstentions,
            abstain_reason=reason,
        )
