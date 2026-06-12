import hashlib
import hmac

import httpx
import respx

from tarsky.market.bybit_private import BybitPrivateClient


def test_signature_matches_bybit_hmac_contract():
    signature = BybitPrivateClient.sign(
        api_key="public-key",
        secret="private-secret",
        timestamp_ms=1_700_000_000_000,
        recv_window_ms=5_000,
        query_string="accountType=UNIFIED",
    )

    expected = hmac.new(
        b"private-secret",
        b"1700000000000public-key5000accountType=UNIFIED",
        hashlib.sha256,
    ).hexdigest()
    assert signature == expected


@respx.mock
async def test_verify_account_returns_only_safe_account_metadata():
    route = respx.get(
        "https://api.bybit.com/v5/account/wallet-balance"
        "?accountType=UNIFIED"
    )
    route.mock(
        return_value=httpx.Response(
            200,
            json={
                "retCode": 0,
                "retMsg": "OK",
                "result": {
                    "list": [
                        {
                            "accountType": "UNIFIED",
                            "totalEquity": "123.45",
                            "totalAvailableBalance": "100.00",
                        }
                    ]
                },
                "time": 1_700_000_000_000,
            },
        )
    )

    async with BybitPrivateClient(
        api_key="public-key",
        secret="private-secret",
        timestamp_ms=lambda: 1_700_000_000_000,
    ) as client:
        account = await client.verify_account()

    assert account == {
        "account_type": "UNIFIED",
        "total_equity": "123.45",
        "available_balance": "100.00",
    }
    request = route.calls[0].request
    assert request.headers["X-BAPI-API-KEY"] == "public-key"
    assert request.headers["X-BAPI-SIGN"]
    assert "private-secret" not in str(request.headers)
