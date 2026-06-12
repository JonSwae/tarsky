from decimal import Decimal

import pytest

from tarsky.demo.models import (
    DemoBatchPreview,
    DemoCapitalStatus,
    DemoExecutionRecord,
    DemoManagedOrder,
    DemoOrderIntent,
)
from tarsky.domain.models import Side
from tarsky.persistence.database import Database
from tarsky.persistence.demo import DemoPreviewUnavailable, DemoRepository
from tarsky.persistence.tables import (
    DemoExecutionRow,
    DemoManagedOrderRow,
    DemoPolicyRow,
    DemoPreviewRow,
)


@pytest.fixture
def database():
    db = Database("sqlite+pysqlite:///:memory:")
    db.create_all()
    return db


def capital_status() -> DemoCapitalStatus:
    return DemoCapitalStatus(
        total_equity=Decimal("100000"),
        protected_reserve=Decimal("90000"),
        earned_sleeve=Decimal("10000"),
        reserve_capacity=Decimal("10000"),
        gross_sleeve=Decimal("10000"),
        committed_margin=Decimal("0"),
        deployable_capital=Decimal("10000"),
        distance_to_entry_stop=Decimal("5000"),
        distance_to_emergency=Decimal("8000"),
        target_progress=Decimal("0.1111111111"),
        entries_enabled=True,
        emergency_close=False,
        target_reached=False,
    )


def order_intent(order_link_id: str = "tarsky-preview-1-btc") -> DemoOrderIntent:
    return DemoOrderIntent(
        order_link_id=order_link_id,
        symbol="BTCUSDT",
        side=Side.LONG,
        quantity=Decimal("0.1"),
        leverage=Decimal("2"),
        margin=Decimal("5000"),
        notional=Decimal("10000"),
        stop_price=Decimal("95000"),
        target_price=Decimal("110000"),
        selected_engine_ids=("milk", "blitz"),
        selected_families=("milk", "blitz"),
        candidate_risk=Decimal("500"),
        estimated_fees=Decimal("10"),
        estimated_slippage=Decimal("20"),
        worst_case_equity=Decimal("99470"),
    )


def preview() -> DemoBatchPreview:
    return DemoBatchPreview(
        id="preview-1",
        created_at_ms=1000,
        expires_at_ms=61000,
        capital=capital_status(),
        orders=(order_intent(),),
    )


def test_policy_round_trips_without_credentials(database):
    with database.session() as session:
        repository = DemoRepository(session)
        activated = repository.activate_policy(
            reference_equity=Decimal("100000"),
            initial_sleeve=Decimal("10000"),
            reserve_floor=Decimal("90000"),
            entry_stop_equity=Decimal("95000"),
            emergency_equity=Decimal("92000"),
            target_equity=Decimal("180000"),
            activated_at_ms=1000,
        )
        session.commit()

    with database.session() as session:
        active = DemoRepository(session).active_policy()

    assert active is not None
    assert active.id == activated.id
    assert active.reference_equity == Decimal("100000")
    assert active.initial_sleeve == Decimal("10000")
    assert active.reserve_floor == Decimal("90000")
    assert active.status == "active"


def test_preview_is_immutable_and_can_be_claimed_once(database):
    with database.session() as session:
        repository = DemoRepository(session)
        repository.save_preview(preview())
        session.commit()

    with database.session() as session:
        repository = DemoRepository(session)
        saved = repository.preview("preview-1")
        claimed = repository.claim_preview("preview-1", claimed_at_ms=2000)
        session.commit()

    assert saved == preview()
    assert claimed.status == "claimed"
    assert claimed.orders[0].order_link_id == "tarsky-preview-1-btc"

    with database.session() as session:
        with pytest.raises(DemoPreviewUnavailable, match="already claimed"):
            DemoRepository(session).claim_preview(
                "preview-1",
                claimed_at_ms=3000,
            )


def test_expired_preview_cannot_be_claimed(database):
    with database.session() as session:
        repository = DemoRepository(session)
        repository.save_preview(preview())
        session.commit()

    with database.session() as session:
        with pytest.raises(DemoPreviewUnavailable, match="expired"):
            DemoRepository(session).claim_preview(
                "preview-1",
                claimed_at_ms=61001,
            )


def test_realized_pnl_derives_only_from_managed_executions(database):
    managed = DemoManagedOrder(
        order_link_id="tarsky-preview-1-btc",
        preview_id="preview-1",
        symbol="BTCUSDT",
        side=Side.LONG,
        state="filled",
        quantity=Decimal("0.1"),
        leverage=Decimal("2"),
        bybit_order_id="bybit-1",
        created_at_ms=2000,
    )
    execution = DemoExecutionRecord(
        execution_id="execution-1",
        order_link_id=managed.order_link_id,
        symbol="BTCUSDT",
        side=Side.LONG,
        quantity=Decimal("0.1"),
        price=Decimal("101000"),
        fee=Decimal("5"),
        realized_pnl=Decimal("250"),
        executed_at_ms=3000,
    )

    with database.session() as session:
        repository = DemoRepository(session)
        repository.save_preview(preview())
        repository.record_order(managed)
        repository.record_execution(execution)
        session.commit()

    with database.session() as session:
        repository = DemoRepository(session)
        assert repository.realized_pnl() == Decimal("250")
        assert repository.managed_orders()[0] == managed
        with pytest.raises(LookupError, match="not managed"):
            repository.record_execution(
                execution.model_copy(
                    update={
                        "execution_id": "external-execution",
                        "order_link_id": "external-order",
                    }
                )
            )


def test_halt_updates_active_policy(database):
    with database.session() as session:
        repository = DemoRepository(session)
        repository.activate_policy(
            reference_equity=Decimal("100000"),
            initial_sleeve=Decimal("10000"),
            reserve_floor=Decimal("90000"),
            entry_stop_equity=Decimal("95000"),
            emergency_equity=Decimal("92000"),
            target_equity=Decimal("180000"),
            activated_at_ms=1000,
        )
        halted = repository.mark_halted("emergency_equity", halted_at_ms=2000)
        session.commit()

    assert halted.status == "halted"
    assert halted.halted_reason == "emergency_equity"


def test_demo_tables_have_no_secret_bearing_columns():
    forbidden = {
        "key",
        "secret",
        "signature",
        "credential",
        "credentials",
        "raw_request",
        "request_body",
    }
    column_names = {
        column.name
        for table in (
            DemoPolicyRow,
            DemoPreviewRow,
            DemoManagedOrderRow,
            DemoExecutionRow,
        )
        for column in table.__table__.columns
    }

    assert column_names.isdisjoint(forbidden)
