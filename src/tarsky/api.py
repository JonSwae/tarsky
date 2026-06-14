from __future__ import annotations

from decimal import Decimal
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from tarsky.config import Settings
from tarsky.demo.models import DemoCycleConfig
from tarsky.demo.policy import DemoCapitalPolicy
from tarsky.market.bybit import BybitApiError, BybitPublicClient
from tarsky.market.bybit_demo import (
    DEMO_BASE_URL,
    BybitDemoClient,
    BybitDemoError,
)
from tarsky.market.bybit_private import BybitPrivateClient
from tarsky.persistence.database import Database
from tarsky.persistence.demo import DemoRepository
from tarsky.persistence.repositories import ActiveRunExists
from tarsky.services.demo import DemoExecutionError, DemoTradingService
from tarsky.services.demo_automation import DemoAutomationController
from tarsky.services.runtime import TarskyRuntime


KNOWN_ENGINES = {
    "milk",
    "krieg",
    "blitz",
    "original_tars",
    "learning_tars",
}


class StartRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    budget_mode: Literal["portfolio", "fixed"] = "portfolio"
    amount: Decimal = Field(gt=0)
    max_leverage: Decimal = Field(default=Decimal("5"), ge=1)
    daily_loss_pct: Decimal = Field(default=Decimal("3"), gt=0, le=100)
    engine_ids: list[str] = Field(
        default_factory=lambda: [
            "milk",
            "krieg",
            "blitz",
            "original_tars",
            "learning_tars",
        ],
        min_length=1,
    )
    weighting: Literal["performance", "equal"] = "performance"
    engine_selection: Literal["adaptive", "fixed"] = "adaptive"
    market_selection: Literal["autonomous", "manual"] = "autonomous"
    symbols: list[str] = Field(default_factory=list)

    @field_validator("engine_ids")
    @classmethod
    def validate_engines(cls, engine_ids: list[str]) -> list[str]:
        normalized = list(dict.fromkeys(item.strip().lower() for item in engine_ids))
        unknown = set(normalized) - KNOWN_ENGINES
        if unknown:
            raise ValueError(f"unknown engines: {', '.join(sorted(unknown))}")
        return normalized

    @field_validator("symbols")
    @classmethod
    def normalize_symbols(cls, symbols: list[str]) -> list[str]:
        return list(dict.fromkeys(symbol.strip().upper() for symbol in symbols))


class EngineToggleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class BybitVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    environment: Literal["mainnet", "testnet"] = "mainnet"
    account_type: Literal["UNIFIED"] = "UNIFIED"
    api_key: SecretStr = Field(min_length=8, max_length=256)
    secret: SecretStr = Field(min_length=8, max_length=512)


class DemoCredentialsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_key: SecretStr = Field(min_length=8, max_length=256)
    secret: SecretStr = Field(min_length=8, max_length=512)


class DemoActivateRequest(DemoCredentialsRequest):
    initial_sleeve: Decimal = Field(
        default=Decimal("10000"),
        gt=0,
        le=Decimal("1000000"),
    )
    reserve_floor: Decimal = Field(
        default=Decimal("90000"),
        ge=0,
    )
    target_equity: Decimal = Field(
        default=Decimal("180000"),
        gt=0,
    )


class DemoPreviewRequest(DemoCredentialsRequest):
    max_positions: int = Field(default=5, ge=1, le=8)
    max_leverage: Decimal = Field(default=Decimal("5"), ge=1, le=10)
    default_stop_distance_pct: Decimal = Field(
        default=Decimal("2"),
        gt=0,
        le=10,
    )
    reward_to_risk: Decimal = Field(default=Decimal("2"), gt=0, le=10)
    slippage_tolerance_pct: Decimal = Field(
        default=Decimal("1"),
        gt=0,
        le=10,
    )


class DemoExecuteRequest(DemoCredentialsRequest):
    preview_id: str = Field(min_length=1, max_length=100)
    confirmed: bool


class DemoAutonomyStartRequest(DemoCredentialsRequest):
    confirmed: bool
    amount: Decimal = Field(
        default=Decimal("10000"),
        gt=0,
        le=Decimal("1000000"),
    )
    max_positions: int = Field(default=5, ge=1, le=8)
    max_leverage: Decimal = Field(default=Decimal("5"), ge=1, le=10)
    default_stop_distance_pct: Decimal = Field(
        default=Decimal("2"),
        gt=0,
        le=10,
    )
    reward_to_risk: Decimal = Field(default=Decimal("2"), gt=0, le=10)
    slippage_tolerance_pct: Decimal = Field(
        default=Decimal("1"),
        gt=0,
        le=10,
    )
    daily_loss_pct: Decimal = Field(default=Decimal("3"), gt=0, le=100)
    engine_ids: list[str] = Field(
        default_factory=lambda: [
            "milk",
            "krieg",
            "blitz",
            "original_tars",
            "learning_tars",
        ],
        min_length=1,
    )
    weighting: Literal["performance", "equal"] = "performance"

    @field_validator("engine_ids")
    @classmethod
    def validate_engines(cls, engine_ids: list[str]) -> list[str]:
        normalized = list(
            dict.fromkeys(item.strip().lower() for item in engine_ids)
        )
        unknown = set(normalized) - KNOWN_ENGINES
        if unknown:
            raise ValueError(
                f"unknown engines: {', '.join(sorted(unknown))}"
            )
        return normalized


def create_app(
    *,
    settings: Settings | None = None,
    database: Database | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings()
    resolved_database = database or Database(resolved_settings.database_url)
    resolved_database.create_all()
    runtime = TarskyRuntime(resolved_settings, resolved_database)

    app = FastAPI(title="Tarsky", version="0.1.0")
    app.state.settings = resolved_settings
    app.state.database = resolved_database
    app.state.runtime = runtime
    app.state.demo_automation = DemoAutomationController(
        settings=resolved_settings,
        database=resolved_database,
        runtime=runtime,
    )
    app.state.demo_service_factory = (
        lambda *, client, trader=None, clock_ms=None: DemoTradingService(
            database=resolved_database,
            trader=trader,
            client=client,
            clock_ms=clock_ms,
        )
    )

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "execution_mode": "paper"}

    @app.get("/api/preflight")
    def preflight() -> dict[str, object]:
        return {
            "ready": True,
            "execution_mode": "paper",
            "bybit_data_environment": "mainnet",
            "credential_verification_available": True,
            "private_credentials_persisted": False,
            "live_order_route_available": False,
            "bybit_demo_trading_available": True,
            "bybit_demo_private_domain": DEMO_BASE_URL,
            "browser_required_for_demo_autonomy": False,
            "demo_credentials_storage": "server_process_memory_only",
            "configured_engine_runtime": "isolated_workers",
        }

    @app.post("/api/exchanges/bybit/verify")
    async def verify_bybit(
        request: BybitVerifyRequest,
    ) -> dict[str, object]:
        api_key = request.api_key.get_secret_value()
        secret = request.secret.get_secret_value()
        base_url = (
            "https://api.bybit.com"
            if request.environment == "mainnet"
            else "https://api-testnet.bybit.com"
        )
        try:
            async with BybitPrivateClient(
                api_key=api_key,
                secret=secret,
                base_url=base_url,
            ) as client:
                account = await client.verify_account()
        except BybitApiError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {
            "connected": True,
            "exchange": "bybit",
            "environment": request.environment,
            "account_type": account["account_type"],
            "key_hint": f"...{api_key[-4:]}",
            "total_equity": account["total_equity"],
            "available_balance": account["available_balance"],
            "credentials_persisted_by_server": False,
        }

    @app.post("/api/exchanges/bybit-demo/verify")
    async def verify_bybit_demo(
        request: DemoCredentialsRequest,
    ) -> dict[str, object]:
        try:
            async with BybitDemoClient(
                api_key=request.api_key.get_secret_value(),
                secret=request.secret.get_secret_value(),
                base_url=DEMO_BASE_URL,
            ) as client:
                account = await client.account_snapshot()
        except BybitDemoError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {
            "connected": True,
            "exchange": "bybit",
            "environment": "demo",
            "account_type": account["account_type"],
            "total_equity": account["total_equity"],
            "available_balance": account["available_balance"],
            "credentials_persisted_by_server": False,
            "private_domain": DEMO_BASE_URL,
        }

    @app.post("/api/demo/activate")
    async def activate_demo(
        request: DemoActivateRequest,
    ) -> dict[str, object]:
        emergency_equity = (
            request.reserve_floor
            + request.initial_sleeve * Decimal("0.2")
        )
        entry_stop_equity = (
            request.reserve_floor
            + request.initial_sleeve * Decimal("0.5")
        )
        if request.target_equity <= entry_stop_equity:
            raise HTTPException(
                status_code=422,
                detail="target equity must exceed the entry-stop equity",
            )
        policy = DemoCapitalPolicy(
            initial_sleeve=request.initial_sleeve,
            reserve_floor=request.reserve_floor,
            entry_stop_equity=entry_stop_equity,
            emergency_equity=emergency_equity,
            target_equity=request.target_equity,
        )
        try:
            async with _demo_client(request) as client:
                service = app.state.demo_service_factory(
                    client=client,
                    trader=None,
                )
                activated = await service.activate(policy)
        except (BybitDemoError, DemoExecutionError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {
            "activated": True,
            "policy": activated.model_dump(mode="json"),
            "credentials_persisted_by_server": False,
        }

    @app.post("/api/demo/cycles/preview")
    async def preview_demo(
        request: DemoPreviewRequest,
    ) -> dict[str, object]:
        try:
            async with BybitPublicClient(
                base_url=resolved_settings.bybit_rest_url
            ) as market:
                server_time_ms = await market.get_server_time_ms()
                trader = runtime.demo_trader(market)
                async with _demo_client(request) as client:
                    service = app.state.demo_service_factory(
                        client=client,
                        trader=trader,
                        clock_ms=lambda: server_time_ms,
                    )
                    await service.monitor()
                    preview = await service.preview(
                        DemoCycleConfig(
                            max_positions=request.max_positions,
                            max_leverage=request.max_leverage,
                            default_stop_distance_pct=(
                                request.default_stop_distance_pct
                            ),
                            reward_to_risk=request.reward_to_risk,
                            slippage_tolerance_pct=(
                                request.slippage_tolerance_pct
                            ),
                        )
                    )
        except (
            BybitApiError,
            BybitDemoError,
            DemoExecutionError,
            LookupError,
        ) as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return preview.model_dump(mode="json")

    @app.post("/api/demo/cycles/execute")
    async def execute_demo(
        request: DemoExecuteRequest,
    ) -> dict[str, object]:
        try:
            async with _demo_client(request) as client:
                service = app.state.demo_service_factory(
                    client=client,
                    trader=None,
                )
                result = await service.execute(
                    request.preview_id,
                    confirmed=request.confirmed,
                )
        except (BybitDemoError, DemoExecutionError, LookupError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return result.model_dump(mode="json")

    @app.post("/api/demo/monitor")
    async def monitor_demo(
        request: DemoCredentialsRequest,
    ) -> dict[str, object]:
        try:
            async with _demo_client(request) as client:
                service = app.state.demo_service_factory(
                    client=client,
                    trader=None,
                )
                result = await service.monitor()
        except (BybitDemoError, DemoExecutionError, LookupError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return result.model_dump(mode="json")

    @app.post("/api/demo/emergency-stop")
    async def emergency_stop_demo(
        request: DemoCredentialsRequest,
    ) -> dict[str, object]:
        try:
            async with _demo_client(request) as client:
                service = app.state.demo_service_factory(
                    client=client,
                    trader=None,
                )
                result = await service.emergency_stop()
        except (BybitDemoError, DemoExecutionError, LookupError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return result.model_dump(mode="json")

    @app.post("/api/demo/autonomy/start")
    async def start_demo_autonomy(
        request: DemoAutonomyStartRequest,
    ) -> dict[str, object]:
        try:
            result = await app.state.demo_automation.start(
                api_key=request.api_key.get_secret_value(),
                secret=request.secret.get_secret_value(),
                config=DemoCycleConfig(
                    max_positions=request.max_positions,
                    max_leverage=request.max_leverage,
                    default_stop_distance_pct=(
                        request.default_stop_distance_pct
                    ),
                    reward_to_risk=request.reward_to_risk,
                    slippage_tolerance_pct=(
                        request.slippage_tolerance_pct
                    ),
                ),
                run_config={
                    "budget_mode": "portfolio",
                    "amount": str(request.amount),
                    "max_leverage": str(request.max_leverage),
                    "daily_loss_pct": str(request.daily_loss_pct),
                    "engine_ids": request.engine_ids,
                    "weighting": request.weighting,
                    "engine_selection": "adaptive",
                    "market_selection": "autonomous",
                    "symbols": [],
                },
                confirmed=request.confirmed,
            )
        except (
            BybitApiError,
            BybitDemoError,
            DemoExecutionError,
            LookupError,
        ) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return result

    @app.post("/api/demo/autonomy/stop")
    def stop_demo_autonomy() -> dict[str, object]:
        return app.state.demo_automation.stop("manual")

    @app.post("/api/demo/autonomy/emergency-stop")
    async def emergency_stop_demo_autonomy() -> dict[str, object]:
        try:
            result = await app.state.demo_automation.emergency_stop()
        except (BybitDemoError, DemoExecutionError, LookupError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return result.model_dump(mode="json")

    @app.get("/api/demo/status")
    def demo_status() -> dict[str, object]:
        with resolved_database.session() as session:
            repository = DemoRepository(session)
            policy = repository.latest_policy()
            managed = repository.managed_orders()
            realized_pnl = repository.realized_pnl()
        return {
            "policy": (
                policy.model_dump(mode="json")
                if policy is not None
                else None
            ),
            "managed_orders": [
                order.model_dump(mode="json") for order in managed
            ],
            "realized_tarsky_pnl": str(realized_pnl),
            "credentials_persisted_by_server": False,
            "automation": app.state.demo_automation.status(),
        }

    @app.post("/api/runs/start", status_code=status.HTTP_201_CREATED)
    def start_run(request: StartRunRequest) -> dict[str, object]:
        config = request.model_dump(mode="json")
        try:
            run = runtime.start(config)
        except ActiveRunExists as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return {
            "id": run.id,
            "status": run.status,
            "execution_mode": "paper",
            "config": run.config,
        }

    @app.post("/api/runs/stop")
    async def stop_run() -> dict[str, object]:
        run = await runtime.stop()
        if run is None:
            raise HTTPException(status_code=404, detail="no active Tarsky run")
        return {"id": run.id, "status": run.status, "reason": run.stop_reason}

    @app.post("/api/runs/emergency-stop")
    async def emergency_stop() -> dict[str, object]:
        run, events = await runtime.emergency_stop()
        if run is None:
            raise HTTPException(status_code=404, detail="no active Tarsky run")
        return {
            "id": run.id,
            "status": run.status,
            "positions_closed": len(events),
        }

    @app.get("/api/runs/active")
    def active_run() -> dict[str, object]:
        run = runtime.active_row()
        if run is None:
            raise HTTPException(status_code=404, detail="no active Tarsky run")
        return runtime._run_payload(run)

    @app.get("/api/dashboard")
    def dashboard() -> dict[str, object]:
        return runtime.dashboard()

    @app.get("/api/engines")
    def engines() -> dict[str, object]:
        try:
            return runtime.engine_status()
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @app.patch("/api/engines/{engine_id}")
    def toggle_engine(
        engine_id: str,
        request: EngineToggleRequest,
    ) -> dict[str, object]:
        try:
            return runtime.set_engine_enabled(engine_id, request.enabled)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except KeyError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.post("/api/cycles/run-once")
    async def run_once(
        max_new_positions: int | None = Query(default=None, ge=1, le=8),
    ) -> dict[str, object]:
        try:
            result = await runtime.run_once(
                max_new_positions=max_new_positions,
            )
        except LookupError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return {
            "run_id": result.run_id,
            "cycle_id": result.cycle_id,
            "universe_count": result.universe_count,
            "candidates": [
                {
                    "symbol": candidate.symbol,
                    "category": candidate.category.value,
                }
                for candidate in result.candidates
            ],
            "signals_evaluated": result.signals_evaluated,
            "risk_approved": result.risk_approved,
            "orders_created": result.orders_created,
            "positions_opened": result.positions_opened,
        }

    return app


def _demo_client(
    request: DemoCredentialsRequest,
) -> BybitDemoClient:
    return BybitDemoClient(
        api_key=request.api_key.get_secret_value(),
        secret=request.secret.get_secret_value(),
        base_url=DEMO_BASE_URL,
    )
