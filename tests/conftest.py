import json
from decimal import Decimal
from pathlib import Path

import pytest

from tarsky.domain.models import (
    AgentRequest,
    AgentSignal,
    Candle,
    Candidate,
    Instrument,
    MarketCategory,
    Side,
    Ticker,
)


@pytest.fixture
def fixture_json():
    def load(relative: str) -> dict:
        path = Path(__file__).parent / "fixtures" / relative
        return json.loads(path.read_text(encoding="utf-8"))

    return load


@pytest.fixture
def instrument_factory():
    def build(**overrides):
        values = {
            "symbol": "BTCUSDT",
            "category": MarketCategory.LINEAR,
            "base_coin": "BTC",
            "quote_coin": "USDT",
            "settle_coin": "USDT",
            "launch_time_ms": 1,
            "tick_size": Decimal("0.1"),
            "qty_step": Decimal("0.001"),
            "min_notional": Decimal("5"),
            "max_leverage": Decimal("100"),
        }
        values.update(overrides)
        return Instrument(**values)

    return build


@pytest.fixture
def ticker_factory():
    def build(**overrides):
        values = {
            "symbol": "BTCUSDT",
            "category": MarketCategory.LINEAR,
            "timestamp_ms": 1,
            "last_price": Decimal("100"),
            "bid_price": Decimal("99.9"),
            "ask_price": Decimal("100.1"),
            "turnover_24h": Decimal("10000000"),
            "volume_24h": Decimal("100000"),
        }
        values.update(overrides)
        return Ticker(**values)

    return build


@pytest.fixture
def candidate_factory(instrument_factory, ticker_factory):
    def build(**overrides):
        instrument = overrides.pop("instrument", instrument_factory())
        ticker = overrides.pop(
            "ticker",
            ticker_factory(symbol=instrument.symbol, category=instrument.category),
        )
        values = {
            "instrument": instrument,
            "ticker": ticker,
            "turnover_usdt": ticker.turnover_24h,
            "spread_bps": ticker.spread_bps,
        }
        values.update(overrides)
        return Candidate(**values)

    return build


@pytest.fixture
def signal_factory():
    def build(
        agent_id: str = "milk",
        side: str = "long",
        confidence: float = 0.7,
        **overrides,
    ):
        values = {
            "agent_id": agent_id,
            "symbol": "BTCUSDT",
            "category": MarketCategory.LINEAR,
            "side": Side(side),
            "confidence": confidence,
            "generated_at_ms": 1,
        }
        values.update(overrides)
        return AgentSignal(**values)

    return build


@pytest.fixture
def request_factory(instrument_factory, ticker_factory):
    def build(**overrides):
        instrument = overrides.pop("instrument", instrument_factory())
        ticker = overrides.pop(
            "ticker",
            ticker_factory(symbol=instrument.symbol, category=instrument.category),
        )
        candles = tuple(
            Candle(
                start_ms=index * 900_000,
                interval_minutes=15,
                open=Decimal("100") + index,
                high=Decimal("101") + index,
                low=Decimal("99") + index,
                close=Decimal("100.5") + index,
                volume=Decimal("1000"),
                turnover=Decimal("100000"),
            )
            for index in range(20)
        )
        values = {
            "run_id": "run-1",
            "cycle_id": "cycle-1",
            "cycle_time_ms": 20_000_000,
            "instrument": instrument,
            "ticker": ticker,
            "candles_15m": candles,
            "candles_4h": tuple(
                candle.model_copy(update={"interval_minutes": 240})
                for candle in candles
            ),
        }
        values.update(overrides)
        return AgentRequest(**values)

    return build
