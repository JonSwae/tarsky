from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from tarsky.domain.models import AgentSignal, Side


class DemoModel(BaseModel):
    model_config = ConfigDict(frozen=True)


class DemoCapitalState(DemoModel):
    total_equity: Decimal = Field(ge=0)
    realized_tarsky_pnl: Decimal = Decimal("0")
    unrealized_tarsky_pnl: Decimal = Decimal("0")
    committed_margin: Decimal = Field(default=Decimal("0"), ge=0)
    open_risk: Decimal = Field(default=Decimal("0"), ge=0)


class DemoCapitalStatus(DemoModel):
    total_equity: Decimal = Field(ge=0)
    protected_reserve: Decimal = Field(ge=0)
    earned_sleeve: Decimal = Field(ge=0)
    reserve_capacity: Decimal = Field(ge=0)
    gross_sleeve: Decimal = Field(ge=0)
    committed_margin: Decimal = Field(ge=0)
    deployable_capital: Decimal = Field(ge=0)
    distance_to_entry_stop: Decimal
    distance_to_emergency: Decimal
    target_progress: Decimal = Field(ge=0)
    entries_enabled: bool
    emergency_close: bool
    target_reached: bool


class DemoRiskAdmission(DemoModel):
    approved: bool
    projected_equity: Decimal
    modeled_loss: Decimal = Field(ge=0)
    reason: str | None = None


class DemoConsensusResult(DemoModel):
    side: Side
    confidence: float = Field(ge=0, le=1)
    engine_ids: tuple[str, ...] = ()
    engine_families: tuple[str, ...] = ()
    family_signals: dict[str, AgentSignal] = Field(default_factory=dict)
    excluded_agents: tuple[str, ...] = ()
    reason: str


class DemoOrderIntent(DemoModel):
    order_link_id: str = Field(min_length=1, max_length=36)
    symbol: str = Field(min_length=2, max_length=50)
    side: Side
    quantity: Decimal = Field(gt=0)
    leverage: Decimal = Field(ge=1)
    margin: Decimal = Field(gt=0)
    notional: Decimal = Field(gt=0)
    stop_price: Decimal = Field(gt=0)
    target_price: Decimal = Field(gt=0)
    selected_engine_ids: tuple[str, ...]
    selected_families: tuple[str, ...]
    candidate_risk: Decimal = Field(ge=0)
    estimated_fees: Decimal = Field(ge=0)
    estimated_slippage: Decimal = Field(ge=0)
    worst_case_equity: Decimal = Field(ge=0)


class DemoBatchPreview(DemoModel):
    id: str = Field(min_length=1, max_length=100)
    created_at_ms: int = Field(ge=0)
    expires_at_ms: int = Field(gt=0)
    capital: DemoCapitalStatus
    orders: tuple[DemoOrderIntent, ...]
    status: str = "pending"
    claimed_at_ms: int | None = Field(default=None, ge=0)


class DemoPolicyRecord(DemoModel):
    id: str
    reference_equity: Decimal = Field(gt=0)
    initial_sleeve: Decimal = Field(gt=0)
    reserve_floor: Decimal = Field(ge=0)
    entry_stop_equity: Decimal = Field(gt=0)
    emergency_equity: Decimal = Field(gt=0)
    target_equity: Decimal = Field(gt=0)
    status: str
    activated_at_ms: int = Field(ge=0)
    halted_at_ms: int | None = Field(default=None, ge=0)
    halted_reason: str | None = None


class DemoManagedOrder(DemoModel):
    order_link_id: str = Field(min_length=1, max_length=36)
    preview_id: str = Field(min_length=1, max_length=100)
    symbol: str = Field(min_length=2, max_length=50)
    side: Side
    state: str
    quantity: Decimal = Field(gt=0)
    leverage: Decimal = Field(ge=1)
    bybit_order_id: str | None = None
    created_at_ms: int = Field(ge=0)
    updated_at_ms: int | None = Field(default=None, ge=0)


class DemoExecutionRecord(DemoModel):
    execution_id: str = Field(min_length=1, max_length=100)
    order_link_id: str = Field(min_length=1, max_length=36)
    symbol: str = Field(min_length=2, max_length=50)
    side: Side
    quantity: Decimal = Field(gt=0)
    price: Decimal = Field(gt=0)
    fee: Decimal = Field(ge=0)
    realized_pnl: Decimal
    executed_at_ms: int = Field(ge=0)
