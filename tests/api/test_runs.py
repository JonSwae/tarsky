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
