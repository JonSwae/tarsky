from decimal import Decimal

import httpx
import pytest
import respx

from tarsky.domain.models import MarketCategory
from tarsky.market.bybit import BybitApiError, BybitPublicClient


@respx.mock
async def test_linear_instruments_follow_cursor(fixture_json):
    first = fixture_json("bybit/instruments_linear_page1.json")
    second = fixture_json("bybit/instruments_linear_page2.json")
    route = respx.get("https://api.bybit.com/v5/market/instruments-info")
    route.side_effect = [
        httpx.Response(200, json=first),
        httpx.Response(200, json=second),
    ]

    async with BybitPublicClient() as client:
        instruments = await client.list_instruments(MarketCategory.LINEAR)

    assert [item.symbol for item in instruments] == ["BTCUSDT", "ETHUSDT"]
    assert instruments[0].max_leverage == Decimal("100")
    assert route.call_count == 2
    assert route.calls[1].request.url.params["cursor"] == "next"


@respx.mock
async def test_linear_instruments_skip_non_usdt_settled_contracts(fixture_json):
    payload = fixture_json("bybit/instruments_linear_page1.json")
    unsupported = {
        **payload["result"]["list"][0],
        "symbol": "1000BONKPERP",
        "quoteCoin": "USDC",
        "settleCoin": "USDC",
    }
    payload["result"]["list"].append(unsupported)
    payload["result"]["nextPageCursor"] = ""
    route = respx.get("https://api.bybit.com/v5/market/instruments-info")
    route.mock(return_value=httpx.Response(200, json=payload))

    async with BybitPublicClient() as client:
        instruments = await client.list_instruments(MarketCategory.LINEAR)

    assert [item.symbol for item in instruments] == ["BTCUSDT"]


@respx.mock
async def test_tickers_use_response_server_time(fixture_json):
    route = respx.get("https://api.bybit.com/v5/market/tickers")
    route.mock(return_value=httpx.Response(200, json=fixture_json("bybit/tickers_spot.json")))

    async with BybitPublicClient() as client:
        tickers = await client.list_tickers(MarketCategory.SPOT)

    assert tickers[0].timestamp_ms == 1234
    assert tickers[0].spread_bps == Decimal("20")


@respx.mock
async def test_klines_are_chronological_and_confirmed(fixture_json):
    route = respx.get("https://api.bybit.com/v5/market/kline")
    route.mock(return_value=httpx.Response(200, json=fixture_json("bybit/klines_15m.json")))

    async with BybitPublicClient() as client:
        candles = await client.get_klines(MarketCategory.LINEAR, "BTCUSDT", 15)

    assert [item.start_ms for item in candles] == [1000, 2000]
    assert all(item.confirmed for item in candles)


@respx.mock
async def test_nonzero_ret_code_fails_closed():
    route = respx.get("https://api.bybit.com/v5/market/tickers")
    route.mock(return_value=httpx.Response(200, json={"retCode": 10006, "retMsg": "Too many visits!"}))

    async with BybitPublicClient() as client:
        with pytest.raises(BybitApiError, match="10006"):
            await client.list_tickers(MarketCategory.LINEAR)
