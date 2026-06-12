from fastapi.testclient import TestClient
from sqlalchemy import text

from tarsky.api import create_app
from tarsky.config import Settings
from tarsky.market.bybit_demo import DEMO_BASE_URL
from tarsky.persistence.database import Database


class FakeDemoClient:
    created_with: list[dict[str, object]] = []

    def __init__(self, **kwargs):
        self.created_with.append(kwargs)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def account_snapshot(self):
        return {
            "account_type": "UNIFIED",
            "total_equity": "100000",
            "available_balance": "100000",
            "initial_margin": "0",
            "unrealized_pnl": "0",
        }


def make_client(monkeypatch):
    FakeDemoClient.created_with.clear()
    monkeypatch.setattr("tarsky.api.BybitDemoClient", FakeDemoClient)
    database = Database("sqlite+pysqlite:///:memory:")
    app = create_app(
        settings=Settings(database_url="sqlite+pysqlite:///:memory:"),
        database=database,
    )
    return TestClient(app), database, app


def credentials():
    return {
        "api_key": "browser-demo-key",
        "secret": "browser-demo-secret",
    }


def test_demo_verification_uses_exact_demo_domain_and_never_echoes_secrets(
    monkeypatch,
):
    client, _, _ = make_client(monkeypatch)

    response = client.post(
        "/api/exchanges/bybit-demo/verify",
        json=credentials(),
    )

    assert response.status_code == 200
    assert response.json()["environment"] == "demo"
    assert response.json()["total_equity"] == "100000"
    assert FakeDemoClient.created_with[-1]["base_url"] == DEMO_BASE_URL
    assert "browser-demo-key" not in response.text
    assert "browser-demo-secret" not in response.text


def test_demo_activation_persists_policy_but_not_credentials(monkeypatch):
    client, database, _ = make_client(monkeypatch)
    payload = {
        **credentials(),
        "initial_sleeve": "10000",
        "reserve_floor": "90000",
        "target_equity": "180000",
    }

    response = client.post("/api/demo/activate", json=payload)
    status = client.get("/api/demo/status")

    assert response.status_code == 200
    assert status.status_code == 200
    assert status.json()["policy"]["status"] == "active"
    with database.engine.connect() as connection:
        stored = "\n".join(
            str(row)
            for table in (
                "demo_policies",
                "demo_previews",
                "demo_managed_orders",
                "demo_executions",
            )
            for row in connection.execute(text(f"SELECT * FROM {table}"))
        )
    assert "browser-demo-key" not in stored
    assert "browser-demo-secret" not in stored


def test_demo_execute_requires_explicit_confirmation(monkeypatch):
    client, _, _ = make_client(monkeypatch)

    response = client.post(
        "/api/demo/cycles/execute",
        json={
            **credentials(),
            "preview_id": "preview-1",
            "confirmed": False,
        },
    )

    assert response.status_code == 400
    assert "confirmation" in response.json()["detail"].lower()


def test_demo_monitor_and_emergency_require_request_local_credentials(
    monkeypatch,
):
    client, _, _ = make_client(monkeypatch)

    assert client.post("/api/demo/monitor", json={}).status_code == 422
    assert client.post("/api/demo/emergency-stop", json={}).status_code == 422


def test_no_mainnet_order_endpoint_exists(monkeypatch):
    _, _, app = make_client(monkeypatch)
    routes = {route.path for route in app.routes}

    assert "/api/mainnet/order" not in routes
    assert "/api/exchanges/bybit/order" not in routes
    assert "/api/demo/cycles/execute" in routes
