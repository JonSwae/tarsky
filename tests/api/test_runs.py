import httpx
import respx
from fastapi.testclient import TestClient

from tarsky.api import create_app
from tarsky.config import Settings
from tarsky.persistence.database import Database


def make_client() -> TestClient:
    database = Database("sqlite+pysqlite:///:memory:")
    return TestClient(
        create_app(
            settings=Settings(database_url="sqlite+pysqlite:///:memory:"),
            database=database,
        )
    )


def test_start_run_returns_paper_mode():
    client = make_client()

    response = client.post(
        "/api/runs/start",
        json={
            "budget_mode": "portfolio",
            "amount": "10000",
            "max_leverage": "5",
            "daily_loss_pct": "3",
            "engine_ids": ["milk", "krieg"],
        },
    )

    assert response.status_code == 201
    assert response.json()["execution_mode"] == "paper"
    assert response.json()["config"]["engine_ids"] == ["milk", "krieg"]


def test_second_active_run_is_rejected():
    client = make_client()
    payload = {
        "budget_mode": "portfolio",
        "amount": "10000",
        "max_leverage": "5",
    }

    assert client.post("/api/runs/start", json=payload).status_code == 201
    assert client.post("/api/runs/start", json=payload).status_code == 409


def test_start_rejects_live_flags_and_credentials():
    client = make_client()
    payload = {
        "budget_mode": "portfolio",
        "amount": "10000",
        "max_leverage": "5",
        "live": True,
        "api_key": "must-not-be-accepted",
    }

    response = client.post("/api/runs/start", json=payload)

    assert response.status_code == 422


@respx.mock
def test_bybit_connection_verifies_credentials_without_echoing_them():
    respx.get("https://api.bybit.com/v5/market/time").mock(
        return_value=httpx.Response(
            200,
            json={
                "retCode": 0,
                "retMsg": "OK",
                "result": {},
                "time": 1_700_000_000_000,
            },
        )
    )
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
                            "totalEquity": "456.78",
                            "totalAvailableBalance": "400.00",
                        }
                    ]
                },
                "time": 1_700_000_000_000,
            },
        )
    )
    client = make_client()

    response = client.post(
        "/api/exchanges/bybit/verify",
        json={
            "environment": "mainnet",
            "account_type": "UNIFIED",
            "api_key": "browser-only-key",
            "secret": "browser-only-secret",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["connected"] is True
    assert payload["key_hint"] == "...-key"
    assert payload["total_equity"] == "456.78"
    assert "browser-only-key" not in response.text
    assert "browser-only-secret" not in response.text


def test_engine_can_be_enabled_after_run_starts():
    client = make_client()
    start = client.post(
        "/api/runs/start",
        json={
            "budget_mode": "portfolio",
            "amount": "10000",
            "engine_ids": ["milk"],
        },
    )
    assert start.status_code == 201

    response = client.patch("/api/engines/krieg", json={"enabled": True})

    assert response.status_code == 200
    assert response.json()["engine_id"] == "krieg"
    assert response.json()["enabled"] is True
    engines = client.get("/api/engines").json()
    assert set(engines["enabled_engine_ids"]) == {"milk", "krieg"}
