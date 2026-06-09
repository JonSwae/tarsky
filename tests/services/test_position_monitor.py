from decimal import Decimal

from tarsky.domain.models import MarketCategory, PaperPosition, Side
from tarsky.paper.portfolio import PaperPortfolio
from tarsky.services.position_monitor import PositionMonitor


def make_position(**overrides):
    values = {
        "id": "p1",
        "symbol": "BTCUSDT",
        "category": MarketCategory.LINEAR,
        "side": Side.LONG,
        "quantity": Decimal("1"),
        "entry_price": Decimal("100"),
        "mark_price": Decimal("100"),
        "leverage": Decimal("5"),
        "stop_price": Decimal("95"),
        "target_price": Decimal("110"),
        "liquidation_price": Decimal("80"),
        "opened_at_ms": 1,
    }
    values.update(overrides)
    return PaperPosition(**values)


async def test_monitor_closes_position_at_hard_stop():
    portfolio = PaperPortfolio(Decimal("1000"))
    portfolio.add(make_position())
    monitor = PositionMonitor(portfolio)
    result = await monitor.on_price("BTCUSDT", Decimal("94.9"), timestamp_ms=1000)
    assert result is not None
    assert result.closed
    assert result.reason == "stop_loss"


def test_stale_stream_blocks_entries_without_stopping_monitor():
    monitor = PositionMonitor(PaperPortfolio(Decimal("1000")))
    monitor.on_stream_stale(MarketCategory.LINEAR)
    assert monitor.entry_gate.blocked
    assert monitor.running
    assert "linear_stream_stale" in monitor.entry_gate.reasons


async def test_emergency_stop_closes_all_positions_at_last_mark():
    portfolio = PaperPortfolio(Decimal("1000"))
    portfolio.add(make_position())
    monitor = PositionMonitor(portfolio)
    events = await monitor.emergency_stop(timestamp_ms=2000)
    assert len(events) == 1
    assert events[0].reason == "emergency_stop"
    assert monitor.entry_gate.blocked
    assert not monitor.running
