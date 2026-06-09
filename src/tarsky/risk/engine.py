from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from tarsky.domain.models import (
    MarketCategory,
    PortfolioSnapshot,
    RiskDecision,
    Side,
)


@dataclass(frozen=True)
class RiskLimits:
    portfolio_budget: Decimal = Decimal("10000")
    fixed_trade_amount: Decimal | None = None
    max_position_notional: Decimal | None = None
    per_trade_risk_pct: Decimal = Decimal("1")
    max_daily_loss_pct: Decimal = Decimal("3")
    max_drawdown_pct: Decimal = Decimal("12")
    max_leverage: Decimal = Decimal("10")
    max_open_positions: int = 8
    max_spread_bps: Decimal = Decimal("40")
    max_depth_participation_pct: Decimal = Decimal("8")
    min_liquidation_buffer_pct: Decimal = Decimal("12")
    stale_after_seconds: int = 30
    kill_switch: bool = False
    entries_enabled: bool = True


@dataclass(frozen=True)
class RiskRequest:
    symbol: str
    category: MarketCategory
    side: Side
    price: Decimal
    stop_distance_pct: Decimal
    confidence: float
    volatility_pct: Decimal
    spread_bps: Decimal
    available_depth_usdt: Decimal
    instrument_max_leverage: Decimal
    portfolio: PortfolioSnapshot
    data_age_seconds: int
    reduce_only: bool = False
    correlated_exposure: Decimal = Decimal("0")


class RiskEngine:
    def __init__(self, limits: RiskLimits) -> None:
        self.limits = limits

    def evaluate(self, request: RiskRequest) -> RiskDecision:
        if request.reduce_only:
            return RiskDecision(approved=True, reasons=())

        reasons: list[str] = []
        if self.limits.kill_switch:
            reasons.append("kill_switch")
        if not self.limits.entries_enabled:
            reasons.append("entries_disabled")
        if request.data_age_seconds > self.limits.stale_after_seconds:
            reasons.append("stale_market_data")
        if request.spread_bps > self.limits.max_spread_bps:
            reasons.append("spread_limit")
        if request.category is MarketCategory.SPOT and request.side is Side.SHORT:
            reasons.append("spot_short_not_supported")
        if request.side is Side.FLAT:
            reasons.append("flat_signal")
        if request.stop_distance_pct <= 0:
            reasons.append("invalid_stop")
        if request.portfolio.open_position_count >= self.limits.max_open_positions:
            reasons.append("max_positions")

        equity = request.portfolio.equity
        daily_loss_pct = (
            abs(min(request.portfolio.daily_realized_pnl, Decimal("0")))
            / max(equity, Decimal("1"))
            * Decimal("100")
        )
        if daily_loss_pct >= self.limits.max_daily_loss_pct:
            reasons.append("daily_loss_limit")
        if request.portfolio.drawdown_pct >= self.limits.max_drawdown_pct:
            reasons.append("drawdown_limit")

        if reasons:
            return RiskDecision(approved=False, reasons=tuple(reasons))

        leverage = self._adaptive_leverage(request)
        if request.category is MarketCategory.LINEAR:
            liquidation_buffer = Decimal("100") / leverage
            if liquidation_buffer < self.limits.min_liquidation_buffer_pct:
                return RiskDecision(
                    approved=False,
                    reasons=("liquidation_buffer",),
                )

        stop_per_unit = request.price * request.stop_distance_pct / Decimal("100")
        risk_budget = equity * self.limits.per_trade_risk_pct / Decimal("100")
        risk_quantity = risk_budget / stop_per_unit
        risk_notional = risk_quantity * request.price

        remaining_budget = max(
            Decimal("0"),
            min(self.limits.portfolio_budget, request.portfolio.cash)
            - request.portfolio.gross_exposure,
        )
        amount_cap = self.limits.fixed_trade_amount or remaining_budget
        depth_cap = (
            request.available_depth_usdt
            * self.limits.max_depth_participation_pct
            / Decimal("100")
        )
        caps = [risk_notional, remaining_budget, amount_cap, depth_cap]
        if self.limits.max_position_notional is not None:
            caps.append(self.limits.max_position_notional)
        notional = max(Decimal("0"), min(caps))
        if notional <= 0:
            return RiskDecision(approved=False, reasons=("no_available_budget",))

        quantity = notional / request.price
        direction = Decimal("1") if request.side is Side.LONG else Decimal("-1")
        stop_price = request.price * (
            Decimal("1") - direction * request.stop_distance_pct / Decimal("100")
        )
        target_price = request.price * (
            Decimal("1")
            + direction * request.stop_distance_pct * Decimal("2") / Decimal("100")
        )
        return RiskDecision(
            approved=True,
            reasons=(),
            notional=notional,
            quantity=quantity,
            leverage=leverage,
            stop_price=stop_price,
            target_price=target_price,
        )

    def _adaptive_leverage(self, request: RiskRequest) -> Decimal:
        raw = Decimal("1") + Decimal(str(request.confidence)) * Decimal("4")
        volatility_penalty = max(
            Decimal("0.25"),
            Decimal("1") - request.volatility_pct / Decimal("100") * Decimal("4"),
        )
        adaptive = raw * volatility_penalty
        return max(
            Decimal("1"),
            min(
                adaptive,
                self.limits.max_leverage,
                request.instrument_max_leverage,
            ),
        )
