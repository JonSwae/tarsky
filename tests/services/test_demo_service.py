from decimal import Decimal

import pytest

from tarsky.demo.models import DemoCycleConfig
from tarsky.domain.models import (
    AgentSignal,
    Candidate,
    Instrument,
    MarketCategory,
    Side,
    Ticker,
)
from tarsky.market.bybit_demo import BybitDemoError
from tarsky.persistence.database import Database
from tarsky.persistence.demo import DemoRepository
from tarsky.services.demo import DemoExecutionError, DemoTradingService
from tarsky.services.trader import CandidateEvaluation


def signal(agent_id: str, side: Side, confidence: float) -> AgentSignal:
    return AgentSignal(
        agent_id=agent_id,
        symbol="BTCUSDT",
        category=MarketCategory.LINEAR,
        side=side,
        confidence=confidence,
        generated_at_ms=1_000,
        stop_distance_pct=2,
        target_distance_pct=4,
    )


def candidate(symbol: str, price: str = "100") -> Candidate:
    base = symbol.removesuffix("USDT")
    instrument = Instrument(
        symbol=symbol,
        category=MarketCategory.LINEAR,
        base_coin=base,
        quote_coin="USDT",
        settle_coin="USDT",
        contract_type="LinearPerpetual",
        launch_time_ms=1,
        tick_size=Decimal("0.1"),
        qty_step=Decimal("0.001"),
        min_notional=Decimal("5"),
        max_leverage=Decimal("20"),
    )
    ticker = Ticker(
        symbol=symbol,
        category=MarketCategory.LINEAR,
        timestamp_ms=1_000,
        last_price=Decimal(price),
        bid_price=Decimal(price) - Decimal("0.1"),
        ask_price=Decimal(price) + Decimal("0.1"),
        turnover_24h=Decimal("100000000"),
        volume_24h=Decimal("100000"),
    )
    return Candidate(
        instrument=instrument,
        ticker=ticker,
        turnover_usdt=ticker.turnover_24h,
        spread_bps=ticker.spread_bps,
    )


def evaluation(
    symbol: str,
    signals: list[AgentSignal],
    *,
    price: str = "100",
) -> CandidateEvaluation:
    adjusted = tuple(
        item.model_copy(update={"symbol": symbol}) for item in signals
    )
    return CandidateEvaluation(
        cycle_id="run-1:1000",
        candidate=candidate(symbol, price),
        signals=adjusted,
        weights={item.agent_id: 1 / len(adjusted) for item in adjusted},
        sample_counts=None,
        engine_health={item.agent_id: "ready" for item in adjusted},
        volatility_pct=Decimal("2"),
    )


class FakeTrader:
    def __init__(self, evaluations: list[CandidateEvaluation]) -> None:
        self.evaluations = tuple(evaluations)

    async def evaluate_candidates(self, cycle_time_ms: int):
        assert cycle_time_ms == 1_000
        return self.evaluations


class FakeDemoClient:
    def __init__(self) -> None:
        self.events: list[tuple[str, str]] = []
        self.account = {
            "account_type": "UNIFIED",
            "total_equity": Decimal("100000"),
            "available_balance": Decimal("100000"),
            "initial_margin": Decimal("0"),
            "unrealized_pnl": Decimal("0"),
        }
        self.positions: list[dict[str, object]] = []
        self.open_orders: list[dict[str, object]] = []
        self.execution_rows: list[dict[str, object]] = []
        self.created: dict[str, dict[str, object]] = {}
        self.fail_stop = False
        self.fail_create_symbol: str | None = None
        self.reconcile_after_create = True

    async def account_snapshot(self):
        return dict(self.account)

    async def list_positions(self):
        return list(self.positions)

    async def list_open_orders(self):
        return list(self.open_orders)

    async def order_history(self, *, order_link_id: str):
        created = self.created.get(order_link_id)
        if created is None or not self.reconcile_after_create:
            return []
        self.events.append(("history", str(created["symbol"])))
        return [
            {
                "order_id": f"bybit-{order_link_id}",
                "order_link_id": order_link_id,
                "symbol": created["symbol"],
                "side": created["side"],
                "status": "Filled",
                "quantity": Decimal(str(created["qty"])),
                "filled_quantity": Decimal(str(created["qty"])),
                "average_price": Decimal("100"),
                "reduce_only": False,
                "created_at_ms": 1_000,
            }
        ]

    async def executions(self, *, order_link_id: str | None = None):
        if order_link_id is None:
            return list(self.execution_rows)
        return [
            row
            for row in self.execution_rows
            if row["order_link_id"] == order_link_id
        ]

    async def set_leverage(self, *, symbol: str, leverage: Decimal):
        self.events.append(("leverage", symbol))

    async def create_market_order(self, order: dict[str, object]):
        symbol = str(order["symbol"])
        self.events.append(("create", symbol))
        if symbol == self.fail_create_symbol:
            raise BybitDemoError("entry failed")
        link_id = str(order["orderLinkId"])
        self.created[link_id] = order
        return {
            "order_id": f"bybit-{link_id}",
            "order_link_id": link_id,
        }

    async def set_trading_stop(self, protection: dict[str, object]):
        symbol = str(protection["symbol"])
        self.events.append(("stop", symbol))
        if self.fail_stop:
            raise BybitDemoError("stop failed")

    async def cancel_order(self, *, symbol: str, order_link_id: str):
        self.events.append(("cancel", f"{symbol}:{order_link_id}"))

    async def close_position(
        self,
        position: dict[str, object],
        *,
        order_link_id: str,
    ):
        symbol = str(position["symbol"])
        self.events.append(("close", symbol))
        return {
            "order_id": f"close-{symbol}",
            "order_link_id": order_link_id,
        }


def database() -> Database:
    value = Database("sqlite+pysqlite:///:memory:")
    value.create_all()
    return value


def service(
    evaluations: list[CandidateEvaluation],
    *,
    client: FakeDemoClient | None = None,
    db: Database | None = None,
) -> tuple[DemoTradingService, FakeDemoClient, Database]:
    resolved_client = client or FakeDemoClient()
    resolved_db = db or database()
    return (
        DemoTradingService(
            database=resolved_db,
            trader=FakeTrader(evaluations),
            client=resolved_client,
            clock_ms=lambda: 1_000,
        ),
        resolved_client,
        resolved_db,
    )


async def activate(trading: DemoTradingService):
    return await trading.activate()


async def test_preview_supports_both_directions_and_caps_total_margin():
    trading, _, _ = service(
        [
            evaluation(
                "BTCUSDT",
                [
                    signal("milk", Side.SHORT, 0.8),
                    signal("blitz", Side.SHORT, 0.7),
                ],
            ),
            evaluation(
                "ETHUSDT",
                [
                    signal("krieg", Side.LONG, 0.75),
                    signal("learning_tars", Side.LONG, 0.7),
                ],
            ),
            evaluation(
                "SOLUSDT",
                [signal("milk", Side.LONG, 0.9)],
            ),
        ]
    )
    await activate(trading)

    result = await trading.preview(DemoCycleConfig(max_positions=5))

    assert {order.side for order in result.orders} == {
        Side.LONG,
        Side.SHORT,
    }
    assert sum(
        (order.margin for order in result.orders),
        start=Decimal("0"),
    ) <= Decimal("10000")
    assert all(
        len(order.selected_families) >= 2 for order in result.orders
    )
    assert all(
        order.worst_case_equity > Decimal("92000")
        for order in result.orders
    )
    assert all(
        order.symbol != "SOLUSDT" for order in result.orders
    )


async def test_preview_ids_are_deterministic_and_contain_no_credentials():
    evaluations = [
        evaluation(
            "BTCUSDT",
            [
                signal("milk", Side.SHORT, 0.8),
                signal("blitz", Side.SHORT, 0.7),
            ],
        )
    ]
    first, _, _ = service(evaluations)
    second, _, _ = service(evaluations)
    await activate(first)
    await activate(second)

    first_preview = await first.preview(DemoCycleConfig())
    second_preview = await second.preview(DemoCycleConfig())
    serialized = str(first_preview.model_dump(mode="json")).lower()

    assert first_preview.id == second_preview.id
    assert (
        first_preview.orders[0].order_link_id
        == second_preview.orders[0].order_link_id
    )
    assert "api_key" not in serialized
    assert "secret" not in serialized


async def test_execute_is_idempotent_and_sets_protection_after_entry():
    trading, client, _ = service(
        [
            evaluation(
                "BTCUSDT",
                [
                    signal("milk", Side.LONG, 0.8),
                    signal("blitz", Side.LONG, 0.7),
                ],
            )
        ]
    )
    await activate(trading)
    batch = await trading.preview(DemoCycleConfig())

    first = await trading.execute(batch.id, confirmed=True)
    second = await trading.execute(batch.id, confirmed=True)

    assert first.status == "executed"
    assert second.status == "already_executed"
    assert [event[0] for event in client.events] == [
        "leverage",
        "create",
        "history",
        "stop",
    ]


async def test_execution_uses_previewed_slippage_tolerance():
    trading, client, _ = service(
        [
            evaluation(
                "BTCUSDT",
                [
                    signal("milk", Side.LONG, 0.8),
                    signal("blitz", Side.LONG, 0.7),
                ],
            )
        ]
    )
    await activate(trading)
    batch = await trading.preview(
        DemoCycleConfig(slippage_tolerance_pct=Decimal("0.5"))
    )

    await trading.execute(batch.id, confirmed=True)

    intent = batch.orders[0]
    assert intent.slippage_tolerance_pct == Decimal("0.5")
    assert (
        client.created[intent.order_link_id]["slippageTolerance"]
        == "0.5"
    )


async def test_execute_rechecks_available_capital_before_submission():
    trading, client, _ = service(
        [
            evaluation(
                "BTCUSDT",
                [
                    signal("milk", Side.LONG, 0.8),
                    signal("blitz", Side.LONG, 0.7),
                ],
            )
        ]
    )
    await activate(trading)
    batch = await trading.preview(DemoCycleConfig())
    client.account["total_equity"] = Decimal("95000")

    with pytest.raises(DemoExecutionError, match="entries are disabled"):
        await trading.execute(batch.id, confirmed=True)

    assert client.events == []


async def test_protective_stop_failure_closes_position_and_halts():
    client = FakeDemoClient()
    client.fail_stop = True
    trading, _, db = service(
        [
            evaluation(
                "BTCUSDT",
                [
                    signal("milk", Side.LONG, 0.8),
                    signal("blitz", Side.LONG, 0.7),
                ],
            )
        ],
        client=client,
    )
    await activate(trading)
    batch = await trading.preview(DemoCycleConfig())

    result = await trading.execute(batch.id, confirmed=True)

    assert result.status == "halted"
    assert [event[0] for event in client.events] == [
        "leverage",
        "create",
        "history",
        "stop",
        "close",
    ]
    with db.session() as session:
        policies = DemoRepository(session)
        assert policies.active_policy() is None


async def test_partial_batch_failure_stops_later_entries():
    client = FakeDemoClient()
    client.fail_create_symbol = "ETHUSDT"
    trading, _, _ = service(
        [
            evaluation(
                "BTCUSDT",
                [
                    signal("milk", Side.LONG, 0.8),
                    signal("blitz", Side.LONG, 0.7),
                ],
            ),
            evaluation(
                "ETHUSDT",
                [
                    signal("krieg", Side.SHORT, 0.8),
                    signal("learning_tars", Side.SHORT, 0.7),
                ],
            ),
            evaluation(
                "SOLUSDT",
                [
                    signal("milk", Side.LONG, 0.8),
                    signal("krieg", Side.LONG, 0.7),
                ],
            ),
        ],
        client=client,
    )
    await activate(trading)
    batch = await trading.preview(DemoCycleConfig(max_positions=3))

    result = await trading.execute(batch.id, confirmed=True)

    assert result.status == "halted"
    assert ("create", "SOLUSDT") not in client.events


async def test_unreconciled_entry_is_closed_and_halts():
    client = FakeDemoClient()
    client.reconcile_after_create = False
    trading, _, _ = service(
        [
            evaluation(
                "BTCUSDT",
                [
                    signal("milk", Side.LONG, 0.8),
                    signal("blitz", Side.LONG, 0.7),
                ],
            )
        ],
        client=client,
    )
    await activate(trading)
    batch = await trading.preview(DemoCycleConfig())

    result = await trading.execute(batch.id, confirmed=True)

    assert result.status == "halted"
    assert ("create", "BTCUSDT") in client.events
    assert ("stop", "BTCUSDT") not in client.events
    assert ("close", "BTCUSDT") in client.events


async def test_emergency_monitor_closes_only_managed_lineage():
    client = FakeDemoClient()
    trading, _, _ = service(
        [
            evaluation(
                "BTCUSDT",
                [
                    signal("milk", Side.LONG, 0.8),
                    signal("blitz", Side.LONG, 0.7),
                ],
            )
        ],
        client=client,
    )
    await activate(trading)
    batch = await trading.preview(DemoCycleConfig())
    await trading.execute(batch.id, confirmed=True)
    managed_link = batch.orders[0].order_link_id
    client.account["total_equity"] = Decimal("92000")
    client.open_orders = [
        {
            "order_link_id": managed_link,
            "symbol": "BTCUSDT",
            "status": "New",
        },
        {
            "order_link_id": "external-order",
            "symbol": "ETHUSDT",
            "status": "New",
        },
    ]
    client.positions = [
        {
            "symbol": "BTCUSDT",
            "side": "Buy",
            "size": Decimal("1"),
            "position_idx": 0,
        },
        {
            "symbol": "ETHUSDT",
            "side": "Buy",
            "size": Decimal("1"),
            "position_idx": 0,
        },
    ]
    client.events.clear()

    status = await trading.monitor()

    assert status.emergency_close is True
    assert any(
        event[0] == "cancel" and managed_link in event[1]
        for event in client.events
    )
    assert ("close", "BTCUSDT") in client.events
    assert ("close", "ETHUSDT") not in client.events


async def test_target_equity_closes_managed_lineage_and_halts():
    client = FakeDemoClient()
    trading, _, _ = service(
        [
            evaluation(
                "BTCUSDT",
                [
                    signal("milk", Side.SHORT, 0.8),
                    signal("krieg", Side.SHORT, 0.7),
                ],
            )
        ],
        client=client,
    )
    await activate(trading)
    batch = await trading.preview(DemoCycleConfig())
    await trading.execute(batch.id, confirmed=True)
    client.account["total_equity"] = Decimal("180000")
    client.positions = [
        {
            "symbol": "BTCUSDT",
            "side": "Sell",
            "size": Decimal("1"),
            "position_idx": 0,
        }
    ]
    client.events.clear()

    status = await trading.monitor()

    assert status.target_reached is True
    assert status.emergency_close is True
    assert ("close", "BTCUSDT") in client.events
