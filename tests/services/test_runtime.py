from decimal import Decimal

from tarsky.services.runtime import TarskyRuntime


def test_requested_position_count_divides_portfolio_budget():
    engine = TarskyRuntime._risk_engine(
        {
            "amount": "10000",
            "budget_mode": "portfolio",
            "max_leverage": "5",
            "daily_loss_pct": "3",
        },
        max_new_positions=5,
    )

    assert engine.limits.max_position_notional == Decimal("2000")
