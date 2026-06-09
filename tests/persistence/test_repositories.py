from decimal import Decimal

import pytest

from tarsky.domain.models import AgentSignal, MarketCategory, Side
from tarsky.persistence.database import Database
from tarsky.persistence.repositories import (
    ActiveRunExists,
    AppendOnlyViolation,
    RunRepository,
    SignalRepository,
)


@pytest.fixture
def database():
    db = Database("sqlite+pysqlite:///:memory:")
    db.create_all()
    return db


def test_only_one_run_can_hold_active_lease(database):
    with database.session() as session:
        repository = RunRepository(session)
        first = repository.start(config={"paper": True})
        session.commit()
    with database.session() as session:
        repository = RunRepository(session)
        with pytest.raises(ActiveRunExists):
            repository.start(config={"paper": True})
    with database.session() as session:
        repository = RunRepository(session)
        repository.stop(first.id, "manual")
        session.commit()
    with database.session() as session:
        repository = RunRepository(session)
        second = repository.start(config={"paper": True})
        assert second.id != first.id


def test_agent_signals_are_append_only(database):
    signal = AgentSignal(
        agent_id="milk",
        symbol="BTCUSDT",
        category=MarketCategory.LINEAR,
        side=Side.LONG,
        confidence=0.7,
        generated_at_ms=1,
    )
    with database.session() as session:
        repository = SignalRepository(session)
        saved = repository.append("run-1", "cycle-1", signal)
        session.commit()
        with pytest.raises(AppendOnlyViolation):
            repository.update(saved.id, {"confidence": Decimal("0")})


def test_active_run_is_visible_after_new_session(database):
    with database.session() as session:
        started = RunRepository(session).start(config={"amount": "1000"})
        session.commit()
    with database.session() as session:
        active = RunRepository(session).active()
        assert active is not None
        assert active.id == started.id
