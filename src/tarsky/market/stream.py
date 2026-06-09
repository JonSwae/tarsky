from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Awaitable, Callable, Iterable

from tarsky.domain.models import MarketCategory


@dataclass(frozen=True)
class OrderBookState:
    symbol: str
    best_bid: Decimal
    bid_size: Decimal
    best_ask: Decimal
    ask_size: Decimal
    update_id: int


class MarketStreamManager:
    def __init__(
        self,
        category: MarketCategory,
        heartbeat_seconds: float = 20,
        max_backoff_seconds: int = 30,
    ) -> None:
        self.category = category
        self.heartbeat_seconds = heartbeat_seconds
        self.max_backoff_seconds = max_backoff_seconds
        self.closed_candles: asyncio.Queue[tuple[str, int, int]] = asyncio.Queue()
        self._orderbooks: dict[str, OrderBookState] = {}
        self._tickers: dict[str, dict] = {}

    def orderbook(self, symbol: str) -> OrderBookState | None:
        return self._orderbooks.get(symbol.upper())

    def ticker(self, symbol: str) -> dict | None:
        return self._tickers.get(symbol.upper())

    async def handle_message(self, message: dict) -> None:
        topic = str(message.get("topic") or "")
        if topic.startswith("orderbook."):
            self._handle_orderbook(message)
            return
        if topic.startswith("tickers."):
            self._handle_ticker(message)
            return
        if topic.startswith("kline."):
            for raw in message.get("data") or []:
                if raw.get("confirm") is True:
                    symbol = topic.rsplit(".", 1)[-1].upper()
                    await self.closed_candles.put(
                        (symbol, int(raw["interval"]), int(raw["start"]))
                    )

    def _handle_orderbook(self, message: dict) -> None:
        raw = message.get("data") or {}
        symbol = str(raw.get("s") or "").upper()
        bids = raw.get("b") or []
        asks = raw.get("a") or []
        if not symbol or not bids or not asks:
            return
        self._orderbooks[symbol] = OrderBookState(
            symbol=symbol,
            best_bid=Decimal(str(bids[0][0])),
            bid_size=Decimal(str(bids[0][1])),
            best_ask=Decimal(str(asks[0][0])),
            ask_size=Decimal(str(asks[0][1])),
            update_id=int(raw.get("u") or 0),
        )

    def _handle_ticker(self, message: dict) -> None:
        data = message.get("data") or {}
        rows = data if isinstance(data, list) else [data]
        for raw in rows:
            symbol = str(raw.get("symbol") or "").upper()
            if not symbol:
                continue
            current = dict(self._tickers.get(symbol) or {})
            current.update(raw)
            self._tickers[symbol] = current

    def subscription_batches(self, topics: Iterable[str]) -> list[list[str]]:
        max_args = 10 if self.category is MarketCategory.SPOT else 2000
        batches: list[list[str]] = []
        batch: list[str] = []
        batch_chars = 0
        for topic in topics:
            topic_chars = len(topic) + 3
            if batch and (len(batch) >= max_args or batch_chars + topic_chars > 21_000):
                batches.append(batch)
                batch = []
                batch_chars = 0
            batch.append(topic)
            batch_chars += topic_chars
        if batch:
            batches.append(batch)
        return batches

    async def run_heartbeat(
        self,
        send: Callable[[str], Awaitable[None]],
        stop: asyncio.Event,
    ) -> None:
        while not stop.is_set():
            await send('{"op":"ping"}')
            await asyncio.sleep(self.heartbeat_seconds)

    def backoff_seconds(self, attempt: int) -> int:
        return min(2**max(attempt, 0), self.max_backoff_seconds)

    async def subscribe(
        self,
        send: Callable[[str], Awaitable[None]],
        topics: Iterable[str],
    ) -> None:
        for index, batch in enumerate(self.subscription_batches(topics)):
            await send(
                json.dumps(
                    {
                        "req_id": f"{self.category.value}-{index}",
                        "op": "subscribe",
                        "args": batch,
                    },
                    separators=(",", ":"),
                )
            )
