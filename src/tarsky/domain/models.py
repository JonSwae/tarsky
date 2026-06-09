from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator


class MarketCategory(StrEnum):
    SPOT = "spot"
    LINEAR = "linear"


class Side(StrEnum):
    LONG = "long"
    SHORT = "short"
    FLAT = "flat"


class OrderSide(StrEnum):
    BUY = "buy"
    SELL = "sell"


class OrderType(StrEnum):
    MARKET = "market"
    LIMIT = "limit"


class RunStatus(StrEnum):
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    PAUSED = "paused"
    KILLED = "killed"
    ERROR = "error"


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, use_enum_values=False)


class Instrument(FrozenModel):
    symbol: str = Field(min_length=2)
    category: MarketCategory
    base_coin: str = Field(min_length=1)
    quote_coin: str = Field(min_length=1)
    settle_coin: str | None = None
    contract_type: str | None = None
    launch_time_ms: int = Field(ge=0)
    tick_size: Decimal = Field(gt=0)
    qty_step: Decimal = Field(gt=0)
    min_notional: Decimal = Field(gt=0)
    max_order_qty: Decimal | None = Field(default=None, gt=0)
    max_leverage: Decimal = Field(default=Decimal("1"), ge=1)
    status: str = "Trading"
    is_pre_listing: bool = False
    special_treatment: bool = False

    @model_validator(mode="after")
    def normalize_and_validate(self) -> Instrument:
        object.__setattr__(self, "symbol", self.symbol.upper())
        object.__setattr__(self, "base_coin", self.base_coin.upper())
        object.__setattr__(self, "quote_coin", self.quote_coin.upper())
        if self.settle_coin:
            object.__setattr__(self, "settle_coin", self.settle_coin.upper())
        if self.category is MarketCategory.LINEAR and self.settle_coin != "USDT":
            raise ValueError("linear instruments must settle in USDT")
        return self


class Candle(FrozenModel):
    start_ms: int = Field(ge=0)
    interval_minutes: int = Field(gt=0)
    open: Decimal = Field(gt=0)
    high: Decimal = Field(gt=0)
    low: Decimal = Field(gt=0)
    close: Decimal = Field(gt=0)
    volume: Decimal = Field(ge=0)
    turnover: Decimal = Field(ge=0)
    confirmed: bool = True

    @model_validator(mode="after")
    def validate_range(self) -> Candle:
        if self.low > min(self.open, self.close) or self.high < max(self.open, self.close):
            raise ValueError("candle range does not contain open and close")
        if self.high < self.low:
            raise ValueError("candle high is below low")
        return self


class Ticker(FrozenModel):
    symbol: str
    category: MarketCategory
    timestamp_ms: int = Field(ge=0)
    last_price: Decimal = Field(gt=0)
    bid_price: Decimal = Field(gt=0)
    ask_price: Decimal = Field(gt=0)
    turnover_24h: Decimal = Field(ge=0)
    volume_24h: Decimal = Field(ge=0)
    price_change_24h: Decimal = Decimal("0")
    open_interest_value: Decimal = Field(default=Decimal("0"), ge=0)
    funding_rate: Decimal = Decimal("0")

    @model_validator(mode="after")
    def validate_quote(self) -> Ticker:
        object.__setattr__(self, "symbol", self.symbol.upper())
        if self.ask_price < self.bid_price:
            raise ValueError("ask price cannot be below bid price")
        return self

    @computed_field
    @property
    def midpoint(self) -> Decimal:
        return (self.bid_price + self.ask_price) / Decimal("2")

    @computed_field
    @property
    def spread_bps(self) -> Decimal:
        return (self.ask_price - self.bid_price) / self.midpoint * Decimal("10000")


class Candidate(FrozenModel):
    instrument: Instrument
    ticker: Ticker
    turnover_usdt: Decimal = Field(ge=0)
    spread_bps: Decimal = Field(ge=0)
    volatility_score: float = Field(default=0, ge=0, le=1)
    trend_score: float = Field(default=0, ge=0, le=1)
    data_quality_score: float = Field(default=1, ge=0, le=1)
    pre_score: float = 0
    reject_reasons: tuple[str, ...] = ()

    @property
    def symbol(self) -> str:
        return self.instrument.symbol

    @property
    def category(self) -> MarketCategory:
        return self.instrument.category


class AgentRequest(FrozenModel):
    run_id: str
    cycle_id: str
    cycle_time_ms: int = Field(ge=0)
    instrument: Instrument
    ticker: Ticker
    candles_15m: tuple[Candle, ...]
    candles_4h: tuple[Candle, ...]
    portfolio: PortfolioSnapshot | None = None
    deadline_ms: int | None = None


class AgentSignal(FrozenModel):
    agent_id: str = Field(min_length=1)
    symbol: str
    category: MarketCategory
    side: Side
    confidence: float = Field(ge=0, le=1)
    generated_at_ms: int = Field(ge=0)
    expected_return: float | None = None
    stop_distance_pct: float | None = Field(default=None, gt=0)
    target_distance_pct: float | None = Field(default=None, gt=0)
    suggested_holding_bars: int | None = Field(default=None, gt=0)
    abstain_reason: str | None = None
    diagnostics: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def normalize_symbol(self) -> AgentSignal:
        object.__setattr__(self, "symbol", self.symbol.upper())
        if self.abstain_reason and self.side is not Side.FLAT:
            raise ValueError("abstaining signals must be flat")
        return self


class PortfolioSnapshot(FrozenModel):
    equity: Decimal = Field(gt=0)
    cash: Decimal = Field(ge=0)
    peak_equity: Decimal = Field(gt=0)
    daily_realized_pnl: Decimal = Decimal("0")
    gross_exposure: Decimal = Field(default=Decimal("0"), ge=0)
    open_position_count: int = Field(default=0, ge=0)
    symbol_exposure: dict[str, Decimal] = Field(default_factory=dict)
    group_exposure: dict[str, Decimal] = Field(default_factory=dict)

    @computed_field
    @property
    def drawdown_pct(self) -> Decimal:
        return max(
            Decimal("0"),
            (self.peak_equity - self.equity) / self.peak_equity * Decimal("100"),
        )


class RiskDecision(FrozenModel):
    approved: bool
    reasons: tuple[str, ...] = ()
    notional: Decimal = Field(default=Decimal("0"), ge=0)
    quantity: Decimal = Field(default=Decimal("0"), ge=0)
    leverage: Decimal = Field(default=Decimal("1"), ge=1)
    stop_price: Decimal | None = Field(default=None, gt=0)
    target_price: Decimal | None = Field(default=None, gt=0)


class PaperOrder(FrozenModel):
    id: str
    run_id: str
    cycle_id: str
    idempotency_key: str
    symbol: str
    category: MarketCategory
    side: OrderSide
    order_type: OrderType = OrderType.MARKET
    quantity: Decimal = Field(gt=0)
    requested_price: Decimal | None = Field(default=None, gt=0)
    leverage: Decimal = Field(default=Decimal("1"), ge=1)
    reduce_only: bool = False
    created_at_ms: int = Field(ge=0)


class PaperFill(FrozenModel):
    id: str
    order_id: str
    symbol: str
    category: MarketCategory
    side: OrderSide
    quantity: Decimal = Field(gt=0)
    price: Decimal = Field(gt=0)
    fee: Decimal = Field(ge=0)
    slippage_bps: Decimal = Field(ge=0)
    filled_at_ms: int = Field(ge=0)


class PaperPosition(FrozenModel):
    id: str
    symbol: str
    category: MarketCategory
    side: Side
    quantity: Decimal = Field(gt=0)
    entry_price: Decimal = Field(gt=0)
    mark_price: Decimal = Field(gt=0)
    leverage: Decimal = Field(default=Decimal("1"), ge=1)
    stop_price: Decimal | None = Field(default=None, gt=0)
    target_price: Decimal | None = Field(default=None, gt=0)
    trailing_stop_pct: Decimal | None = Field(default=None, gt=0)
    liquidation_price: Decimal | None = Field(default=None, gt=0)
    opened_at_ms: int = Field(ge=0)
    selected_engine_ids: tuple[str, ...] = ()
    accumulated_funding: Decimal = Decimal("0")

    @computed_field
    @property
    def unrealized_pnl(self) -> Decimal:
        direction = Decimal("1") if self.side is Side.LONG else Decimal("-1")
        return (self.mark_price - self.entry_price) * self.quantity * direction
