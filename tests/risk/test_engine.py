from decimal import Decimal

from tarsky.domain.models import MarketCategory, PortfolioSnapshot, Side
from tarsky.risk.engine import RiskEngine, RiskLimits, RiskRequest


def make_request(**overrides) -> RiskRequest:
    values = {
        "symbol": "BTCUSDT",
        "category": MarketCategory.LINEAR,
        "side": Side.LONG,
        "price": Decimal("100"),
        "stop_distance_pct": Decimal("2"),
        "confidence": 0.8,
        "volatility_pct": Decimal("2"),
        "spread_bps": Decimal("5"),
        "available_depth_usdt": Decimal("100000"),
        "instrument_max_leverage": Decimal("100"),
        "portfolio": PortfolioSnapshot(
            equity=Decimal("1000"),
            cash=Decimal("1000"),
            peak_equity=Decimal("1000"),
        ),
        "data_age_seconds": 1,
    }
    values.update(overrides)
    return RiskRequest(**values)


def test_daily_loss_blocks_entry_but_allows_reduce_only():
    engine = RiskEngine(RiskLimits(max_daily_loss_pct=Decimal("3")))
    portfolio = PortfolioSnapshot(
        equity=Decimal("1000"),
        cash=Decimal("1000"),
        peak_equity=Decimal("1031"),
        daily_realized_pnl=Decimal("-31"),
    )
    blocked = engine.evaluate(make_request(portfolio=portfolio))
    closing = engine.evaluate(make_request(portfolio=portfolio, reduce_only=True))
    assert not blocked.approved
    assert "daily_loss_limit" in blocked.reasons
    assert closing.approved


def test_adaptive_leverage_never_exceeds_user_or_instrument_cap():
    engine = RiskEngine(RiskLimits(max_leverage=Decimal("8")))
    decision = engine.evaluate(
        make_request(instrument_max_leverage=Decimal("5"), confidence=0.99)
    )
    assert decision.approved
    assert Decimal("1") <= decision.leverage <= Decimal("5")


def test_stale_data_and_wide_spread_block_entry():
    engine = RiskEngine(RiskLimits(max_spread_bps=Decimal("20"), stale_after_seconds=30))
    decision = engine.evaluate(make_request(data_age_seconds=31, spread_bps=Decimal("21")))
    assert not decision.approved
    assert set(decision.reasons) >= {"stale_market_data", "spread_limit"}


def test_position_size_is_bounded_by_stop_risk_and_budget():
    engine = RiskEngine(
        RiskLimits(
            per_trade_risk_pct=Decimal("1"),
            portfolio_budget=Decimal("500"),
            max_position_notional=Decimal("400"),
        )
    )
    decision = engine.evaluate(make_request())
    assert decision.approved
    assert decision.notional <= Decimal("400")
    assert decision.quantity == decision.notional / Decimal("100")


def test_short_spot_entry_is_rejected():
    engine = RiskEngine(RiskLimits())
    decision = engine.evaluate(make_request(category=MarketCategory.SPOT, side=Side.SHORT))
    assert not decision.approved
    assert "spot_short_not_supported" in decision.reasons
