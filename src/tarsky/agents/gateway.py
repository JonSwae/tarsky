from __future__ import annotations

from typing import Protocol

from tarsky.domain.models import AgentRequest, AgentSignal, Side


class EngineGateway(Protocol):
    async def evaluate(self, request: AgentRequest) -> list[AgentSignal]: ...


class MomentumFixtureGateway:
    """Deterministic engine used until external agent adapters are configured."""

    async def evaluate(self, request: AgentRequest) -> list[AgentSignal]:
        aligned = False
        if len(request.candles_15m) < 2 or len(request.candles_4h) < 2:
            side = Side.FLAT
            confidence = 0.0
            abstain_reason = "insufficient_candles"
        else:
            aligned = (
                request.candles_15m[-1].close > request.candles_15m[-2].close
                and request.candles_4h[-1].close > request.candles_4h[-2].close
            )
            side = Side.LONG if aligned else Side.FLAT
            confidence = 0.65 if aligned else 0.2
            abstain_reason = None if aligned else "timeframes_not_aligned"

        return [
            AgentSignal(
                agent_id="fixture",
                symbol=request.instrument.symbol,
                category=request.instrument.category,
                side=side,
                confidence=confidence,
                generated_at_ms=request.cycle_time_ms,
                stop_distance_pct=2.0 if aligned else None,
                target_distance_pct=4.0 if aligned else None,
                abstain_reason=abstain_reason,
            )
        ]
