from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from tarsky.agents.factory import ALL_ENGINE_IDS, build_engine_registry
from tarsky.agents.performance import (
    InMemoryPerformanceRepository,
    PerformanceService,
)
from tarsky.agents.registry import EngineRegistry
from tarsky.config import Settings
from tarsky.market.bybit import BybitPublicClient
from tarsky.paper.broker import PaperBroker
from tarsky.paper.portfolio import PaperPortfolio
from tarsky.persistence.database import Database
from tarsky.persistence.journal import SqlAlchemyTradingJournal
from tarsky.persistence.repositories import RunRepository
from tarsky.risk.engine import RiskEngine, RiskLimits
from tarsky.services.position_monitor import PositionMonitor
from tarsky.services.trader import CycleResult, TraderService


@dataclass
class ActiveRuntime:
    run_id: str
    config: dict[str, Any]
    portfolio: PaperPortfolio
    monitor: PositionMonitor
    registry: EngineRegistry
    performance: PerformanceService


class TarskyRuntime:
    def __init__(self, settings: Settings, database: Database) -> None:
        self.settings = settings
        self.database = database
        self._active: ActiveRuntime | None = None

    def start(self, config: dict[str, Any]) -> Any:
        with self.database.session() as session:
            run = RunRepository(session).start(config)
            session.commit()
        self._active = self._build_active(run.id, config)
        return run

    async def stop(self, reason: str = "manual") -> Any | None:
        with self.database.session() as session:
            repository = RunRepository(session)
            active = repository.active()
            if active is None:
                return None
            stopped = repository.stop(active.id, reason)
            session.commit()
        if self._active is not None:
            await self._active.registry.close()
        self._active = None
        return stopped

    async def emergency_stop(self) -> tuple[Any | None, list[Any]]:
        active_runtime = self._restore_active()
        events: list[Any] = []
        if active_runtime is not None:
            events = await active_runtime.monitor.emergency_stop(
                timestamp_ms=self._now_ms()
            )
            await active_runtime.registry.close()
        with self.database.session() as session:
            repository = RunRepository(session)
            active = repository.active()
            if active is None:
                return None, events
            stopped = repository.kill(active.id, "emergency_stop")
            session.commit()
        self._active = None
        return stopped, events

    def active_row(self) -> Any | None:
        with self.database.session() as session:
            return RunRepository(session).active()

    def dashboard(self) -> dict[str, Any]:
        active = self.active_row()
        runtime = self._restore_active()
        snapshot = runtime.portfolio.snapshot() if runtime is not None else None
        return {
            "active_run": self._run_payload(active) if active is not None else None,
            "portfolio": (
                snapshot.model_dump(mode="json") if snapshot is not None else None
            ),
            "positions": (
                [
                    position.model_dump(mode="json")
                    for position in runtime.portfolio.positions()
                ]
                if runtime is not None
                else []
            ),
            "engines": runtime.registry.health() if runtime is not None else {},
        }

    def engine_status(self) -> dict[str, Any]:
        runtime = self._restore_active()
        if runtime is None:
            raise LookupError("no active Tarsky run")
        return {
            "enabled_engine_ids": list(runtime.config.get("engine_ids") or []),
            "health": runtime.registry.health(),
        }

    def set_engine_enabled(self, engine_id: str, enabled: bool) -> dict[str, Any]:
        runtime = self._restore_active()
        if runtime is None:
            raise LookupError("no active Tarsky run")
        if engine_id not in runtime.registry.engine_ids():
            raise KeyError(f"unknown engine {engine_id}")
        interval_ms = self.settings.scan_interval_minutes * 60_000
        effective_ms = (self._now_ms() // interval_ms + 1) * interval_ms
        effective_cycle_id = f"{runtime.run_id}:{effective_ms}"
        runtime.registry.set_enabled(
            engine_id,
            enabled,
            effective_cycle_id=effective_cycle_id,
        )
        selected = set(runtime.config.get("engine_ids") or [])
        if enabled:
            selected.add(engine_id)
        else:
            selected.discard(engine_id)
        runtime.config = {
            **runtime.config,
            "engine_ids": [
                candidate for candidate in ALL_ENGINE_IDS if candidate in selected
            ],
        }
        with self.database.session() as session:
            RunRepository(session).update_config(runtime.run_id, runtime.config)
            session.commit()
        return {
            "engine_id": engine_id,
            "enabled": enabled,
            "effective_cycle_id": effective_cycle_id,
        }

    async def run_once(
        self,
        *,
        max_new_positions: int | None = None,
    ) -> CycleResult:
        runtime = self._restore_active()
        if runtime is None:
            raise LookupError("no active Tarsky run")
        async with BybitPublicClient(base_url=self.settings.bybit_rest_url) as market:
            server_time_ms = await market.get_server_time_ms()
            interval_ms = self.settings.scan_interval_minutes * 60_000
            cycle_time_ms = server_time_ms // interval_ms * interval_ms
            service = TraderService(
                run_id=runtime.run_id,
                market=market,
                engine_gateway=runtime.registry,
                risk_engine=self._risk_engine(
                    runtime.config,
                    max_new_positions=max_new_positions,
                ),
                broker=PaperBroker(),
                portfolio=runtime.portfolio,
                journal=SqlAlchemyTradingJournal(self.database),
                candidate_limit=self.settings.top_candidate_count,
                performance=runtime.performance,
                weighting=str(runtime.config.get("weighting", "performance")),
            )
            return await service.run_cycle(
                cycle_time_ms,
                max_new_positions=max_new_positions,
            )

    def demo_trader(self, market: BybitPublicClient) -> TraderService:
        runtime = self._restore_active()
        if runtime is None:
            raise LookupError(
                "start Tarsky and select agents before creating a demo preview"
            )
        return TraderService(
            run_id=f"{runtime.run_id}:demo",
            market=market,
            engine_gateway=runtime.registry,
            risk_engine=RiskEngine(
                RiskLimits(portfolio_budget=Decimal("10000"))
            ),
            broker=PaperBroker(),
            portfolio=PaperPortfolio(initial_cash=Decimal("10000")),
            candidate_limit=self.settings.top_candidate_count,
            performance=runtime.performance,
            weighting=str(
                runtime.config.get("weighting", "performance")
            ),
        )

    def _restore_active(self) -> ActiveRuntime | None:
        active = self.active_row()
        if active is None:
            self._active = None
            return None
        if self._active is None or self._active.run_id != active.id:
            self._active = self._build_active(active.id, active.config)
        return self._active

    def _build_active(self, run_id: str, config: dict[str, Any]) -> ActiveRuntime:
        amount = Decimal(str(config["amount"]))
        portfolio = PaperPortfolio(initial_cash=amount)
        selected = set(config.get("engine_ids") or ["original_tars"])
        registry = build_engine_registry(list(ALL_ENGINE_IDS))
        for engine_id in ALL_ENGINE_IDS:
            if engine_id not in selected:
                registry.set_enabled(engine_id, False, effective_cycle_id="")
        return ActiveRuntime(
            run_id=run_id,
            config=config,
            portfolio=portfolio,
            monitor=PositionMonitor(portfolio),
            registry=registry,
            performance=PerformanceService(InMemoryPerformanceRepository()),
        )

    @staticmethod
    def _risk_engine(
        config: dict[str, Any],
        *,
        max_new_positions: int | None = None,
    ) -> RiskEngine:
        amount = Decimal(str(config["amount"]))
        budget_mode = config.get("budget_mode", "portfolio")
        return RiskEngine(
            RiskLimits(
                portfolio_budget=amount,
                fixed_trade_amount=amount if budget_mode == "fixed" else None,
                max_position_notional=(
                    amount / Decimal(max_new_positions)
                    if max_new_positions is not None
                    else None
                ),
                max_daily_loss_pct=Decimal(
                    str(config.get("daily_loss_pct", "3"))
                ),
                max_leverage=Decimal(str(config.get("max_leverage", "5"))),
            )
        )

    @staticmethod
    def _run_payload(run: Any) -> dict[str, Any]:
        return {
            "id": run.id,
            "status": run.status,
            "config": run.config,
            "started_at_ms": run.started_at_ms,
            "stopped_at_ms": run.stopped_at_ms,
            "stop_reason": run.stop_reason,
        }

    @staticmethod
    def _now_ms() -> int:
        import time

        return time.time_ns() // 1_000_000
