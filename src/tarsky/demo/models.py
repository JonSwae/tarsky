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
