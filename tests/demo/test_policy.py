from decimal import Decimal

import pytest

from tarsky.demo.models import DemoCapitalState
from tarsky.demo.policy import DemoCapitalPolicy


def state(**overrides: Decimal) -> DemoCapitalState:
    values = {
        "total_equity": Decimal("100000"),
        "realized_tarsky_pnl": Decimal("0"),
        "unrealized_tarsky_pnl": Decimal("0"),
        "committed_margin": Decimal("0"),
        "open_risk": Decimal("0"),
    }
    values.update(overrides)
    return DemoCapitalState(**values)


def test_initial_sleeve_is_limited_to_ten_thousand():
    status = DemoCapitalPolicy().evaluate(state())

    assert status.gross_sleeve == Decimal("10000")
    assert status.deployable_capital == Decimal("10000")
    assert status.protected_reserve == Decimal("90000")


def test_realized_profit_can_be_reinvested_but_unrealized_profit_cannot():
    status = DemoCapitalPolicy().evaluate(
        state(
            total_equity=Decimal("103000"),
            realized_tarsky_pnl=Decimal("2000"),
            unrealized_tarsky_pnl=Decimal("1000"),
        )
    )

    assert status.earned_sleeve == Decimal("12000")
    assert status.deployable_capital == Decimal("12000")


def test_losses_and_committed_margin_reduce_deployable_capital():
    status = DemoCapitalPolicy().evaluate(
        state(
            total_equity=Decimal("97000"),
            realized_tarsky_pnl=Decimal("-2000"),
            committed_margin=Decimal("3000"),
        )
    )

    assert status.earned_sleeve == Decimal("10000")
    assert status.reserve_capacity == Decimal("7000")
    assert status.gross_sleeve == Decimal("7000")
    assert status.deployable_capital == Decimal("4000")


@pytest.mark.parametrize(
    ("equity", "entries_enabled", "emergency_close", "target_reached"),
    [
        ("95000.01", True, False, False),
        ("95000", False, False, False),
        ("92000.01", False, False, False),
        ("92000", False, True, False),
        ("180000", False, True, True),
    ],
)
def test_equity_thresholds(
    equity: str,
    entries_enabled: bool,
    emergency_close: bool,
    target_reached: bool,
):
    status = DemoCapitalPolicy().evaluate(
        state(total_equity=Decimal(equity))
    )

    assert status.entries_enabled is entries_enabled
    assert status.emergency_close is emergency_close
    assert status.target_reached is target_reached


def test_candidate_risk_must_leave_equity_above_emergency_trigger():
    policy = DemoCapitalPolicy()
    capital = state(
        total_equity=Decimal("100000"),
        open_risk=Decimal("3000"),
    )

    approved = policy.admit(
        capital,
        candidate_risk=Decimal("4000"),
        fees=Decimal("200"),
        slippage=Decimal("200"),
    )
    rejected = policy.admit(
        capital,
        candidate_risk=Decimal("4600"),
        fees=Decimal("200"),
        slippage=Decimal("200"),
    )

    assert approved.approved is True
    assert approved.projected_equity == Decimal("92600")
    assert rejected.approved is False
    assert rejected.projected_equity == Decimal("92000")
    assert rejected.reason == "emergency_buffer_exhausted"


def test_entries_disabled_status_rejects_new_risk_even_with_zero_candidate_loss():
    decision = DemoCapitalPolicy().admit(
        state(total_equity=Decimal("95000")),
        candidate_risk=Decimal("0"),
        fees=Decimal("0"),
        slippage=Decimal("0"),
    )

    assert decision.approved is False
    assert decision.reason == "entries_disabled"
