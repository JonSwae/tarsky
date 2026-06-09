from __future__ import annotations

import hashlib
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

from tarsky.domain.models import (
    Instrument,
    OrderSide,
    OrderType,
    PaperFill,
    PaperOrder,
)


class PaperOrderRejected(ValueError):
    pass


@dataclass(frozen=True)
class PaperBrokerSettings:
    maker_fee_rate: Decimal = Decimal("0.0001")
    taker_fee_rate: Decimal = Decimal("0.0006")
    base_slippage_bps: Decimal = Decimal("1")
    impact_bps_per_10pct: Decimal = Decimal("5")
    max_simulated_slippage_bps: Decimal = Decimal("100")


def round_down(value: Decimal, step: Decimal) -> Decimal:
    return (value / step).to_integral_value(rounding=ROUND_DOWN) * step


class PaperBroker:
    def __init__(self, settings: PaperBrokerSettings | None = None) -> None:
        self.settings = settings or PaperBrokerSettings()
        self._fills_by_key: dict[str, PaperFill] = {}

    def execute(
        self,
        order: PaperOrder,
        instrument: Instrument,
        *,
        bid: Decimal,
        ask: Decimal,
        available_quantity: Decimal,
        timestamp_ms: int,
    ) -> PaperFill:
        existing = self._fills_by_key.get(order.idempotency_key)
        if existing is not None:
            return existing
        if bid <= 0 or ask <= 0 or ask < bid:
            raise PaperOrderRejected("invalid market quote")

        quantity = round_down(
            min(order.quantity, available_quantity, instrument.max_order_qty or order.quantity),
            instrument.qty_step,
        )
        if quantity <= 0:
            raise PaperOrderRejected("no executable quantity")

        reference = ask if order.side is OrderSide.BUY else bid
        if order.order_type is OrderType.LIMIT:
            if order.requested_price is None:
                raise PaperOrderRejected("limit order requires a price")
            crosses = (
                order.requested_price >= ask
                if order.side is OrderSide.BUY
                else order.requested_price <= bid
            )
            if not crosses:
                raise PaperOrderRejected("paper limit order did not cross")

        participation = quantity / max(available_quantity, instrument.qty_step)
        slippage_bps = min(
            self.settings.max_simulated_slippage_bps,
            self.settings.base_slippage_bps
            + self.settings.impact_bps_per_10pct
            * participation
            / Decimal("0.10"),
        )
        direction = Decimal("1") if order.side is OrderSide.BUY else Decimal("-1")
        price = reference * (
            Decimal("1") + direction * slippage_bps / Decimal("10000")
        )
        price = round_down(price, instrument.tick_size)
        notional = quantity * price
        if notional < instrument.min_notional:
            raise PaperOrderRejected("order is below minimum notional")

        fee_rate = (
            self.settings.taker_fee_rate
            if order.order_type is OrderType.MARKET
            else self.settings.maker_fee_rate
        )
        fill = PaperFill(
            id=hashlib.sha256(order.idempotency_key.encode()).hexdigest()[:24],
            order_id=order.id,
            symbol=order.symbol,
            category=order.category,
            side=order.side,
            quantity=quantity,
            price=price,
            fee=notional * fee_rate,
            slippage_bps=slippage_bps,
            filled_at_ms=timestamp_ms,
        )
        self._fills_by_key[order.idempotency_key] = fill
        return fill
