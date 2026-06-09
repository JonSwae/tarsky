from decimal import Decimal

from tarsky.agents.gateway import MomentumFixtureGateway
from tarsky.domain.models import (
    AgentRequest,
    Candle,
    Instrument,
    MarketCategory,
    Side,
    Ticker,
)


async def test_fixture_gateway_abstains_with_insufficient_history():
    instrument = Instrument(
        symbol="BTCUSDT",
        category=MarketCategory.LINEAR,
        base_coin="BTC",
        quote_coin="USDT",
        settle_coin="USDT",
        contract_type="LinearPerpetual",
        launch_time_ms=1,
        tick_size=Decimal("0.1"),
        qty_step=Decimal("0.001"),
        min_notional=Decimal("5"),
    )
    ticker = Ticker(
        symbol="BTCUSDT",
        category=MarketCategory.LINEAR,
        timestamp_ms=1,
        last_price=Decimal("100"),
        bid_price=Decimal("99.9"),
        ask_price=Decimal("100.1"),
        turnover_24h=Decimal("10000000"),
        volume_24h=Decimal("100000"),
    )
    candle = Candle(
        start_ms=1,
        interval_minutes=15,
        open=Decimal("100"),
        high=Decimal("101"),
        low=Decimal("99"),
        close=Decimal("100"),
        volume=Decimal("1"),
        turnover=Decimal("100"),
    )

    signals = await MomentumFixtureGateway().evaluate(
        AgentRequest(
            run_id="run-1",
            cycle_id="cycle-1",
            cycle_time_ms=1,
            instrument=instrument,
            ticker=ticker,
            candles_15m=(candle,),
            candles_4h=(),
        )
    )

    assert signals[0].side is Side.FLAT
    assert signals[0].abstain_reason == "insufficient_candles"
