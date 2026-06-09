from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Protocol

from tarsky.domain.models import AgentRequest, AgentSignal, Side


class RegisteredEngine(Protocol):
    engine_id: str

    async def evaluate(self, request: AgentRequest) -> AgentSignal: ...


@dataclass
class EngineSlot:
    engine: RegisteredEngine
    health: str = "starting"
    transitions: list[tuple[str, bool]] = field(default_factory=list)


class EngineRegistry:
    def __init__(self, timeout_seconds: float = 20) -> None:
        self.timeout_seconds = timeout_seconds
        self._slots: OrderedDict[str, EngineSlot] = OrderedDict()

    def register(self, engine: RegisteredEngine) -> None:
        if engine.engine_id in self._slots:
            raise ValueError(f"engine {engine.engine_id} is already registered")
        self._slots[engine.engine_id] = EngineSlot(engine=engine, health="ready")

    def set_enabled(
        self,
        engine_id: str,
        enabled: bool,
        *,
        effective_cycle_id: str,
    ) -> None:
        slot = self._slot(engine_id)
        slot.transitions.append((effective_cycle_id, enabled))
        slot.transitions.sort(key=lambda transition: transition[0])

    def enabled_for(self, engine_id: str, cycle_id: str) -> bool:
        slot = self._slot(engine_id)
        enabled = True
        for effective_cycle_id, transition_enabled in slot.transitions:
            if effective_cycle_id > cycle_id:
                break
            enabled = transition_enabled
        return enabled

    async def evaluate(self, request: AgentRequest) -> list[AgentSignal]:
        slots = [
            slot
            for engine_id, slot in self._slots.items()
            if self.enabled_for(engine_id, request.cycle_id)
        ]
        return list(
            await asyncio.gather(
                *(self._evaluate_slot(slot, request) for slot in slots)
            )
        )

    def health(self) -> dict[str, str]:
        return {
            engine_id: slot.health for engine_id, slot in self._slots.items()
        }

    def engine_ids(self) -> tuple[str, ...]:
        return tuple(self._slots)

    async def close(self) -> None:
        for slot in self._slots.values():
            close = getattr(slot.engine, "close", None)
            if close is not None:
                result = close()
                if result is not None:
                    await result
            slot.health = "stopped"

    async def _evaluate_slot(
        self,
        slot: EngineSlot,
        request: AgentRequest,
    ) -> AgentSignal:
        try:
            signal = await asyncio.wait_for(
                slot.engine.evaluate(request),
                timeout=self.timeout_seconds,
            )
        except TimeoutError:
            slot.health = "degraded"
            return self._abstention(slot.engine.engine_id, request, "timeout")
        except Exception as error:
            slot.health = "degraded"
            return self._abstention(
                slot.engine.engine_id,
                request,
                "engine_error",
                error_type=type(error).__name__,
            )
        slot.health = "ready"
        return signal

    def _slot(self, engine_id: str) -> EngineSlot:
        try:
            return self._slots[engine_id]
        except KeyError as error:
            raise KeyError(f"unknown engine {engine_id}") from error

    @staticmethod
    def _abstention(
        engine_id: str,
        request: AgentRequest,
        reason: str,
        **diagnostics: str,
    ) -> AgentSignal:
        return AgentSignal(
            agent_id=engine_id,
            symbol=request.instrument.symbol,
            category=request.instrument.category,
            side=Side.FLAT,
            confidence=0,
            generated_at_ms=request.cycle_time_ms,
            abstain_reason=reason,
            diagnostics=diagnostics,
        )
