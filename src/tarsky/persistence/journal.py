from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Protocol
from uuid import uuid4

from sqlalchemy.orm import Session

from tarsky.domain.models import (
    AgentSignal,
    PaperFill,
    PaperOrder,
    PaperPosition,
    PortfolioSnapshot,
    RiskDecision,
)
from tarsky.persistence.database import Database
from tarsky.persistence.tables import (
    AgentSignalRow,
    AuditLogRow,
    EnsembleDecisionRow,
    PaperFillRow,
    PaperOrderRow,
    PaperPositionRow,
    PortfolioSnapshotRow,
    RiskDecisionRow,
    ScanCycleRow,
)


class CycleWriter(Protocol):
    def signal(self, signal: AgentSignal) -> None: ...

    def ensemble(self, signal: AgentSignal) -> None: ...

    def risk(
        self,
        symbol: str,
        category: str,
        decision: RiskDecision,
        timestamp_ms: int,
    ) -> None: ...

    def order(self, order: PaperOrder) -> None: ...

    def fill(self, fill: PaperFill) -> None: ...

    def position(self, run_id: str, position: PaperPosition, timestamp_ms: int) -> None: ...

    def snapshot(
        self,
        run_id: str,
        snapshot: PortfolioSnapshot,
        timestamp_ms: int,
    ) -> None: ...

    def audit(self, action: str, payload: dict[str, Any], timestamp_ms: int) -> None: ...


class NullCycleWriter:
    def signal(self, signal: AgentSignal) -> None:
        del signal

    def ensemble(self, signal: AgentSignal) -> None:
        del signal

    def risk(
        self,
        symbol: str,
        category: str,
        decision: RiskDecision,
        timestamp_ms: int,
    ) -> None:
        del symbol, category, decision, timestamp_ms

    def order(self, order: PaperOrder) -> None:
        del order

    def fill(self, fill: PaperFill) -> None:
        del fill

    def position(self, run_id: str, position: PaperPosition, timestamp_ms: int) -> None:
        del run_id, position, timestamp_ms

    def snapshot(
        self,
        run_id: str,
        snapshot: PortfolioSnapshot,
        timestamp_ms: int,
    ) -> None:
        del run_id, snapshot, timestamp_ms

    def audit(self, action: str, payload: dict[str, Any], timestamp_ms: int) -> None:
        del action, payload, timestamp_ms


class TradingJournal(Protocol):
    def cycle(
        self,
        run_id: str,
        cycle_id: str,
        cycle_time_ms: int,
    ) -> Any: ...


class NullTradingJournal:
    @contextmanager
    def cycle(
        self,
        run_id: str,
        cycle_id: str,
        cycle_time_ms: int,
    ) -> Iterator[NullCycleWriter]:
        del run_id, cycle_id, cycle_time_ms
        yield NullCycleWriter()


class SqlAlchemyCycleWriter:
    def __init__(
        self,
        session: Session,
        run_id: str,
        cycle_id: str,
    ) -> None:
        self.session = session
        self.run_id = run_id
        self.cycle_id = cycle_id

    def signal(self, signal: AgentSignal) -> None:
        self.session.add(
            AgentSignalRow(
                id=str(uuid4()),
                run_id=self.run_id,
                cycle_id=self.cycle_id,
                agent_id=signal.agent_id,
                category=signal.category.value,
                symbol=signal.symbol,
                side=signal.side.value,
                generated_at_ms=signal.generated_at_ms,
                payload=signal.model_dump(mode="json"),
            )
        )

    def ensemble(self, signal: AgentSignal) -> None:
        self.session.add(
            EnsembleDecisionRow(
                id=str(uuid4()),
                run_id=self.run_id,
                cycle_id=self.cycle_id,
                category=signal.category.value,
                symbol=signal.symbol,
                decided_at_ms=signal.generated_at_ms,
                payload=signal.model_dump(mode="json"),
            )
        )

    def risk(
        self,
        symbol: str,
        category: str,
        decision: RiskDecision,
        timestamp_ms: int,
    ) -> None:
        self.session.add(
            RiskDecisionRow(
                id=str(uuid4()),
                run_id=self.run_id,
                cycle_id=self.cycle_id,
                category=category,
                symbol=symbol,
                decided_at_ms=timestamp_ms,
                payload=decision.model_dump(mode="json"),
            )
        )

    def order(self, order: PaperOrder) -> None:
        self.session.add(
            PaperOrderRow(
                id=order.id,
                run_id=order.run_id,
                cycle_id=order.cycle_id,
                idempotency_key=order.idempotency_key,
                category=order.category.value,
                symbol=order.symbol,
                created_at_ms=order.created_at_ms,
                payload=order.model_dump(mode="json"),
            )
        )

    def fill(self, fill: PaperFill) -> None:
        self.session.add(
            PaperFillRow(
                id=fill.id,
                order_id=fill.order_id,
                filled_at_ms=fill.filled_at_ms,
                payload=fill.model_dump(mode="json"),
            )
        )

    def position(self, run_id: str, position: PaperPosition, timestamp_ms: int) -> None:
        self.session.add(
            PaperPositionRow(
                id=position.id,
                run_id=run_id,
                category=position.category.value,
                symbol=position.symbol,
                status="open",
                updated_at_ms=timestamp_ms,
                payload=position.model_dump(mode="json"),
            )
        )

    def snapshot(
        self,
        run_id: str,
        snapshot: PortfolioSnapshot,
        timestamp_ms: int,
    ) -> None:
        self.session.add(
            PortfolioSnapshotRow(
                id=str(uuid4()),
                run_id=run_id,
                captured_at_ms=timestamp_ms,
                payload=snapshot.model_dump(mode="json"),
            )
        )

    def audit(self, action: str, payload: dict[str, Any], timestamp_ms: int) -> None:
        self.session.add(
            AuditLogRow(
                id=str(uuid4()),
                run_id=self.run_id,
                action=action,
                created_at_ms=timestamp_ms,
                payload=payload,
            )
        )


class SqlAlchemyTradingJournal:
    def __init__(self, database: Database) -> None:
        self.database = database

    @contextmanager
    def cycle(
        self,
        run_id: str,
        cycle_id: str,
        cycle_time_ms: int,
    ) -> Iterator[SqlAlchemyCycleWriter]:
        with self.database.session() as session:
            cycle = ScanCycleRow(
                id=cycle_id,
                run_id=run_id,
                cycle_time_ms=cycle_time_ms,
                status="running",
                payload={},
            )
            session.add(cycle)
            writer = SqlAlchemyCycleWriter(session, run_id, cycle_id)
            try:
                yield writer
            except Exception:
                session.rollback()
                raise
            else:
                cycle.status = "complete"
                session.commit()
