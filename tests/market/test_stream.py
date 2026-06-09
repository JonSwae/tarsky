import asyncio
from decimal import Decimal

from tarsky.domain.models import MarketCategory
from tarsky.market.stream import MarketStreamManager


async def test_orderbook_snapshot_replaces_local_state():
    stream = MarketStreamManager(MarketCategory.LINEAR)
    await stream.handle_message(
        {
            "topic": "orderbook.1.BTCUSDT",
            "type": "snapshot",
            "data": {"s": "BTCUSDT", "b": [["100", "2"]], "a": [["101", "3"]], "u": 10},
        }
    )
    await stream.handle_message(
        {
            "topic": "orderbook.1.BTCUSDT",
            "type": "snapshot",
            "data": {"s": "BTCUSDT", "b": [["99", "3"]], "a": [["100", "4"]], "u": 1},
        }
    )
    book = stream.orderbook("BTCUSDT")
    assert book is not None
    assert book.best_bid == Decimal("99")
    assert book.update_id == 1


async def test_only_confirmed_klines_publish_close_event():
    stream = MarketStreamManager(MarketCategory.SPOT)
    await stream.handle_message(
        {
            "topic": "kline.15.BTCUSDT",
            "data": [{"start": 1, "interval": "15", "confirm": False}],
        }
    )
    assert stream.closed_candles.empty()
    await stream.handle_message(
        {
            "topic": "kline.15.BTCUSDT",
            "data": [{"start": 1, "interval": "15", "confirm": True}],
        }
    )
    assert await stream.closed_candles.get() == ("BTCUSDT", 15, 1)


def test_spot_subscriptions_are_batched_to_ten_arguments():
    stream = MarketStreamManager(MarketCategory.SPOT)
    topics = [f"tickers.C{i}USDT" for i in range(25)]
    batches = stream.subscription_batches(topics)
    assert [len(batch) for batch in batches] == [10, 10, 5]


async def test_heartbeat_sends_ping_without_waiting_real_time():
    sent: list[str] = []
    stop = asyncio.Event()

    async def send(payload: str):
        sent.append(payload)
        if len(sent) == 2:
            stop.set()

    stream = MarketStreamManager(MarketCategory.LINEAR, heartbeat_seconds=0)
    await stream.run_heartbeat(send, stop)
    assert sent == ['{"op":"ping"}', '{"op":"ping"}']


def test_reconnect_backoff_is_bounded():
    stream = MarketStreamManager(MarketCategory.LINEAR, max_backoff_seconds=8)
    assert [stream.backoff_seconds(attempt) for attempt in range(6)] == [1, 2, 4, 8, 8, 8]
