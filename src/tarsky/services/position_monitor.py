from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from tarsky.domain.models import MarketCategory
from tarsky.paper.portfolio import PaperPortfolio, PositionEvent


@dataclass
class EntryGate:
    blocked: bool = False
    reasons: tuple[str, ...] = ()


class PositionMonitor:
    def __init__(self, portfolio: PaperPortfolio) -> None:
        self.portfolio = portfolio
        self.entry_gate = EntryGate()
        self.running = True
        self._stale_categories: set[MarketCategory] = set()

    async def on_price(
        self,
        symbol: str,
        price: Decimal,
        *,
        timestamp_ms: int,
    ) -> PositionEvent | None:
        if self.portfolio.get(symbol) is None:
            return None
        return self.portfolio.mark(symbol, price, timestamp_ms=timestamp_ms)

    def on_stream_stale(self, category: MarketCategory) -> None:
        self._stale_categories.add(category)
        self._refresh_gate()

    def on_stream_recovered(self, category: MarketCategory) -> None:
        self._stale_categories.discard(category)
        self._refresh_gate()

    async def emergency_stop(self, *, timestamp_ms: int) -> list[PositionEvent]:
        self.entry_gate = EntryGate(blocked=True, reasons=("emergency_stop",))
        self.running = False
        events: list[PositionEvent] = []
        for position in self.portfolio.positions():
            events.append(
                self.portfolio.close(
                    position.symbol,
                    position.mark_price,
                    "emergency_stop",
                    timestamp_ms,
                )
            )
        return events

    def _refresh_gate(self) -> None:
        reasons = tuple(
            f"{category.value}_stream_stale"
            for category in sorted(self._stale_categories, key=lambda item: item.value)
        )
        self.entry_gate = EntryGate(blocked=bool(reasons), reasons=reasons)
