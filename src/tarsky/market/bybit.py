from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from tarsky.domain.models import Candle, Instrument, MarketCategory, Ticker


class BybitApiError(RuntimeError):
    pass


def _decimal(value: Any, default: str = "0") -> Decimal:
    try:
        return Decimal(str(value if value not in (None, "") else default))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise BybitApiError(f"Invalid decimal value: {value!r}") from exc


class BybitPublicClient:
    def __init__(
        self,
        base_url: str = "https://api.bybit.com",
        timeout: float = 10,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(base_url=base_url, timeout=timeout)

    async def __aenter__(self) -> BybitPublicClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _get(self, path: str, params: dict[str, object]) -> dict[str, Any]:
        response = await self._client.get(path, params=params)
        response.raise_for_status()
        payload = response.json()
        if payload.get("retCode") != 0:
            raise BybitApiError(f"{payload.get('retCode')}: {payload.get('retMsg')}")
        result = payload.get("result")
        if not isinstance(result, dict):
            raise BybitApiError("Bybit response is missing result")
        return payload

    async def list_instruments(self, category: MarketCategory) -> list[Instrument]:
        instruments: list[Instrument] = []
        cursor = ""
        while True:
            params: dict[str, object] = {"category": category.value}
            if category is MarketCategory.LINEAR:
                params["limit"] = 1000
                if cursor:
                    params["cursor"] = cursor
            payload = await self._get("/v5/market/instruments-info", params)
            result = payload["result"]
            for raw in result.get("list", []):
                if (
                    category is MarketCategory.LINEAR
                    and str(raw.get("settleCoin") or raw.get("quoteCoin")).upper()
                    != "USDT"
                ):
                    continue
                instruments.append(self._parse_instrument(category, raw))
            cursor = str(result.get("nextPageCursor") or "")
            if category is MarketCategory.SPOT or not cursor:
                break
        return instruments

    async def get_server_time_ms(self) -> int:
        payload = await self._get("/v5/market/time", {})
        return int(payload.get("time") or 0)

    async def list_tickers(self, category: MarketCategory) -> list[Ticker]:
        payload = await self._get("/v5/market/tickers", {"category": category.value})
        timestamp_ms = int(payload.get("time") or 0)
        output: list[Ticker] = []
        for raw in payload["result"].get("list", []):
            try:
                output.append(
                    Ticker(
                        symbol=str(raw["symbol"]),
                        category=category,
                        timestamp_ms=timestamp_ms,
                        last_price=_decimal(raw.get("lastPrice")),
                        bid_price=_decimal(raw.get("bid1Price")),
                        ask_price=_decimal(raw.get("ask1Price")),
                        turnover_24h=_decimal(raw.get("turnover24h")),
                        volume_24h=_decimal(raw.get("volume24h")),
                        price_change_24h=_decimal(raw.get("price24hPcnt")),
                        open_interest_value=_decimal(raw.get("openInterestValue")),
                        funding_rate=_decimal(raw.get("fundingRate")),
                    )
                )
            except (KeyError, ValueError):
                continue
        return output

    async def get_klines(
        self,
        category: MarketCategory,
        symbol: str,
        interval_minutes: int,
        limit: int = 1000,
        start_ms: int | None = None,
        end_ms: int | None = None,
    ) -> list[Candle]:
        params: dict[str, object] = {
            "category": category.value,
            "symbol": symbol.upper(),
            "interval": interval_minutes,
            "limit": max(1, min(limit, 1000)),
        }
        if start_ms is not None:
            params["start"] = start_ms
        if end_ms is not None:
            params["end"] = end_ms
        payload = await self._get("/v5/market/kline", params)
        candles = [
            Candle(
                start_ms=int(item[0]),
                interval_minutes=interval_minutes,
                open=_decimal(item[1]),
                high=_decimal(item[2]),
                low=_decimal(item[3]),
                close=_decimal(item[4]),
                volume=_decimal(item[5]),
                turnover=_decimal(item[6]),
                confirmed=True,
            )
            for item in payload["result"].get("list", [])
        ]
        return sorted(candles, key=lambda candle: candle.start_ms)

    def _parse_instrument(
        self,
        category: MarketCategory,
        raw: dict[str, Any],
    ) -> Instrument:
        lot = raw.get("lotSizeFilter") or {}
        price = raw.get("priceFilter") or {}
        leverage = raw.get("leverageFilter") or {}
        if category is MarketCategory.LINEAR:
            min_notional = _decimal(lot.get("minNotionalValue"), "5")
            qty_step = _decimal(lot.get("qtyStep"))
            max_order_qty = _decimal(lot.get("maxMktOrderQty") or lot.get("maxOrderQty"))
        else:
            min_notional = _decimal(lot.get("minOrderAmt"), "1")
            qty_step = _decimal(lot.get("basePrecision") or lot.get("minOrderQty"))
            max_order_qty = _decimal(lot.get("maxMarketOrderQty") or lot.get("maxOrderQty"))
        return Instrument(
            symbol=str(raw["symbol"]),
            category=category,
            base_coin=str(raw["baseCoin"]),
            quote_coin=str(raw["quoteCoin"]),
            settle_coin=str(raw.get("settleCoin") or raw["quoteCoin"]),
            contract_type=raw.get("contractType"),
            launch_time_ms=int(raw.get("launchTime") or 0),
            tick_size=_decimal(price.get("tickSize")),
            qty_step=qty_step,
            min_notional=min_notional,
            max_order_qty=max_order_qty if max_order_qty > 0 else None,
            max_leverage=_decimal(leverage.get("maxLeverage"), "1"),
            status=str(raw.get("status") or ""),
            is_pre_listing=bool(raw.get("isPreListing")),
            special_treatment=str(raw.get("stTag") or "0") == "1",
        )
