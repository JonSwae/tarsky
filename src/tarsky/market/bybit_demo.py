from __future__ import annotations

import hashlib
import hmac
import json
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode

import httpx


DEMO_BASE_URL = "https://api-demo.bybit.com"


class BybitDemoError(RuntimeError):
    pass


def _decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value or "0"))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise BybitDemoError("Bybit Demo returned an invalid number") from error


class BybitDemoClient:
    def __init__(
        self,
        *,
        api_key: str,
        secret: str,
        base_url: str = DEMO_BASE_URL,
        recv_window_ms: int = 5_000,
        timeout: float = 15,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if base_url.rstrip("/") != DEMO_BASE_URL:
            raise ValueError(
                "private demo requests require https://api-demo.bybit.com"
            )
        self._api_key = api_key
        self._secret = secret
        self._recv_window_ms = recv_window_ms
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url=DEMO_BASE_URL,
            timeout=timeout,
        )

    async def __aenter__(self) -> BybitDemoClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._owns_client:
            await self._client.aclose()

    @staticmethod
    def sign(
        *,
        api_key: str,
        secret: str,
        timestamp_ms: int,
        recv_window_ms: int,
        payload: str,
    ) -> str:
        message = (
            f"{timestamp_ms}{api_key}{recv_window_ms}{payload}"
        ).encode()
        return hmac.new(
            secret.encode(),
            message,
            hashlib.sha256,
        ).hexdigest()

    async def account_snapshot(self) -> dict[str, Any]:
        payload = await self._get(
            "/v5/account/wallet-balance",
            {"accountType": "UNIFIED"},
        )
        accounts = (payload.get("result") or {}).get("list") or []
        if not accounts:
            raise BybitDemoError("Bybit Demo returned no unified account")
        account = accounts[0]
        return {
            "account_type": str(account.get("accountType") or "UNIFIED"),
            "total_equity": _decimal(account.get("totalEquity")),
            "available_balance": _decimal(
                account.get("totalAvailableBalance")
            ),
            "initial_margin": _decimal(account.get("totalInitialMargin")),
            "unrealized_pnl": _decimal(account.get("totalPerpUPL")),
        }

    async def list_positions(self) -> list[dict[str, Any]]:
        payload = await self._get(
            "/v5/position/list",
            {"category": "linear", "settleCoin": "USDT"},
        )
        output: list[dict[str, Any]] = []
        for raw in (payload.get("result") or {}).get("list") or []:
            size = _decimal(raw.get("size"))
            if size <= 0:
                continue
            output.append(
                {
                    "symbol": str(raw.get("symbol") or ""),
                    "side": str(raw.get("side") or ""),
                    "size": size,
                    "average_price": _decimal(raw.get("avgPrice")),
                    "mark_price": _decimal(raw.get("markPrice")),
                    "leverage": _decimal(raw.get("leverage")),
                    "position_value": _decimal(raw.get("positionValue")),
                    "unrealized_pnl": _decimal(raw.get("unrealisedPnl")),
                    "position_idx": int(raw.get("positionIdx") or 0),
                }
            )
        return output

    async def list_open_orders(self) -> list[dict[str, Any]]:
        payload = await self._get(
            "/v5/order/realtime",
            {"category": "linear", "settleCoin": "USDT", "openOnly": 0},
        )
        return self._parse_orders(payload)

    async def order_history(
        self,
        *,
        order_link_id: str,
    ) -> list[dict[str, Any]]:
        payload = await self._get(
            "/v5/order/history",
            {"category": "linear", "orderLinkId": order_link_id},
        )
        return self._parse_orders(payload)

    async def executions(
        self,
        *,
        order_link_id: str | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, object] = {"category": "linear"}
        if order_link_id:
            params["orderLinkId"] = order_link_id
        payload = await self._get("/v5/execution/list", params)
        output: list[dict[str, Any]] = []
        for raw in (payload.get("result") or {}).get("list") or []:
            output.append(
                {
                    "execution_id": str(raw.get("execId") or ""),
                    "order_id": str(raw.get("orderId") or ""),
                    "order_link_id": str(raw.get("orderLinkId") or ""),
                    "symbol": str(raw.get("symbol") or ""),
                    "side": str(raw.get("side") or ""),
                    "quantity": _decimal(raw.get("execQty")),
                    "price": _decimal(raw.get("execPrice")),
                    "fee": _decimal(raw.get("execFee")),
                    "closed_pnl": _decimal(raw.get("closedPnl")),
                    "executed_at_ms": int(raw.get("execTime") or 0),
                }
            )
        return output

    async def set_leverage(
        self,
        *,
        symbol: str,
        leverage: Decimal,
    ) -> None:
        value = format(leverage, "f")
        try:
            await self._post(
                "/v5/position/set-leverage",
                {
                    "category": "linear",
                    "symbol": symbol.upper(),
                    "buyLeverage": value,
                    "sellLeverage": value,
                },
            )
        except BybitDemoError as error:
            if not str(error).startswith("110043:"):
                raise

    async def create_market_order(
        self,
        order: dict[str, Any],
    ) -> dict[str, str]:
        payload = await self._post("/v5/order/create", order)
        result = payload.get("result") or {}
        return {
            "order_id": str(result.get("orderId") or ""),
            "order_link_id": str(result.get("orderLinkId") or ""),
        }

    async def set_trading_stop(
        self,
        protection: dict[str, Any],
    ) -> None:
        await self._post("/v5/position/trading-stop", protection)

    async def cancel_order(
        self,
        *,
        symbol: str,
        order_link_id: str,
    ) -> None:
        await self._post(
            "/v5/order/cancel",
            {
                "category": "linear",
                "symbol": symbol.upper(),
                "orderLinkId": order_link_id,
            },
        )

    async def close_position(
        self,
        position: dict[str, Any],
        *,
        order_link_id: str,
    ) -> dict[str, str]:
        side = "Sell" if position["side"] == "Buy" else "Buy"
        return await self.create_market_order(
            {
                "category": "linear",
                "symbol": str(position["symbol"]).upper(),
                "side": side,
                "orderType": "Market",
                "qty": format(Decimal(position["size"]), "f"),
                "positionIdx": int(position.get("position_idx") or 0),
                "orderLinkId": order_link_id,
                "reduceOnly": True,
                "closeOnTrigger": True,
                "slippageToleranceType": "Percent",
                "slippageTolerance": "1.00",
            }
        )

    async def _get(
        self,
        path: str,
        params: dict[str, object],
    ) -> dict[str, Any]:
        query_string = urlencode(params)
        return await self._request(
            "GET",
            path,
            payload=query_string,
            params=params,
        )

    async def _post(
        self,
        path: str,
        body: dict[str, Any],
    ) -> dict[str, Any]:
        canonical = json.dumps(
            body,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        return await self._request(
            "POST",
            path,
            payload=canonical,
            content=canonical,
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        payload: str,
        params: dict[str, object] | None = None,
        content: str | None = None,
    ) -> dict[str, Any]:
        timestamp_ms = await self._server_time_ms()
        headers = {
            "X-BAPI-API-KEY": self._api_key,
            "X-BAPI-TIMESTAMP": str(timestamp_ms),
            "X-BAPI-RECV-WINDOW": str(self._recv_window_ms),
            "X-BAPI-SIGN": self.sign(
                api_key=self._api_key,
                secret=self._secret,
                timestamp_ms=timestamp_ms,
                recv_window_ms=self._recv_window_ms,
                payload=payload,
            ),
        }
        if content is not None:
            headers["Content-Type"] = "application/json"
        try:
            response = await self._client.request(
                method,
                path,
                params=params,
                content=content,
                headers=headers,
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as error:
            raise BybitDemoError(
                f"Bybit Demo returned HTTP {error.response.status_code}"
            ) from error
        except httpx.HTTPError as error:
            raise BybitDemoError("Could not reach Bybit Demo") from error
        try:
            result: dict[str, Any] = response.json()
        except ValueError as error:
            raise BybitDemoError("Bybit Demo returned invalid JSON") from error
        if result.get("retCode") != 0:
            raise BybitDemoError(
                f"{result.get('retCode')}: {result.get('retMsg')}"
            )
        if not isinstance(result.get("result"), dict):
            raise BybitDemoError("Bybit Demo response is missing result")
        return result

    async def _server_time_ms(self) -> int:
        try:
            response = await self._client.get("/v5/market/time")
            response.raise_for_status()
            payload: dict[str, Any] = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise BybitDemoError(
                "Could not synchronize time with Bybit Demo"
            ) from error
        if payload.get("retCode") != 0:
            raise BybitDemoError(
                f"{payload.get('retCode')}: {payload.get('retMsg')}"
            )
        timestamp_ms = int(payload.get("time") or 0)
        if timestamp_ms <= 0:
            raise BybitDemoError(
                "Bybit Demo returned an invalid server time"
            )
        return timestamp_ms

    @staticmethod
    def _parse_orders(payload: dict[str, Any]) -> list[dict[str, Any]]:
        output: list[dict[str, Any]] = []
        for raw in (payload.get("result") or {}).get("list") or []:
            output.append(
                {
                    "order_id": str(raw.get("orderId") or ""),
                    "order_link_id": str(raw.get("orderLinkId") or ""),
                    "symbol": str(raw.get("symbol") or ""),
                    "side": str(raw.get("side") or ""),
                    "status": str(raw.get("orderStatus") or ""),
                    "quantity": _decimal(raw.get("qty")),
                    "filled_quantity": _decimal(raw.get("cumExecQty")),
                    "average_price": _decimal(raw.get("avgPrice")),
                    "reduce_only": bool(raw.get("reduceOnly")),
                    "created_at_ms": int(raw.get("createdTime") or 0),
                }
            )
        return output
