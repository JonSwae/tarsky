from decimal import Decimal

from tarsky.domain.models import MarketCategory
from tarsky.market.universe import EligibilityPolicy


def test_rejects_new_and_wide_spread_market(instrument_factory, ticker_factory):
    day_ms = 86_400_000
    policy = EligibilityPolicy(now_ms=40 * day_ms)
    instrument = instrument_factory(launch_time_ms=20 * day_ms)
    ticker = ticker_factory(bid_price=Decimal("99"), ask_price=Decimal("101"))

    result = policy.evaluate(instrument, ticker, quote_to_usdt=Decimal("1"))

    assert not result.eligible
    assert "listing_age" in result.reasons
    assert "spread" in result.reasons


def test_rejects_linear_market_that_is_not_usdt_perpetual(
    instrument_factory,
    ticker_factory,
):
    policy = EligibilityPolicy(now_ms=100 * 86_400_000)
    instrument = instrument_factory(contract_type="LinearFutures")
    result = policy.evaluate(instrument, ticker_factory(), Decimal("1"))
    assert "not_usdt_perpetual" in result.reasons


def test_converts_spot_turnover_from_quote_asset(instrument_factory, ticker_factory):
    policy = EligibilityPolicy(now_ms=100 * 86_400_000)
    instrument = instrument_factory(
        category=MarketCategory.SPOT,
        quote_coin="BTC",
        settle_coin="BTC",
        launch_time_ms=1,
    )
    ticker = ticker_factory(
        category=MarketCategory.SPOT,
        turnover_24h=Decimal("20"),
    )
    result = policy.evaluate(instrument, ticker, Decimal("70000"))
    assert result.eligible
    assert result.turnover_usdt == Decimal("1400000")


def test_rejects_stablecoin_to_stablecoin_spot(instrument_factory, ticker_factory):
    policy = EligibilityPolicy(now_ms=100 * 86_400_000)
    instrument = instrument_factory(
        category=MarketCategory.SPOT,
        base_coin="USDC",
        quote_coin="USDT",
        settle_coin="USDT",
    )
    result = policy.evaluate(
        instrument,
        ticker_factory(category=MarketCategory.SPOT),
        Decimal("1"),
    )
    assert "stable_pair" in result.reasons
