from pathlib import Path
from decimal import Decimal

from tarsky.agents.factory import build_engine_registry, discover_agent_workspace
from tarsky.domain.models import Candle, Side


def with_history(request, count: int):
    candles = tuple(
        Candle(
            start_ms=index * 900_000,
            interval_minutes=15,
            open=Decimal("100") + Decimal(index) / 10,
            high=Decimal("101") + Decimal(index) / 10,
            low=Decimal("99") + Decimal(index) / 10,
            close=Decimal("100.5") + Decimal(index) / 10,
            volume=Decimal("1000") + index,
            turnover=Decimal("100000"),
        )
        for index in range(count)
    )
    return request.model_copy(
        update={
            "candles_15m": candles,
            "candles_4h": tuple(
                candle.model_copy(update={"interval_minutes": 240})
                for candle in candles
            ),
        }
    )


async def test_milk_worker_abstains_without_enough_history(request_factory):
    registry = build_engine_registry(
        ["milk"],
        workspace=discover_agent_workspace(),
        state_dir=Path("data/test-agent-runtime/milk-short"),
    )
    try:
        signals = await registry.evaluate(request_factory())
    finally:
        await registry.close()

    assert signals[0].agent_id == "milk"
    assert signals[0].side is Side.FLAT
    assert signals[0].abstain_reason == "insufficient_history"


async def test_milk_worker_calls_existing_forecast_module(request_factory):
    registry = build_engine_registry(
        ["milk"],
        workspace=discover_agent_workspace(),
        state_dir=Path("data/test-agent-runtime/milk"),
    )
    try:
        signals = await registry.evaluate(with_history(request_factory(), 220))
    finally:
        await registry.close()

    assert signals[0].agent_id == "milk"
    assert signals[0].abstain_reason != "engine_error"


async def test_original_and_learning_tars_are_distinct(request_factory):
    registry = build_engine_registry(
        ["original_tars", "learning_tars"],
        workspace=discover_agent_workspace(),
        state_dir=Path("data/test-agent-runtime/tars"),
    )
    try:
        signals = await registry.evaluate(request_factory())
    finally:
        await registry.close()

    assert {signal.agent_id for signal in signals} == {
        "original_tars",
        "learning_tars",
    }


async def test_blitz_adapter_preserves_dynamic_symbol(
    request_factory,
    instrument_factory,
    ticker_factory,
):
    instrument = instrument_factory(
        symbol="DOGEUSDT",
        base_coin="DOGE",
    )
    request = with_history(request_factory(
        instrument=instrument,
        ticker=ticker_factory(symbol="DOGEUSDT"),
    ), 220)
    registry = build_engine_registry(
        ["blitz"],
        workspace=discover_agent_workspace(),
        state_dir=Path("data/test-agent-runtime/blitz"),
    )
    try:
        signals = await registry.evaluate(request)
    finally:
        await registry.close()

    assert signals[0].agent_id == "blitz"
    assert signals[0].symbol == "DOGEUSDT"
    assert 0 <= signals[0].confidence <= 1
    assert signals[0].abstain_reason != "engine_error"


def test_discovery_finds_existing_agent_roots():
    workspace = discover_agent_workspace(Path.cwd())

    assert (workspace / "Blitz" / "blitz_trader.py").exists()
    assert (workspace / "Krieg" / "krieg_trader.py").exists()
