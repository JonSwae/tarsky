import asyncio

from tarsky.agents.registry import EngineRegistry
from tarsky.domain.models import AgentSignal, MarketCategory, Side


class FakeEngine:
    def __init__(self, engine_id: str, delay: float = 0) -> None:
        self.engine_id = engine_id
        self.delay = delay

    async def evaluate(self, request):
        await asyncio.sleep(self.delay)
        return AgentSignal(
            agent_id=self.engine_id,
            symbol=request.instrument.symbol,
            category=request.instrument.category,
            side=Side.LONG,
            confidence=0.7,
            generated_at_ms=request.cycle_time_ms,
        )


async def test_engine_toggle_applies_on_effective_cycle(request_factory):
    registry = EngineRegistry()
    registry.register(FakeEngine("milk"))
    registry.set_enabled("milk", False, effective_cycle_id="cycle-2")

    assert registry.enabled_for("milk", "cycle-1")
    assert not registry.enabled_for("milk", "cycle-2")
    assert not registry.enabled_for("milk", "cycle-3")


async def test_timeout_becomes_abstention(request_factory):
    registry = EngineRegistry(timeout_seconds=0.01)
    registry.register(FakeEngine("krieg", delay=0.1))

    signals = await registry.evaluate(request_factory(cycle_id="cycle-1"))

    assert signals[0].agent_id == "krieg"
    assert signals[0].side is Side.FLAT
    assert signals[0].abstain_reason == "timeout"


async def test_registry_evaluates_enabled_engines_together(request_factory):
    registry = EngineRegistry()
    registry.register(FakeEngine("milk"))
    registry.register(FakeEngine("blitz"))

    signals = await registry.evaluate(request_factory(cycle_id="cycle-1"))

    assert {signal.agent_id for signal in signals} == {"milk", "blitz"}
    assert registry.health()["milk"] == "ready"
