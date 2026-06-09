from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from tarsky.domain.models import MarketCategory, Side


@dataclass(frozen=True)
class PerformanceContext:
    category: MarketCategory
    liquidity_tier: str
    regime: str
    direction: Side


@dataclass(frozen=True)
class PerformanceStat:
    samples: int = 0
    net_return: float = 0
    wins: int = 0


class PerformanceRepository(Protocol):
    def get(
        self,
        agent_id: str,
        context: PerformanceContext,
    ) -> PerformanceStat: ...

    def add(
        self,
        agent_id: str,
        context: PerformanceContext,
        stat: PerformanceStat,
    ) -> None: ...


class InMemoryPerformanceRepository:
    def __init__(self) -> None:
        self._stats: dict[tuple[object, ...], PerformanceStat] = {}

    def get(
        self,
        agent_id: str,
        context: PerformanceContext,
    ) -> PerformanceStat:
        return self._stats.get(self._key(agent_id, context), PerformanceStat())

    def add(
        self,
        agent_id: str,
        context: PerformanceContext,
        stat: PerformanceStat,
    ) -> None:
        key = self._key(agent_id, context)
        current = self._stats.get(key, PerformanceStat())
        self._stats[key] = PerformanceStat(
            samples=current.samples + stat.samples,
            net_return=current.net_return + stat.net_return,
            wins=current.wins + stat.wins,
        )

    @staticmethod
    def _key(
        agent_id: str,
        context: PerformanceContext,
    ) -> tuple[object, ...]:
        return (
            agent_id,
            context.category,
            context.liquidity_tier,
            context.regime,
            context.direction,
        )


class PerformanceService:
    def __init__(
        self,
        repository: PerformanceRepository,
        *,
        prior_samples: int = 30,
    ) -> None:
        self.repository = repository
        self.prior_samples = prior_samples

    def record(
        self,
        agent_id: str,
        context: PerformanceContext,
        *,
        samples: int,
        net_return: float,
        wins: int,
    ) -> None:
        if samples < 0 or wins < 0 or wins > samples:
            raise ValueError("invalid performance sample")
        self.repository.add(
            agent_id,
            context,
            PerformanceStat(samples=samples, net_return=net_return, wins=wins),
        )

    def raw_weight_for(
        self,
        agent_id: str,
        context: PerformanceContext,
    ) -> float:
        stat = self.repository.get(agent_id, context)
        if stat.samples == 0:
            return 1.0
        average_return = stat.net_return / stat.samples
        win_rate = stat.wins / stat.samples
        observed = max(
            0.25,
            min(2.0, 1.0 + average_return * 5 + (win_rate - 0.5)),
        )
        return (
            stat.samples * observed + self.prior_samples
        ) / (stat.samples + self.prior_samples)

    def sample_count(
        self,
        agent_id: str,
        context: PerformanceContext,
    ) -> int:
        return self.repository.get(agent_id, context).samples

    def normalized_weights(
        self,
        agent_ids: list[str],
        context: PerformanceContext,
    ) -> dict[str, float]:
        raw = {
            agent_id: self.raw_weight_for(agent_id, context)
            for agent_id in agent_ids
        }
        total = sum(raw.values())
        if total <= 0:
            equal = 1 / len(agent_ids) if agent_ids else 0
            return {agent_id: equal for agent_id in agent_ids}
        return {agent_id: weight / total for agent_id, weight in raw.items()}
