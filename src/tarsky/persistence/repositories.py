from __future__ import annotations

import time
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tarsky.domain.models import AgentSignal, RunStatus
from tarsky.persistence.tables import ActiveRunLeaseRow, AgentSignalRow, RunRow


class ActiveRunExists(RuntimeError):
    pass


class AppendOnlyViolation(RuntimeError):
    pass


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


class RunRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def start(self, config: dict[str, Any]) -> RunRow:
        if self._session.get(ActiveRunLeaseRow, 1) is not None:
            raise ActiveRunExists("another Tarsky run is already active")

        now_ms = _now_ms()
        run = RunRow(
            id=str(uuid4()),
            status=RunStatus.RUNNING.value,
            config=config,
            started_at_ms=now_ms,
        )
        self._session.add(run)
        self._session.add(
            ActiveRunLeaseRow(
                singleton_id=1,
                run_id=run.id,
                acquired_at_ms=now_ms,
            )
        )
        try:
            self._session.flush()
        except IntegrityError as error:
            self._session.rollback()
            raise ActiveRunExists("another Tarsky run is already active") from error
        return run

    def stop(self, run_id: str, reason: str) -> RunRow:
        return self._terminate(run_id, reason, RunStatus.STOPPED)

    def kill(self, run_id: str, reason: str) -> RunRow:
        return self._terminate(run_id, reason, RunStatus.KILLED)

    def _terminate(
        self,
        run_id: str,
        reason: str,
        status: RunStatus,
    ) -> RunRow:
        run = self._session.get(RunRow, run_id)
        if run is None:
            raise LookupError(f"run {run_id} does not exist")

        run.status = status.value
        run.stopped_at_ms = _now_ms()
        run.stop_reason = reason
        lease = self._session.get(ActiveRunLeaseRow, 1)
        if lease is not None and lease.run_id == run_id:
            self._session.delete(lease)
        self._session.flush()
        return run

    def active(self) -> RunRow | None:
        statement = (
            select(RunRow)
            .join(ActiveRunLeaseRow, ActiveRunLeaseRow.run_id == RunRow.id)
            .where(ActiveRunLeaseRow.singleton_id == 1)
        )
        return self._session.scalar(statement)

    def update_config(self, run_id: str, config: dict[str, Any]) -> RunRow:
        run = self._session.get(RunRow, run_id)
        if run is None:
            raise LookupError(f"run {run_id} does not exist")
        run.config = dict(config)
        self._session.flush()
        return run


class SignalRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def append(
        self,
        run_id: str,
        cycle_id: str,
        signal: AgentSignal,
    ) -> AgentSignalRow:
        row = AgentSignalRow(
            id=str(uuid4()),
            run_id=run_id,
            cycle_id=cycle_id,
            agent_id=signal.agent_id,
            category=signal.category.value,
            symbol=signal.symbol,
            side=signal.side.value,
            generated_at_ms=signal.generated_at_ms,
            payload=signal.model_dump(mode="json"),
        )
        self._session.add(row)
        self._session.flush()
        return row

    def update(self, signal_id: str, values: dict[str, Any]) -> None:
        del signal_id, values
        raise AppendOnlyViolation("agent signals are immutable")
