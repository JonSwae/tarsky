from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tarsky.demo.models import (
    DemoBatchPreview,
    DemoExecutionRecord,
    DemoManagedOrder,
    DemoPolicyRecord,
)
from tarsky.persistence.tables import (
    DemoExecutionRow,
    DemoManagedOrderRow,
    DemoPolicyRow,
    DemoPreviewRow,
)


class DemoPreviewUnavailable(RuntimeError):
    pass


class DemoRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def activate_policy(
        self,
        *,
        reference_equity: Decimal,
        initial_sleeve: Decimal,
        reserve_floor: Decimal,
        entry_stop_equity: Decimal,
        emergency_equity: Decimal,
        target_equity: Decimal,
        activated_at_ms: int,
    ) -> DemoPolicyRecord:
        active = self._session.scalars(
            select(DemoPolicyRow).where(DemoPolicyRow.status == "active")
        )
        for existing in active:
            existing.status = "superseded"
            existing.halted_at_ms = activated_at_ms
            existing.halted_reason = "replaced"
        row = DemoPolicyRow(
            id=str(uuid4()),
            reference_equity=str(reference_equity),
            initial_sleeve=str(initial_sleeve),
            reserve_floor=str(reserve_floor),
            entry_stop_equity=str(entry_stop_equity),
            emergency_equity=str(emergency_equity),
            target_equity=str(target_equity),
            status="active",
            activated_at_ms=activated_at_ms,
        )
        self._session.add(row)
        self._session.flush()
        return self._policy_model(row)

    def active_policy(self) -> DemoPolicyRecord | None:
        row = self._session.scalar(
            select(DemoPolicyRow)
            .where(DemoPolicyRow.status == "active")
            .order_by(DemoPolicyRow.activated_at_ms.desc())
        )
        return self._policy_model(row) if row is not None else None

    def latest_policy(self) -> DemoPolicyRecord | None:
        row = self._session.scalar(
            select(DemoPolicyRow).order_by(
                DemoPolicyRow.activated_at_ms.desc()
            )
        )
        return self._policy_model(row) if row is not None else None

    def mark_halted(
        self,
        reason: str,
        *,
        halted_at_ms: int,
    ) -> DemoPolicyRecord:
        row = self._session.scalar(
            select(DemoPolicyRow)
            .where(DemoPolicyRow.status == "active")
            .order_by(DemoPolicyRow.activated_at_ms.desc())
        )
        if row is None:
            raise LookupError("no active demo policy")
        row.status = "halted"
        row.halted_reason = reason
        row.halted_at_ms = halted_at_ms
        self._session.flush()
        return self._policy_model(row)

    def save_preview(self, preview: DemoBatchPreview) -> DemoBatchPreview:
        if self._session.get(DemoPreviewRow, preview.id) is not None:
            raise DemoPreviewUnavailable(
                f"preview {preview.id} already exists"
            )
        row = DemoPreviewRow(
            id=preview.id,
            status=preview.status,
            created_at_ms=preview.created_at_ms,
            expires_at_ms=preview.expires_at_ms,
            claimed_at_ms=preview.claimed_at_ms,
            payload=preview.model_dump(mode="json"),
        )
        self._session.add(row)
        self._session.flush()
        return self._preview_model(row)

    def preview(self, preview_id: str) -> DemoBatchPreview:
        row = self._session.get(DemoPreviewRow, preview_id)
        if row is None:
            raise LookupError(f"preview {preview_id} does not exist")
        return self._preview_model(row)

    def claim_preview(
        self,
        preview_id: str,
        *,
        claimed_at_ms: int,
    ) -> DemoBatchPreview:
        row = self._session.get(DemoPreviewRow, preview_id)
        if row is None:
            raise DemoPreviewUnavailable(
                f"preview {preview_id} does not exist"
            )
        if claimed_at_ms > row.expires_at_ms:
            row.status = "expired"
            self._session.flush()
            raise DemoPreviewUnavailable(f"preview {preview_id} expired")
        if row.status != "pending":
            raise DemoPreviewUnavailable(
                f"preview {preview_id} already claimed"
            )
        result = self._session.execute(
            update(DemoPreviewRow)
            .where(
                DemoPreviewRow.id == preview_id,
                DemoPreviewRow.status == "pending",
            )
            .values(status="claimed", claimed_at_ms=claimed_at_ms)
        )
        if result.rowcount != 1:
            raise DemoPreviewUnavailable(
                f"preview {preview_id} already claimed"
            )
        self._session.flush()
        self._session.refresh(row)
        return self._preview_model(row)

    def record_order(self, order: DemoManagedOrder) -> DemoManagedOrder:
        existing = self._session.get(
            DemoManagedOrderRow,
            order.order_link_id,
        )
        if existing is not None:
            return self._managed_order_model(existing)
        if self._session.get(DemoPreviewRow, order.preview_id) is None:
            raise LookupError(f"preview {order.preview_id} does not exist")
        row = DemoManagedOrderRow(
            order_link_id=order.order_link_id,
            preview_id=order.preview_id,
            symbol=order.symbol,
            side=order.side.value,
            state=order.state,
            bybit_order_id=order.bybit_order_id,
            created_at_ms=order.created_at_ms,
            updated_at_ms=order.updated_at_ms,
            payload=order.model_dump(mode="json"),
        )
        self._session.add(row)
        self._session.flush()
        return self._managed_order_model(row)

    def managed_orders(
        self,
        *,
        states: tuple[str, ...] | None = None,
    ) -> list[DemoManagedOrder]:
        statement = select(DemoManagedOrderRow).order_by(
            DemoManagedOrderRow.created_at_ms
        )
        if states:
            statement = statement.where(
                DemoManagedOrderRow.state.in_(states)
            )
        return [
            self._managed_order_model(row)
            for row in self._session.scalars(statement)
        ]

    def update_order(
        self,
        order_link_id: str,
        *,
        state: str,
        updated_at_ms: int,
        bybit_order_id: str | None = None,
    ) -> DemoManagedOrder:
        row = self._session.get(DemoManagedOrderRow, order_link_id)
        if row is None:
            raise LookupError(f"order {order_link_id} is not managed")
        row.state = state
        row.updated_at_ms = updated_at_ms
        if bybit_order_id is not None:
            row.bybit_order_id = bybit_order_id
        values = dict(row.payload)
        values.update(
            state=state,
            updated_at_ms=updated_at_ms,
            bybit_order_id=row.bybit_order_id,
        )
        row.payload = values
        self._session.flush()
        return self._managed_order_model(row)

    def record_execution(
        self,
        execution: DemoExecutionRecord,
    ) -> DemoExecutionRecord:
        existing = self._session.get(
            DemoExecutionRow,
            execution.execution_id,
        )
        if existing is not None:
            return self._execution_model(existing)
        if (
            self._session.get(
                DemoManagedOrderRow,
                execution.order_link_id,
            )
            is None
        ):
            raise LookupError(
                f"order {execution.order_link_id} is not managed"
            )
        row = DemoExecutionRow(
            execution_id=execution.execution_id,
            order_link_id=execution.order_link_id,
            symbol=execution.symbol,
            executed_at_ms=execution.executed_at_ms,
            realized_pnl=str(execution.realized_pnl),
            payload=execution.model_dump(mode="json"),
        )
        self._session.add(row)
        self._session.flush()
        return self._execution_model(row)

    def realized_pnl(self) -> Decimal:
        rows = self._session.scalars(select(DemoExecutionRow))
        return sum(
            (Decimal(row.realized_pnl) for row in rows),
            start=Decimal("0"),
        )

    @staticmethod
    def _policy_model(row: DemoPolicyRow) -> DemoPolicyRecord:
        return DemoPolicyRecord(
            id=row.id,
            reference_equity=Decimal(row.reference_equity),
            initial_sleeve=Decimal(row.initial_sleeve),
            reserve_floor=Decimal(row.reserve_floor),
            entry_stop_equity=Decimal(row.entry_stop_equity),
            emergency_equity=Decimal(row.emergency_equity),
            target_equity=Decimal(row.target_equity),
            status=row.status,
            activated_at_ms=row.activated_at_ms,
            halted_at_ms=row.halted_at_ms,
            halted_reason=row.halted_reason,
        )

    @staticmethod
    def _preview_model(row: DemoPreviewRow) -> DemoBatchPreview:
        values = dict(row.payload)
        values.update(
            status=row.status,
            claimed_at_ms=row.claimed_at_ms,
        )
        return DemoBatchPreview.model_validate(values)

    @staticmethod
    def _managed_order_model(
        row: DemoManagedOrderRow,
    ) -> DemoManagedOrder:
        values = dict(row.payload)
        values.update(
            state=row.state,
            bybit_order_id=row.bybit_order_id,
            updated_at_ms=row.updated_at_ms,
        )
        return DemoManagedOrder.model_validate(values)

    @staticmethod
    def _execution_model(row: DemoExecutionRow) -> DemoExecutionRecord:
        return DemoExecutionRecord.model_validate(row.payload)
