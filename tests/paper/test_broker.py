from decimal import Decimal

import pytest

from tarsky.domain.models import (
    MarketCategory,
    OrderSide,
    OrderType,
    PaperOrder,
)
from tarsky.paper.broker import PaperBroker, PaperBrokerSettings, PaperOrderRejected


def make_order(**overrides) -> PaperOrder:
    values = {
        "id": "order-1",
        "run_id": "run-1",
        "cycle_id": "cycle-1",
        "idempotency_key": "same",
        "symbol": "BTCUSDT",
        "category": MarketCategory.LINEAR,
        "side": OrderSide.BUY,
        "order_type": OrderType.MARKET,
        "quantity": Decimal("2"),
        "leverage": Decimal("2"),
        "created_at_ms": 1,
    }
    values.update(overrides)
    return PaperOrder(**values)


def test_market_buy_crosses_ask_and_charges_slippage(instrument_factory):
    broker = PaperBroker(PaperBrokerSettings(base_slippage_bps=Decimal("2")))
    fill = broker.execute(
        make_order(),
        instrument_factory(),
        bid=Decimal("99"),
        ask=Decimal("100"),
        available_quantity=Decimal("10"),
        timestamp_ms=2,
    )
    assert fill.price > Decimal("100")
    assert fill.quantity == Decimal("2")
    assert fill.fee > 0


def test_fill_is_idempotent(instrument_factory):
    broker = PaperBroker()
    order = make_order()
    first = broker.execute(
        order,
        instrument_factory(),
        bid=Decimal("99"),
        ask=Decimal("100"),
        available_quantity=Decimal("10"),
        timestamp_ms=2,
    )
    second = broker.execute(
        order,
        instrument_factory(),
        bid=Decimal("98"),
        ask=Decimal("101"),
        available_quantity=Decimal("10"),
        timestamp_ms=3,
    )
    assert first == second


def test_quantity_is_rounded_down_to_instrument_step(instrument_factory):
    broker = PaperBroker()
    fill = broker.execute(
        make_order(quantity=Decimal("1.23456")),
        instrument_factory(qty_step=Decimal("0.01")),
        bid=Decimal("99"),
        ask=Decimal("100"),
        available_quantity=Decimal("10"),
        timestamp_ms=2,
    )
    assert fill.quantity == Decimal("1.23")


def test_order_below_minimum_notional_is_rejected(instrument_factory):
    broker = PaperBroker()
    with pytest.raises(PaperOrderRejected, match="minimum notional"):
        broker.execute(
            make_order(quantity=Decimal("0.01")),
            instrument_factory(min_notional=Decimal("5")),
            bid=Decimal("99"),
            ask=Decimal("100"),
            available_quantity=Decimal("10"),
            timestamp_ms=2,
        )
