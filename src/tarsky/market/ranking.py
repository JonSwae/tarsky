from __future__ import annotations

import math
from collections.abc import Iterable

from tarsky.domain.models import Candidate


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def candidate_score(candidate: Candidate) -> float:
    liquidity = _clamp((math.log10(max(float(candidate.turnover_usdt), 1)) - 5) / 4)
    spread = _clamp(1 - float(candidate.spread_bps) / 40)
    model_score = (
        0.35 * liquidity
        + 0.20 * spread
        + 0.20 * candidate.volatility_score
        + 0.15 * candidate.trend_score
        + 0.10 * candidate.data_quality_score
    )
    return candidate.pre_score + model_score


def rank_candidates(
    candidates: Iterable[Candidate],
    limit: int = 25,
) -> list[Candidate]:
    if limit <= 0:
        return []
    return sorted(
        candidates,
        key=lambda item: (
            -candidate_score(item),
            item.category.value,
            item.symbol,
        ),
    )[:limit]
