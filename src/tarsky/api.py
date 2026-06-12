from __future__ import annotations

from decimal import Decimal
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from tarsky.config import Settings
from tarsky.market.bybit import BybitApiError
from tarsky.market.bybit_private import BybitPrivateClient
from tarsky.persistence.database import Database
from tarsky.persistence.repositories import ActiveRunExists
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
