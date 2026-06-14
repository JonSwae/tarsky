import hashlib
import hmac
import json
from decimal import Decimal

import httpx
import pytest
import respx

from tarsky.market.bybit_demo import (
    DEMO_BASE_URL,
    BybitDemoClient,
    BybitDemoError,
)


def test_demo_client_rejects_non_demo_private_domain():
    with pytest.raises(ValueError, match="api-demo.bybit.com"):
        BybitDemoClient(
            api_key="demo-key",
            secret="demo-secret",
            base_url="https://api.bybit.com",
        )


def test_post_signature_uses_canonical_json_body():
    body = '{"category":"linear","symbol":"BTCUSDT"}'

    signature = BybitDemoClient.sign(
        api_key="key",
        secret="secret",
        timestamp_ms=1_700_000_000_000,
        recv_window_ms=5_000,
        payload=body,
    )

    expected = hmac.new(
        b"secret",
        b'1700000000000key5000{"category":"linear","symbol":"BTCUSDT"}',
        hashlib.sha256,
    ).hexdigest()
    assert signature == expected


def mock_server_time(timestamp_ms: int = 1_700_000_000_000):
    return respx.get(f"{DEMO_BASE_URL}/v5/market/time").mock(
        return_value=httpx.Response(
            200,
            json={
                "retCode": 0,
                "retMsg": "OK",
                "result": {},
                "time": timestamp_ms,
            },
        )
    )


@respx.mock
async def test_account_snapshot_uses_demo_domain_and_returns_safe_fields():
    mock_server_time()
    wallet = respx.get(
        f"{DEMO_BASE_URL}/v5/account/wallet-balance"
        "?accountType=UNIFIED"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "retCode": 0,
                "retMsg": "OK",
                "result": {
                    "list": [
                        {
                            "accountType": "UNIFIED",
                            "totalEquity": "100000",
                            "totalAvailableBalance": "98000",
                            "totalInitialMargin": "2000",
                            "totalPerpUPL": "50",
                        }
                    ]
                },
                "time": 1_700_000_000_000,
            },
        )
    )

    async with BybitDemoClient(
        api_key="demo-public-key",
        secret="demo-private-secret",
    ) as client:
        snapshot = await client.account_snapshot()

    assert snapshot == {
        "account_type": "UNIFIED",
        "total_equity": Decimal("100000"),
        "available_balance": Decimal("98000"),
        "initial_margin": Decimal("2000"),
        "unrealized_pnl": Decimal("50"),
    }
    request = wallet.calls[0].request
    assert request.headers["X-BAPI-API-KEY"] == "demo-public-key"
    assert request.headers["X-BAPI-TIMESTAMP"] == "1700000000000"
    assert "demo-private-secret" not in str(request.headers)


@respx.mock
async def test_create_market_order_signs_exact_compact_body():
    mock_server_time()
    route = respx.post(f"{DEMO_BASE_URL}/v5/order/create").mock(
        return_value=httpx.Response(
            200,
            json={
                "retCode": 0,
                "retMsg": "OK",
                "result": {
                    "orderId": "bybit-order-1",
                    "orderLinkId": "tarsky-order-1",
                },
                "time": 1_700_000_000_000,
            },
        )
    )
    body = {
        "category": "linear",
        "symbol": "BTCUSDT",
        "side": "Buy",
        "orderType": "Market",
        "qty": "0.001",
        "positionIdx": 0,
        "orderLinkId": "tarsky-order-1",
        "slippageToleranceType": "Percent",
        "slippageTolerance": "0.50",
    }

    async with BybitDemoClient(
        api_key="demo-public-key",
        secret="demo-private-secret",
    ) as client:
        result = await client.create_market_order(body)

    assert result == {
        "order_id": "bybit-order-1",
        "order_link_id": "tarsky-order-1",
    }
    request = route.calls[0].request
    canonical = json.dumps(body, separators=(",", ":"), ensure_ascii=True)
    assert request.content.decode() == canonical
    expected = BybitDemoClient.sign(
        api_key="demo-public-key",
        secret="demo-private-secret",
        timestamp_ms=1_700_000_000_000,
        recv_window_ms=5_000,
        payload=canonical,
    )
    assert request.headers["X-BAPI-SIGN"] == expected


@respx.mock
async def test_set_leverage_accepts_already_configured_value():
    mock_server_time()
    respx.post(f"{DEMO_BASE_URL}/v5/position/set-leverage").mock(
        return_value=httpx.Response(
            200,
            json={
                "retCode": 110043,
                "retMsg": "leverage not modified",
                "result": {},
                "time": 1_700_000_000_000,
            },
        )
    )

    async with BybitDemoClient(
        api_key="demo-public-key",
        secret="demo-private-secret",
    ) as client:
        await client.set_leverage(
            symbol="BTCUSDT",
            leverage=Decimal("3.53"),
        )


@respx.mock
async def test_demo_api_error_redacts_credentials():
    mock_server_time()
    respx.get(
        f"{DEMO_BASE_URL}/v5/position/list?category=linear&settleCoin=USDT"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "retCode": 10003,
                "retMsg": "API key is invalid",
                "result": {},
                "time": 1_700_000_000_000,
            },
        )
    )

    async with BybitDemoClient(
        api_key="demo-public-key",
        secret="demo-private-secret",
    ) as client:
        with pytest.raises(BybitDemoError) as error:
            await client.list_positions()

    message = str(error.value)
    assert "10003" in message
    assert "demo-public-key" not in message
    assert "demo-private-secret" not in message


@respx.mock
async def test_executions_include_closed_pnl_for_managed_reinvestment():
    mock_server_time()
    respx.get(
        f"{DEMO_BASE_URL}/v5/execution/list"
        "?category=linear&orderLinkId=tsk-order-1"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "retCode": 0,
                "retMsg": "OK",
                "result": {
                    "list": [
                        {
                            "execId": "exec-1",
                            "orderId": "order-1",
                            "orderLinkId": "tsk-order-1",
                            "symbol": "BTCUSDT",
                            "side": "Sell",
                            "execQty": "0.1",
                            "execPrice": "101000",
                            "execFee": "2",
                            "closedPnl": "250",
                            "execTime": "1781256805361",
                        }
                    ]
                },
            },
        )
    )

    async with BybitDemoClient(
        api_key="demo-public-key",
        secret="demo-private-secret",
    ) as client:
        executions = await client.executions(order_link_id="tsk-order-1")

    assert executions[0]["closed_pnl"] == Decimal("250")
