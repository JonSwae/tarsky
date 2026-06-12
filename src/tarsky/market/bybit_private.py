from __future__ import annotations

import hashlib
import hmac
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

import httpx

from tarsky.market.bybit import BybitApiError


class BybitPrivateClient:
    def __init__(
        self,
        *,
        api_key: str,
        secret: str,
        base_url: str = "https://api.bybit.com",
        recv_window_ms: int = 5_000,
        timeout: float = 10,
        client: httpx.AsyncClient | None = None,
        timestamp_ms: Callable[[], int] | None = None,
    ) -> None:
        self._api_key = api_key
        self._secret = secret
        self._recv_window_ms = recv_window_ms
        self._timestamp_ms = timestamp_ms or (
            lambda: time.time_ns() // 1_000_000
        )
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url=base_url,
            timeout=timeout,
        )

    async def __aenter__(self) -> BybitPrivateClient:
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
        query_string: str,
    ) -> str:
        payload = (
            f"{timestamp_ms}{api_key}{recv_window_ms}{query_string}"
        ).encode()
        return hmac.new(
            secret.encode(),
            payload,
            hashlib.sha256,
        ).hexdigest()

    async def _get_server_time_ms(self) -> int:
        try:
            response = await self._client.get("/v5/market/time")
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise BybitApiError(
                "Could not synchronize time with Bybit"
            ) from error

        payload: dict[str, Any] = response.json()
        if payload.get("retCode") != 0:
            raise BybitApiError(
                f"{payload.get('retCode')}: {payload.get('retMsg')}"
            )
        timestamp_ms = int(payload.get("time") or 0)
        if timestamp_ms <= 0:
            raise BybitApiError("Bybit returned an invalid server time")
        return timestamp_ms

    async def verify_account(self) -> dict[str, str]:
        params = {"accountType": "UNIFIED"}
        query_string = urlencode(params)
        timestamp_ms = await self._get_server_time_ms()
        signature = self.sign(
            api_key=self._api_key,
            secret=self._secret,
            timestamp_ms=timestamp_ms,
            recv_window_ms=self._recv_window_ms,
            query_string=query_string,
        )
        headers = {
            "X-BAPI-API-KEY": self._api_key,
            "X-BAPI-TIMESTAMP": str(timestamp_ms),
            "X-BAPI-RECV-WINDOW": str(self._recv_window_ms),
            "X-BAPI-SIGN": signature,
        }
        try:
            response = await self._client.get(
                f"/v5/account/wallet-balance?{query_string}",
                headers=headers,
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as error:
            if error.response.status_code == 403:
                raise BybitApiError(
                    "Bybit rejected this location or network with HTTP 403"
                ) from error
            raise BybitApiError(
                f"Bybit returned HTTP {error.response.status_code}"
            ) from error
        except httpx.HTTPError as error:
            raise BybitApiError("Could not reach Bybit") from error

        payload: dict[str, Any] = response.json()
        if payload.get("retCode") != 0:
            raise BybitApiError(
                f"{payload.get('retCode')}: {payload.get('retMsg')}"
            )
        accounts = (payload.get("result") or {}).get("list") or []
        if not accounts:
            raise BybitApiError("Bybit returned no unified account")
        account = accounts[0]
        return {
            "account_type": str(account.get("accountType") or "UNIFIED"),
            "total_equity": str(account.get("totalEquity") or "0"),
            "available_balance": str(
                account.get("totalAvailableBalance") or "0"
            ),
        }
