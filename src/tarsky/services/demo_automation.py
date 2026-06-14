from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from tarsky.demo.models import DemoCycleConfig, DemoMonitorStatus
from tarsky.market.bybit import BybitPublicClient
from tarsky.market.bybit_demo import (
    DEMO_BASE_URL,
    BybitDemoClient,
)
from tarsky.persistence.database import Database
from tarsky.persistence.demo import DemoRepository
from tarsky.services.demo import DemoExecutionError, DemoTradingService
from tarsky.services.runtime import TarskyRuntime


class AsyncContextFactory(Protocol):
    def __call__(self, **kwargs: Any) -> Any: ...


@dataclass
class _MemoryCredentials:
    api_key: str
    secret: str

    def __repr__(self) -> str:
        return "_MemoryCredentials(<redacted>)"


class DemoAutomationController:
    def __init__(
        self,
        *,
        settings: Any,
        database: Database,
        runtime: TarskyRuntime,
        demo_client_factory: AsyncContextFactory = BybitDemoClient,
        market_client_factory: AsyncContextFactory = BybitPublicClient,
        service_factory: Callable[..., DemoTradingService] = DemoTradingService,
        policy_active: Callable[[], bool] | None = None,
        clock_ms: Callable[[], int] | None = None,
    ) -> None:
        self.settings = settings
        self.database = database
        self.runtime = runtime
        self._demo_client_factory = demo_client_factory
        self._market_client_factory = market_client_factory
        self._service_factory = service_factory
        self._policy_active = policy_active or self._has_active_policy
        self._clock_ms = clock_ms or (
            lambda: time.time_ns() // 1_000_000
        )
        self._credentials: _MemoryCredentials | None = None
        self._config = DemoCycleConfig()
        self._active = False
        self._started_at_ms: int | None = None
        self._last_cycle_at_ms: int | None = None
        self._last_cycle_status: str | None = None
        self._last_error: str | None = None
        self._stop_reason: str | None = None
        self._last_monitor: DemoMonitorStatus | None = None
        self._lock = asyncio.Lock()

    async def start(
        self,
        *,
        api_key: str,
        secret: str,
        config: DemoCycleConfig,
        run_config: dict[str, Any],
        confirmed: bool,
    ) -> dict[str, Any]:
        if not confirmed:
            raise DemoExecutionError(
                "explicit server autonomy authorization is required"
            )
        async with self._demo_client(api_key, secret) as client:
            await client.account_snapshot()
            if not self._policy_active():
                service = self._service_factory(
                    database=self.database,
                    trader=None,
                    client=client,
                    clock_ms=self._clock_ms,
                )
                await service.activate()

        if self.runtime.active_row() is None:
            self.runtime.start(run_config)

        self._credentials = _MemoryCredentials(
            api_key=api_key,
            secret=secret,
        )
        self._config = config
        self._active = True
        self._started_at_ms = self._clock_ms()
        self._last_error = None
        self._stop_reason = None
        await self.run_cycle()
        return self.status()

    def stop(self, reason: str = "manual") -> dict[str, Any]:
        self._active = False
        self._credentials = None
        self._stop_reason = reason
        if self._last_cycle_status not in {"emergency_halted", "halted"}:
            self._last_cycle_status = "stopped"
        return self.status()

    async def run_cycle(self) -> dict[str, Any]:
        async with self._lock:
            credentials = self._credentials
            if not self._active or credentials is None:
                return self.status()
            self._last_cycle_at_ms = self._clock_ms()
            try:
                async with self._market_client_factory(
                    base_url=self.settings.bybit_rest_url
                ) as market:
                    server_time_ms = await market.get_server_time_ms()
                    trader = self.runtime.demo_trader(market)
                    async with self._demo_client(
                        credentials.api_key,
                        credentials.secret,
                    ) as client:
                        service = self._service_factory(
                            database=self.database,
                            trader=trader,
                            client=client,
                            clock_ms=lambda: server_time_ms,
                        )
                        monitor = await service.monitor()
                        self._last_monitor = monitor
                        if monitor.emergency_close:
                            self._last_cycle_status = "emergency_halted"
                            self._last_error = None
                            self.stop("capital_policy")
                            return self.status()
                        preview = await service.preview(self._config)
                        if not preview.orders:
                            self._last_cycle_status = "no_qualified_orders"
                            self._last_error = None
                            return self.status()
                        if not self._active:
                            return self.status()
                        result = await service.execute(
                            preview.id,
                            confirmed=True,
                        )
                        self._last_cycle_status = result.status
                        self._last_error = None
                        if result.status == "halted":
                            self.stop("execution_halted")
            except Exception as error:
                self._last_cycle_status = "error"
                self._last_error = self._safe_error(error, credentials)
            return self.status()

    async def emergency_stop(self) -> DemoMonitorStatus:
        self._active = False
        async with self._lock:
            credentials = self._credentials
            if credentials is None:
                raise DemoExecutionError(
                    "server autonomy has no in-memory demo credentials"
                )
            try:
                async with self._demo_client(
                    credentials.api_key,
                    credentials.secret,
                ) as client:
                    service = self._service_factory(
                        database=self.database,
                        trader=None,
                        client=client,
                        clock_ms=self._clock_ms,
                    )
                    result = await service.emergency_stop()
                    self._last_monitor = result
            finally:
                self.stop("manual_emergency_stop")
        return result

    def status(self) -> dict[str, Any]:
        return {
            "active": self._active,
            "credentials_loaded_in_memory": self._credentials is not None,
            "started_at_ms": self._started_at_ms,
            "last_cycle_at_ms": self._last_cycle_at_ms,
            "last_cycle_status": self._last_cycle_status,
            "last_error": self._last_error,
            "stop_reason": self._stop_reason,
            "last_monitor": (
                self._last_monitor.model_dump(mode="json")
                if self._last_monitor is not None
                else None
            ),
            "schedule": "0,15,30,45 minutes UTC",
            "continues_without_browser": True,
        }

    def _demo_client(self, api_key: str, secret: str) -> Any:
        return self._demo_client_factory(
            api_key=api_key,
            secret=secret,
            base_url=DEMO_BASE_URL,
        )

    def _has_active_policy(self) -> bool:
        with self.database.session() as session:
            return DemoRepository(session).active_policy() is not None

    @staticmethod
    def _safe_error(
        error: Exception,
        credentials: _MemoryCredentials,
    ) -> str:
        message = f"{type(error).__name__}: {str(error)}"
        for secret_value in (credentials.api_key, credentials.secret):
            if secret_value:
                message = message.replace(secret_value, "<redacted>")
        return message[:500]
