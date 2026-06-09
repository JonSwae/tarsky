from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from tarsky.domain.models import (
    MarketCategory,
    PaperPosition,
    PortfolioSnapshot,
    Side,
)


@dataclass(frozen=True)
class PositionEvent:
    symbol: str
    closed: bool
    liquidated: bool = False
    reason: str | None = None
    realized_pnl: Decimal = Decimal("0")
    timestamp_ms: int = 0


class PaperPortfolio:
    def __init__(self, initial_cash: Decimal) -> None:
        if initial_cash <= 0:
            raise ValueError("initial cash must be positive")
        self.cash = initial_cash
        self.peak_equity = initial_cash
        self.daily_realized_pnl = Decimal("0")
        self._positions: dict[str, PaperPosition] = {}

    def add(self, position: PaperPosition) -> None:
        if position.symbol in self._positions:
            raise ValueError(f"position already exists for {position.symbol}")
        if position.category is MarketCategory.SPOT:
            cost = position.quantity * position.entry_price
            if cost > self.cash:
                raise ValueError("insufficient paper cash for spot position")
            self.cash -= cost
        self._positions[position.symbol] = position

    def get(self, symbol: str) -> PaperPosition | None:
        return self._positions.get(symbol.upper())

    def positions(self) -> tuple[PaperPosition, ...]:
        return tuple(self._positions.values())

    def apply_funding(self, symbol: str, funding_rate: Decimal) -> Decimal:
        position = self._positions[symbol.upper()]
        notional = position.quantity * position.mark_price
        direction = Decimal("1") if position.side is Side.LONG else Decimal("-1")
        payment = notional * funding_rate * direction
        self.cash -= payment
        self._positions[symbol.upper()] = position.model_copy(
            update={"accumulated_funding": position.accumulated_funding + payment}
        )
        return payment

    def mark(
        self,
        symbol: str,
        price: Decimal,
        *,
        timestamp_ms: int,
    ) -> PositionEvent:
        key = symbol.upper()
        position = self._positions[key]
        marked = position.model_copy(update={"mark_price": price})
        self._positions[key] = marked

        if self._is_liquidated(marked, price):
            return self._close(marked, "liquidation", timestamp_ms, liquidated=True)
        if self._stop_hit(marked, price):
            return self._close(marked, "stop_loss", timestamp_ms)
        if self._target_hit(marked, price):
            return self._close(marked, "take_profit", timestamp_ms)
        self._update_peak()
        return PositionEvent(symbol=key, closed=False, timestamp_ms=timestamp_ms)

    def close(
        self,
        symbol: str,
        price: Decimal,
        reason: str,
        timestamp_ms: int,
    ) -> PositionEvent:
        position = self._positions[symbol.upper()].model_copy(update={"mark_price": price})
        return self._close(position, reason, timestamp_ms)

    def snapshot(self) -> PortfolioSnapshot:
        equity = self._equity()
        gross = sum(
            (
                abs(position.quantity * position.mark_price)
                for position in self._positions.values()
            ),
            start=Decimal("0"),
        )
        self.peak_equity = max(self.peak_equity, equity)
        return PortfolioSnapshot(
            equity=equity,
            cash=self.cash,
            peak_equity=self.peak_equity,
            daily_realized_pnl=self.daily_realized_pnl,
            gross_exposure=gross,
            open_position_count=len(self._positions),
            symbol_exposure={
                symbol: abs(position.quantity * position.mark_price)
                for symbol, position in self._positions.items()
            },
        )

    def _close(
        self,
        position: PaperPosition,
        reason: str,
        timestamp_ms: int,
        *,
        liquidated: bool = False,
    ) -> PositionEvent:
        realized = position.unrealized_pnl
        if liquidated and position.category is MarketCategory.LINEAR:
            margin = position.quantity * position.entry_price / position.leverage
            realized = -margin
        if position.category is MarketCategory.SPOT:
            self.cash += position.quantity * position.mark_price
        else:
            self.cash += realized
        self.daily_realized_pnl += realized
        self._positions.pop(position.symbol, None)
        self._update_peak()
        return PositionEvent(
            symbol=position.symbol,
            closed=True,
            liquidated=liquidated,
            reason=reason,
            realized_pnl=realized,
            timestamp_ms=timestamp_ms,
        )

    def _update_peak(self) -> None:
        self.peak_equity = max(self.peak_equity, self._equity())

    def _equity(self) -> Decimal:
        spot_value = sum(
            (
                position.quantity * position.mark_price
                for position in self._positions.values()
                if position.category is MarketCategory.SPOT
            ),
            start=Decimal("0"),
        )
        derivative_unrealized = sum(
            (
                position.unrealized_pnl
                for position in self._positions.values()
                if position.category is MarketCategory.LINEAR
            ),
            start=Decimal("0"),
        )
        return self.cash + spot_value + derivative_unrealized

    @staticmethod
    def _is_liquidated(position: PaperPosition, price: Decimal) -> bool:
        if position.liquidation_price is None:
            return False
        if position.side is Side.LONG:
            return price <= position.liquidation_price
        return price >= position.liquidation_price

    @staticmethod
    def _stop_hit(position: PaperPosition, price: Decimal) -> bool:
        if position.stop_price is None:
            return False
        if position.side is Side.LONG:
            return price <= position.stop_price
        return price >= position.stop_price

    @staticmethod
    def _target_hit(position: PaperPosition, price: Decimal) -> bool:
        if position.target_price is None:
            return False
        if position.side is Side.LONG:
            return price >= position.target_price
        return price <= position.target_price
