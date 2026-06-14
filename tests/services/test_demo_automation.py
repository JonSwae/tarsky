from decimal import Decimal
from types import SimpleNamespace

import pytest

from tarsky.demo.models import (
    DemoBatchPreview,
    DemoCapitalStatus,
    DemoCycleConfig,
    DemoExecutionResult,
    DemoMonitorStatus,
)
from tarsky.services.demo import DemoExecutionError
from tarsky.services.demo_automation import DemoAutomationController


def capital(*, emergency: bool = False) -> DemoCapitalStatus:
    return DemoCapitalStatus(
        total_equity=Decimal("92000" if emergency else "100000"),
        protected_reserve=Decimal("90000"),
        earned_sleeve=Decimal("10000"),
        reserve_capacity=Decimal("2000" if emergency else "10000"),
        gross_sleeve=Decimal("2000" if emergency else "10000"),
        committed_margin=Decimal("0"),
        deployable_capital=Decimal("0" if emergency else "10000"),
        distance_to_entry_stop=Decimal("-3000" if emergency else "5000"),
        distance_to_emergency=Decimal("0" if emergency else "8000"),
        target_progress=Decimal("0.02" if emergency else "0.11"),
        entries_enabled=not emergency,
        emergency_close=emergency,
        target_reached=False,
    )


class FakeRuntime:
    def __init__(self) -> None:
        self.active = None
        self.started_configs = []
        self.trader = object()

    def active_row(self):
        return self.active

    def start(self, config):
        self.started_configs.append(config)
        self.active = SimpleNamespace(id="run-1")
        return self.active

    def demo_trader(self, market):
        assert market is not None
        return self.trader


class FakeClient:
    def __init__(self, events, **kwargs) -> None:
        self.events = events
        self.kwargs = kwargs

    async def __aenter__(self):
        self.events.append(("client_enter", self.kwargs["api_key"]))
        return self

    async def __aexit__(self, *_):
        self.events.append(("client_exit", ""))

    async def account_snapshot(self):
        return {
            "account_type": "UNIFIED",
            "total_equity": Decimal("100000"),
            "available_balance": Decimal("100000"),
            "initial_margin": Decimal("0"),
            "unrealized_pnl": Decimal("0"),
        }


class FakeMarket:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def get_server_time_ms(self):
        return 1_000


class FakeService:
    def __init__(self, scenario, **kwargs) -> None:
        self.scenario = scenario
        self.kwargs = kwargs

    async def activate(self):
        self.scenario["activations"] += 1
        return SimpleNamespace(status="active")

    async def monitor(self):
        self.scenario["monitors"] += 1
        if self.scenario.get("monitor_error"):
            raise RuntimeError(self.scenario["monitor_error"])
        emergency = self.scenario.get("emergency", False)
        return DemoMonitorStatus(
            capital=capital(emergency=emergency),
            entries_enabled=not emergency,
            emergency_close=emergency,
            target_reached=False,
            managed_order_count=0,
            managed_position_count=0,
            cancelled_order_count=0,
            closed_position_count=0,
        )

    async def preview(self, config):
        self.scenario["previews"] += 1
        assert config.max_positions == 5
        return DemoBatchPreview(
            id=f"preview-{self.scenario['previews']}",
            created_at_ms=1_000,
            expires_at_ms=61_000,
            capital=capital(),
            orders=(),
        )

    async def execute(self, preview_id, *, confirmed):
        self.scenario["executions"] += 1
        assert confirmed is True
        return DemoExecutionResult(
            preview_id=preview_id,
            status="executed",
        )

    async def emergency_stop(self):
        self.scenario["emergency_stops"] += 1
        return DemoMonitorStatus(
            capital=capital(emergency=True),
            entries_enabled=False,
            emergency_close=True,
            target_reached=False,
            managed_order_count=0,
            managed_position_count=0,
            cancelled_order_count=0,
            closed_position_count=0,
        )


def controller(scenario):
    events = []
    runtime = FakeRuntime()
    value = DemoAutomationController(
        settings=SimpleNamespace(bybit_rest_url="https://api.bybit.com"),
        database=object(),
        runtime=runtime,
        demo_client_factory=lambda **kwargs: FakeClient(events, **kwargs),
        market_client_factory=lambda **_: FakeMarket(),
        service_factory=lambda **kwargs: FakeService(scenario, **kwargs),
        policy_active=lambda: scenario.get("policy_active", False),
        clock_ms=lambda: 2_000,
    )
    return value, runtime, events


async def test_start_requires_explicit_authorization():
    scenario = {}
    automation, _, _ = controller(scenario)

    with pytest.raises(DemoExecutionError, match="authorization"):
        await automation.start(
            api_key="demo-key",
            secret="demo-secret",
            config=DemoCycleConfig(),
            run_config={},
            confirmed=False,
        )

    assert automation.status()["active"] is False


async def test_server_keeps_trading_from_in_memory_credentials():
    scenario = {
        "policy_active": False,
        "activations": 0,
        "monitors": 0,
        "previews": 0,
        "executions": 0,
        "emergency_stops": 0,
    }
    automation, runtime, events = controller(scenario)

    started = await automation.start(
        api_key="browser-demo-key",
        secret="browser-demo-secret",
        config=DemoCycleConfig(),
        run_config={"amount": "10000", "engine_ids": ["milk", "krieg"]},
        confirmed=True,
    )
    await automation.run_cycle()

    assert runtime.started_configs
    assert scenario["activations"] == 1
    assert scenario["previews"] == 2
    assert started["active"] is True
    assert started["last_monitor"]["capital"]["total_equity"] == "100000"
    assert automation.status()["credentials_loaded_in_memory"] is True
    assert "browser-demo-key" not in str(automation.status())
    assert "browser-demo-secret" not in str(automation.status())
    assert ("client_enter", "browser-demo-key") in events


async def test_stop_forgets_in_memory_credentials():
    scenario = {
        "policy_active": True,
        "activations": 0,
        "monitors": 0,
        "previews": 0,
        "executions": 0,
        "emergency_stops": 0,
    }
    automation, _, _ = controller(scenario)
    await automation.start(
        api_key="demo-key",
        secret="demo-secret",
        config=DemoCycleConfig(),
        run_config={"amount": "10000"},
        confirmed=True,
    )

    stopped = automation.stop("manual")

    assert stopped["active"] is False
    assert stopped["credentials_loaded_in_memory"] is False


async def test_emergency_uses_memory_credentials_then_forgets_them():
    scenario = {
        "policy_active": True,
        "activations": 0,
        "monitors": 0,
        "previews": 0,
        "executions": 0,
        "emergency_stops": 0,
    }
    automation, _, _ = controller(scenario)
    await automation.start(
        api_key="demo-key",
        secret="demo-secret",
        config=DemoCycleConfig(),
        run_config={"amount": "10000"},
        confirmed=True,
    )

    result = await automation.emergency_stop()

    assert result.emergency_close is True
    assert scenario["emergency_stops"] == 1
    assert automation.status()["active"] is False
    assert automation.status()["credentials_loaded_in_memory"] is False


async def test_emergency_monitor_deactivates_scheduler():
    scenario = {
        "policy_active": True,
        "activations": 0,
        "monitors": 0,
        "previews": 0,
        "executions": 0,
        "emergency_stops": 0,
        "emergency": True,
    }
    automation, _, _ = controller(scenario)

    status = await automation.start(
        api_key="demo-key",
        secret="demo-secret",
        config=DemoCycleConfig(),
        run_config={"amount": "10000"},
        confirmed=True,
    )

    assert status["active"] is False
    assert status["last_cycle_status"] == "emergency_halted"


async def test_cycle_errors_redact_in_memory_credentials():
    scenario = {
        "policy_active": True,
        "activations": 0,
        "monitors": 0,
        "previews": 0,
        "executions": 0,
        "emergency_stops": 0,
        "monitor_error": "demo-key demo-secret",
    }
    automation, _, _ = controller(scenario)

    status = await automation.start(
        api_key="demo-key",
        secret="demo-secret",
        config=DemoCycleConfig(),
        run_config={"amount": "10000"},
        confirmed=True,
    )

    assert status["last_cycle_status"] == "error"
    assert "demo-key" not in status["last_error"]
    assert "demo-secret" not in status["last_error"]
