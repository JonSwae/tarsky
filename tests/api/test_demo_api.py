from fastapi.testclient import TestClient
from sqlalchemy import text

from tarsky.api import create_app
from tarsky.config import Settings
from tarsky.market.bybit_demo import DEMO_BASE_URL
from tarsky.persistence.database import Database


class FakeDemoClient:
    created_with: list[dict[str, object]] = []
    total_equity = "100000"

    def __init__(self, **kwargs):
        self.created_with.append(kwargs)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def account_snapshot(self):
        return {
            "account_type": "UNIFIED",
            "total_equity": self.total_equity,
            "available_balance": self.total_equity,
            "initial_margin": "0",
            "unrealized_pnl": "0",
        }


def make_client(monkeypatch):
    FakeDemoClient.created_with.clear()
    FakeDemoClient.total_equity = "100000"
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


def test_demo_activation_supports_account_relative_twenty_thousand_sleeve(
    monkeypatch,
):
    client, _, _ = make_client(monkeypatch)
    FakeDemoClient.total_equity = "265921.20"

    response = client.post(
        "/api/demo/activate",
        json={
            **credentials(),
            "initial_sleeve": "20000",
            "reserve_floor": "245921.20",
            "target_equity": "395921.20",
        },
    )

    assert response.status_code == 200
    policy = response.json()["policy"]
    assert policy["initial_sleeve"] == "20000"
    assert policy["reserve_floor"] == "245921.20"
    assert policy["emergency_equity"] == "249921.20"
    assert policy["entry_stop_equity"] == "255921.20"
    assert policy["target_equity"] == "395921.20"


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


class FakeAutomation:
    def __init__(self):
        self.started = None
        self.stopped = False
        self.emergency = False

    async def start(self, **kwargs):
        self.started = kwargs
        return {
            "active": True,
            "credentials_loaded_in_memory": True,
            "continues_without_browser": True,
        }

    def stop(self, reason):
        self.stopped = True
        return {
            "active": False,
            "credentials_loaded_in_memory": False,
            "stop_reason": reason,
        }

    async def emergency_stop(self):
        self.emergency = True
        return type(
            "EmergencyResult",
            (),
            {
                "model_dump": lambda self, mode: {
                    "emergency_close": True,
                    "closed_position_count": 1,
                }
            },
        )()

    def status(self):
        return {
            "active": self.started is not None and not self.stopped,
            "credentials_loaded_in_memory": self.started is not None,
            "continues_without_browser": True,
        }


def test_server_autonomy_can_start_without_browser_owned_interval(
    monkeypatch,
):
    client, _, app = make_client(monkeypatch)
    automation = FakeAutomation()
    app.state.demo_automation = automation

    response = client.post(
        "/api/demo/autonomy/start",
        json={
            **credentials(),
            "confirmed": True,
            "engine_ids": ["milk", "krieg"],
            "weighting": "performance",
            "amount": "20000",
            "max_positions": 5,
            "max_leverage": "5",
        },
    )

    assert response.status_code == 200
    assert response.json()["active"] is True
    assert response.json()["continues_without_browser"] is True
    assert automation.started["api_key"] == "browser-demo-key"
    assert automation.started["run_config"]["engine_ids"] == [
        "milk",
        "krieg",
    ]
    assert automation.started["run_config"]["amount"] == "20000"
    assert "browser-demo-key" not in response.text
    assert "browser-demo-secret" not in response.text
    assert (
        "/api/demo/autonomy/start"
        in {route.path for route in app.routes}
    )


def test_interface_can_pause_and_emergency_stop_server_autonomy(
    monkeypatch,
):
    client, _, app = make_client(monkeypatch)
    automation = FakeAutomation()
    automation.started = {}
    app.state.demo_automation = automation

    stopped = client.post("/api/demo/autonomy/stop")
    assert stopped.status_code == 200
    assert stopped.json()["active"] is False
    assert automation.stopped is True

    automation.stopped = False
    emergency = client.post("/api/demo/autonomy/emergency-stop")
    assert emergency.status_code == 200
    assert emergency.json()["emergency_close"] is True
    assert automation.emergency is True


def test_demo_status_reports_server_automation_state(monkeypatch):
    client, _, app = make_client(monkeypatch)
    automation = FakeAutomation()
    automation.started = {}
    app.state.demo_automation = automation

    response = client.get("/api/demo/status")

    assert response.status_code == 200
    assert response.json()["automation"]["active"] is True
    assert (
        response.json()["automation"]["continues_without_browser"]
        is True
    )
