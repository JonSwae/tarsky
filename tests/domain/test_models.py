from decimal import Decimal

import pytest
from pydantic import ValidationError

from tarsky.config import Settings
from tarsky.domain.models import (
    AgentSignal,
    Candle,
    Instrument,
    MarketCategory,
    Side,
    Ticker,
)


def test_instrument_rejects_non_positive_tick_size():
    with pytest.raises(ValidationError):
        Instrument(
            symbol="BTCUSDT",
            category=MarketCategory.LINEAR,
            base_coin="BTC",
            quote_coin="USDT",
            settle_coin="USDT",
            launch_time_ms=1,
            tick_size=Decimal("0"),
            qty_step=Decimal("0.001"),
            min_notional=Decimal("5"),
        )


def test_agent_signal_confidence_is_bounded():
    with pytest.raises(ValidationError):
        AgentSignal(
            agent_id="milk",
            symbol="BTCUSDT",
            category=MarketCategory.SPOT,
            side=Side.LONG,
            confidence=1.1,
            generated_at_ms=1,
        )


def test_candle_rejects_inconsistent_range():
    with pytest.raises(ValidationError):
        Candle(
            start_ms=1,
            interval_minutes=15,
            open=Decimal("100"),
            high=Decimal("99"),
            low=Decimal("98"),
            close=Decimal("100"),
            volume=Decimal("1"),
            turnover=Decimal("100"),
        )


def test_ticker_calculates_spread_basis_points():
    ticker = Ticker(
        symbol="BTCUSDT",
        category=MarketCategory.LINEAR,
        timestamp_ms=1,
        last_price=Decimal("100"),
        bid_price=Decimal("99"),
        ask_price=Decimal("101"),
        turnover_24h=Decimal("10000000"),
        volume_24h=Decimal("100000"),
    )
    assert ticker.spread_bps == Decimal("200")


def test_settings_refuse_non_paper_mode():
    with pytest.raises(ValidationError, match="paper-only"):
        Settings(paper_only=False)
