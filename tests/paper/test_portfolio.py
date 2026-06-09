from decimal import Decimal

from tarsky.domain.models import MarketCategory, PaperPosition, Side
from tarsky.paper.portfolio import PaperPortfolio


def make_position(**overrides) -> PaperPosition:
    values = {
        "id": "position-1",
        "symbol": "BTCUSDT",
        "category": MarketCategory.LINEAR,
        "side": Side.LONG,
        "quantity": Decimal("1"),
        "entry_price": Decimal("100"),
        "mark_price": Decimal("100"),
        "leverage": Decimal("10"),
        "stop_price": Decimal("95"),
        "target_price": Decimal("110"),
        "liquidation_price": Decimal("90"),
        "opened_at_ms": 1,
    }
    values.update(overrides)
    return PaperPosition(**values)


def test_linear_position_applies_funding_and_liquidates():
    portfolio = PaperPortfolio(initial_cash=Decimal("1000"))
    portfolio.add(make_position())
    portfolio.apply_funding("BTCUSDT", Decimal("0.001"))
    event = portfolio.mark("BTCUSDT", Decimal("89"), timestamp_ms=2)
    assert event.liquidated
    assert event.reason == "liquidation"
    assert portfolio.get("BTCUSDT") is None


def test_stop_and_target_are_checked_for_long_position():
    portfolio = PaperPortfolio(initial_cash=Decimal("1000"))
    portfolio.add(make_position())
    event = portfolio.mark("BTCUSDT", Decimal("94"), timestamp_ms=2)
    assert event.closed
    assert event.reason == "stop_loss"


def test_short_position_profit_increases_equity():
    portfolio = PaperPortfolio(initial_cash=Decimal("1000"))
    portfolio.add(
        make_position(
            side=Side.SHORT,
            entry_price=Decimal("100"),
            mark_price=Decimal("100"),
            stop_price=Decimal("105"),
            target_price=Decimal("90"),
            liquidation_price=Decimal("110"),
        )
    )
    snapshot_before = portfolio.snapshot()
    portfolio.mark("BTCUSDT", Decimal("95"), timestamp_ms=2)
    snapshot_after = portfolio.snapshot()
    assert snapshot_after.equity > snapshot_before.equity


def test_spot_position_uses_cash_and_preserves_marked_equity():
    portfolio = PaperPortfolio(initial_cash=Decimal("1000"))
    portfolio.add(
        make_position(
            category=MarketCategory.SPOT,
            leverage=Decimal("1"),
            liquidation_price=None,
        )
    )
    opened = portfolio.snapshot()
    assert opened.cash == Decimal("900")
    assert opened.equity == Decimal("1000")
    portfolio.mark("BTCUSDT", Decimal("110"), timestamp_ms=2)
    marked = portfolio.snapshot()
    assert marked.equity == Decimal("1010")
