from __future__ import annotations

from decimal import Decimal

from tarsky.demo.models import (
    DemoCapitalState,
    DemoCapitalStatus,
    DemoRiskAdmission,
)


INITIAL_SLEEVE = Decimal("10000")
RESERVE_FLOOR = Decimal("90000")
ENTRY_STOP_EQUITY = Decimal("95000")
EMERGENCY_EQUITY = Decimal("92000")
TARGET_EQUITY = Decimal("180000")


class DemoCapitalPolicy:
    def __init__(
        self,
        *,
        initial_sleeve: Decimal = INITIAL_SLEEVE,
        reserve_floor: Decimal = RESERVE_FLOOR,
        entry_stop_equity: Decimal = ENTRY_STOP_EQUITY,
        emergency_equity: Decimal = EMERGENCY_EQUITY,
        target_equity: Decimal = TARGET_EQUITY,
    ) -> None:
        if initial_sleeve <= 0:
            raise ValueError("initial sleeve must be positive")
        if reserve_floor < 0:
            raise ValueError("reserve floor cannot be negative")
        if not reserve_floor < emergency_equity < entry_stop_equity:
            raise ValueError(
                "reserve, emergency, and entry-stop thresholds are invalid"
            )
        if target_equity <= entry_stop_equity:
            raise ValueError("target equity must exceed entry-stop equity")
        self.initial_sleeve = initial_sleeve
        self.reserve_floor = reserve_floor
        self.entry_stop_equity = entry_stop_equity
        self.emergency_equity = emergency_equity
        self.target_equity = target_equity

    def evaluate(self, state: DemoCapitalState) -> DemoCapitalStatus:
        realized_profit = max(state.realized_tarsky_pnl, Decimal("0"))
        earned_sleeve = self.initial_sleeve + realized_profit
        reserve_capacity = max(
            state.total_equity - self.reserve_floor,
            Decimal("0"),
        )
        gross_sleeve = min(earned_sleeve, reserve_capacity)
        deployable_capital = max(
            gross_sleeve - state.committed_margin,
            Decimal("0"),
        )
        target_reached = state.total_equity >= self.target_equity
        emergency_close = (
            state.total_equity <= self.emergency_equity
            or target_reached
        )
        entries_enabled = (
            state.total_equity > self.entry_stop_equity
            and not emergency_close
        )
        target_range = self.target_equity - self.reserve_floor
        target_progress = (
            max(state.total_equity - self.reserve_floor, Decimal("0"))
            / target_range
            if target_range > 0
            else Decimal("0")
        )

        return DemoCapitalStatus(
            total_equity=state.total_equity,
            protected_reserve=min(state.total_equity, self.reserve_floor),
            earned_sleeve=earned_sleeve,
            reserve_capacity=reserve_capacity,
            gross_sleeve=gross_sleeve,
            committed_margin=state.committed_margin,
            deployable_capital=deployable_capital,
            distance_to_entry_stop=(
                state.total_equity - self.entry_stop_equity
            ),
            distance_to_emergency=(
                state.total_equity - self.emergency_equity
            ),
            target_progress=min(target_progress, Decimal("1")),
            entries_enabled=entries_enabled,
            emergency_close=emergency_close,
            target_reached=target_reached,
        )

    def admit(
        self,
        state: DemoCapitalState,
        *,
        candidate_risk: Decimal,
        fees: Decimal,
        slippage: Decimal,
    ) -> DemoRiskAdmission:
        for name, value in (
            ("candidate risk", candidate_risk),
            ("fees", fees),
            ("slippage", slippage),
        ):
            if value < 0:
                raise ValueError(f"{name} cannot be negative")

        status = self.evaluate(state)
        modeled_loss = state.open_risk + candidate_risk + fees + slippage
        projected_equity = state.total_equity - modeled_loss
        if not status.entries_enabled:
            return DemoRiskAdmission(
                approved=False,
                projected_equity=projected_equity,
                modeled_loss=modeled_loss,
                reason="entries_disabled",
            )
        if projected_equity <= self.emergency_equity:
            return DemoRiskAdmission(
                approved=False,
                projected_equity=projected_equity,
                modeled_loss=modeled_loss,
                reason="emergency_buffer_exhausted",
            )
        return DemoRiskAdmission(
            approved=True,
            projected_equity=projected_equity,
            modeled_loss=modeled_loss,
        )
