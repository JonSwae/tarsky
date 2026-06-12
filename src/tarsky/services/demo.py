from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Callable
from decimal import Decimal, ROUND_DOWN
from typing import Any, Protocol

from tarsky.demo.consensus import DemoConsensus
from tarsky.demo.models import (
    DemoBatchPreview,
    DemoCapitalState,
    DemoCycleConfig,
    DemoExecutionRecord,
    DemoExecutionResult,
    DemoManagedOrder,
    DemoMonitorStatus,
    DemoOrderIntent,
    DemoPolicyRecord,
)
from tarsky.demo.policy import DemoCapitalPolicy
from tarsky.domain.models import Side
from tarsky.market.bybit_demo import BybitDemoError
from tarsky.persistence.database import Database
from tarsky.persistence.demo import DemoRepository
from tarsky.services.trader import CandidateEvaluation


class DemoClient(Protocol):
    async def account_snapshot(self) -> dict[str, Any]: ...
    async def list_positions(self) -> list[dict[str, Any]]: ...
    async def list_open_orders(self) -> list[dict[str, Any]]: ...
    async def order_history(
        self,
        *,
        order_link_id: str,
    ) -> list[dict[str, Any]]: ...
    async def executions(
        self,
        *,
        order_link_id: str | None = None,
    ) -> list[dict[str, Any]]: ...
    async def set_leverage(
        self,
        *,
        symbol: str,
        leverage: Decimal,
    ) -> None: ...
    async def create_market_order(
        self,
        order: dict[str, Any],
    ) -> dict[str, str]: ...
    async def set_trading_stop(
        self,
        protection: dict[str, Any],
    ) -> None: ...
    async def cancel_order(
        self,
        *,
        symbol: str,
        order_link_id: str,
    ) -> None: ...
    async def close_position(
        self,
        position: dict[str, Any],
        *,
        order_link_id: str,
    ) -> dict[str, str]: ...


class CandidateEvaluator(Protocol):
    async def evaluate_candidates(
        self,
        cycle_time_ms: int,
    ) -> tuple[CandidateEvaluation, ...]: ...


class DemoExecutionError(RuntimeError):
    pass


class DemoTradingService:
    def __init__(
        self,
        *,
        database: Database,
        trader: CandidateEvaluator | None,
        client: DemoClient,
        clock_ms: Callable[[], int] | None = None,
    ) -> None:
        self.database = database
        self.trader = trader
        self.client = client
        self.clock_ms = clock_ms or (lambda: time.time_ns() // 1_000_000)
        self.consensus = DemoConsensus()

    async def activate(
        self,
        policy: DemoCapitalPolicy | None = None,
    ) -> DemoPolicyRecord:
        account = await self.client.account_snapshot()
        total_equity = Decimal(str(account["total_equity"]))
        policy = policy or DemoCapitalPolicy()
        required = policy.reserve_floor + policy.initial_sleeve
        if total_equity < required:
            raise DemoExecutionError(
                f"demo equity must be at least {required}"
            )
        now_ms = self.clock_ms()
        with self.database.session() as session:
            record = DemoRepository(session).activate_policy(
                reference_equity=total_equity,
                initial_sleeve=policy.initial_sleeve,
                reserve_floor=policy.reserve_floor,
                entry_stop_equity=policy.entry_stop_equity,
                emergency_equity=policy.emergency_equity,
                target_equity=policy.target_equity,
                activated_at_ms=now_ms,
            )
            session.commit()
        return record

    async def preview(
        self,
        config: DemoCycleConfig,
    ) -> DemoBatchPreview:
        now_ms = self.clock_ms()
        account = await self.client.account_snapshot()
        positions = await self.client.list_positions()
        policy_record, realized_pnl = self._policy_and_pnl()
        policy = self._capital_policy(policy_record)
        state = self._capital_state(account, realized_pnl)
        capital = policy.evaluate(state)
        if not capital.entries_enabled:
            raise DemoExecutionError("demo entries are disabled")
        if self.trader is None:
            raise DemoExecutionError(
                "an active Tarsky agent selection is required"
            )

        evaluations = await self.trader.evaluate_candidates(now_ms)
        occupied_symbols = {
            str(position.get("symbol") or "").upper()
            for position in positions
            if Decimal(str(position.get("size") or "0")) > 0
        }
        actionable: list[
            tuple[CandidateEvaluation, Any]
        ] = []
        for evaluation in evaluations:
            if evaluation.candidate.symbol in occupied_symbols:
                continue
            selection = self.consensus.select(
                evaluation.signals,
                weights=evaluation.weights,
                health=evaluation.engine_health,
            )
            if selection.side is not Side.FLAT:
                actionable.append((evaluation, selection))
        actionable = actionable[: config.max_positions]

        preview_id = self._preview_id(
            now_ms,
            capital.total_equity,
            actionable,
        )
        orders = self._allocate_orders(
            preview_id=preview_id,
            state=state,
            policy=policy,
            capital=capital,
            actionable=actionable,
            config=config,
        )
        preview = DemoBatchPreview(
            id=preview_id,
            created_at_ms=now_ms,
            expires_at_ms=now_ms + config.preview_ttl_ms,
            capital=capital,
            orders=tuple(orders),
        )
        with self.database.session() as session:
            saved = DemoRepository(session).save_preview(preview)
            session.commit()
        return saved

    async def execute(
        self,
        preview_id: str,
        *,
        confirmed: bool,
    ) -> DemoExecutionResult:
        if not confirmed:
            raise DemoExecutionError("explicit demo confirmation is required")
        with self.database.session() as session:
            repository = DemoRepository(session)
            preview = repository.preview(preview_id)
            if preview.status == "claimed":
                managed = repository.managed_orders()
                links = tuple(
                    order.order_link_id
                    for order in managed
                    if order.preview_id == preview_id
                )
                return DemoExecutionResult(
                    preview_id=preview_id,
                    status="already_executed",
                    order_link_ids=links,
                )

        account = await self.client.account_snapshot()
        policy_record, realized_pnl = self._policy_and_pnl()
        policy = self._capital_policy(policy_record)
        capital = policy.evaluate(
            self._capital_state(account, realized_pnl)
        )
        required_margin = sum(
            (order.margin for order in preview.orders),
            start=Decimal("0"),
        )
        if not capital.entries_enabled:
            raise DemoExecutionError("demo entries are disabled")
        if required_margin > capital.deployable_capital:
            raise DemoExecutionError(
                "available demo sleeve changed after preview"
            )

        now_ms = self.clock_ms()
        with self.database.session() as session:
            claimed = DemoRepository(session).claim_preview(
                preview_id,
                claimed_at_ms=now_ms,
            )
            session.commit()

        completed: list[str] = []
        for intent in claimed.orders:
            try:
                existing = await self.client.order_history(
                    order_link_id=intent.order_link_id
                )
                if existing:
                    self._record_historical_order(
                        claimed.id,
                        intent,
                        existing[0],
                        now_ms,
                    )
                    completed.append(intent.order_link_id)
                    continue
                await self.client.set_leverage(
                    symbol=intent.symbol,
                    leverage=intent.leverage,
                )
                acknowledgement = await self.client.create_market_order(
                    self._entry_payload(intent)
                )
                self._record_order(
                    claimed.id,
                    intent,
                    acknowledgement,
                    now_ms,
                )
                try:
                    await self._reconcile_entry(intent.order_link_id)
                    await self.client.set_trading_stop(
                        self._protection_payload(intent)
                    )
                except Exception as error:
                    await self._close_unprotected(intent)
                    self._update_order(
                        intent.order_link_id,
                        "emergency_closed",
                        now_ms,
                    )
                    self._halt("protective_stop_failure", now_ms)
                    return DemoExecutionResult(
                        preview_id=preview_id,
                        status="halted",
                        order_link_ids=tuple(completed),
                        reason=type(error).__name__,
                    )
                self._update_order(
                    intent.order_link_id,
                    "protected",
                    now_ms,
                )
                completed.append(intent.order_link_id)
            except Exception as error:
                self._halt("batch_execution_failure", now_ms)
                return DemoExecutionResult(
                    preview_id=preview_id,
                    status="halted",
                    order_link_ids=tuple(completed),
                    reason=type(error).__name__,
                )
        return DemoExecutionResult(
            preview_id=preview_id,
            status="executed",
            order_link_ids=tuple(completed),
        )

    async def _reconcile_entry(self, order_link_id: str) -> dict[str, Any]:
        for attempt in range(5):
            history = await self.client.order_history(
                order_link_id=order_link_id
            )
            if history:
                order = history[0]
                status = str(order.get("status") or "")
                if status in {"Rejected", "Cancelled", "Deactivated"}:
                    raise DemoExecutionError(
                        f"demo entry ended with status {status}"
                    )
                if (
                    status == "Filled"
                    or Decimal(
                        str(order.get("filled_quantity") or "0")
                    )
                    > 0
                ):
                    return order
            if attempt < 4:
                await asyncio.sleep(0.2)
        raise DemoExecutionError(
            f"demo entry {order_link_id} did not reconcile"
        )

    async def monitor(self) -> DemoMonitorStatus:
        account = await self.client.account_snapshot()
        positions = await self.client.list_positions()
        open_orders = await self.client.list_open_orders()
        executions = await self.client.executions()
        now_ms = self.clock_ms()

        with self.database.session() as session:
            repository = DemoRepository(session)
            managed = repository.managed_orders()
            managed_ids = {order.order_link_id for order in managed}
            for raw in executions:
                link_id = str(raw.get("order_link_id") or "")
                if link_id not in managed_ids:
                    continue
                fee = Decimal(str(raw.get("fee") or "0"))
                closed_pnl = Decimal(str(raw.get("closed_pnl") or "0"))
                repository.record_execution(
                    DemoExecutionRecord(
                        execution_id=str(raw["execution_id"]),
                        order_link_id=link_id,
                        symbol=str(raw["symbol"]),
                        side=self._side_from_bybit(str(raw["side"])),
                        quantity=Decimal(str(raw["quantity"])),
                        price=Decimal(str(raw["price"])),
                        fee=fee,
                        realized_pnl=closed_pnl - fee,
                        executed_at_ms=int(raw["executed_at_ms"]),
                    )
                )
            realized_pnl = repository.realized_pnl()
            policy_record = repository.active_policy()
            session.commit()
        if policy_record is None:
            raise DemoExecutionError("no active demo policy")

        policy = self._capital_policy(policy_record)
        capital = policy.evaluate(
            self._capital_state(account, realized_pnl)
        )
        cancelled = 0
        closed = 0
        if capital.emergency_close:
            reason = (
                "target_reached"
                if capital.target_reached
                else "emergency_equity"
            )
            cancelled, closed = await self._emergency_actions(
                managed,
                open_orders,
                positions,
                reason=reason,
                now_ms=now_ms,
            )
        managed_symbols = {
            order.symbol
            for order in managed
            if order.state not in {"closed", "cancelled", "emergency_closed"}
        }
        return DemoMonitorStatus(
            capital=capital,
            entries_enabled=capital.entries_enabled,
            emergency_close=capital.emergency_close,
            target_reached=capital.target_reached,
            managed_order_count=len(managed),
            managed_position_count=sum(
                1
                for position in positions
                if str(position.get("symbol") or "") in managed_symbols
            ),
            cancelled_order_count=cancelled,
            closed_position_count=closed,
        )

    async def emergency_stop(self) -> DemoMonitorStatus:
        account = await self.client.account_snapshot()
        positions = await self.client.list_positions()
        open_orders = await self.client.list_open_orders()
        with self.database.session() as session:
            repository = DemoRepository(session)
            managed = repository.managed_orders()
            policy_record = repository.active_policy()
            realized_pnl = repository.realized_pnl()
        if policy_record is None:
            raise DemoExecutionError("no active demo policy")
        now_ms = self.clock_ms()
        cancelled, closed = await self._emergency_actions(
            managed,
            open_orders,
            positions,
            reason="manual_emergency_stop",
            now_ms=now_ms,
        )
        capital = self._capital_policy(policy_record).evaluate(
            self._capital_state(account, realized_pnl)
        )
        return DemoMonitorStatus(
            capital=capital,
            entries_enabled=False,
            emergency_close=True,
            target_reached=capital.target_reached,
            managed_order_count=len(managed),
            managed_position_count=0,
            cancelled_order_count=cancelled,
            closed_position_count=closed,
        )

    def _allocate_orders(
        self,
        *,
        preview_id: str,
        state: DemoCapitalState,
        policy: DemoCapitalPolicy,
        capital: Any,
        actionable: list[tuple[CandidateEvaluation, Any]],
        config: DemoCycleConfig,
    ) -> list[DemoOrderIntent]:
        if not actionable:
            return []
        allocated_loss = state.open_risk
        remaining_margin = capital.deployable_capital
        output: list[DemoOrderIntent] = []
        for index, (evaluation, selection) in enumerate(actionable):
            slots = Decimal(len(actionable) - index)
            requested_margin = (
                remaining_margin / slots
            ).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
            if requested_margin <= 0:
                break
            instrument = evaluation.candidate.instrument
            price = evaluation.candidate.ticker.last_price
            leverage = self._adaptive_leverage(
                selection.confidence,
                evaluation.volatility_pct,
                min(config.max_leverage, instrument.max_leverage),
            )
            raw_notional = requested_margin * leverage
            quantity = self._floor_step(
                raw_notional / price,
                instrument.qty_step,
            )
            notional = quantity * price
            if quantity <= 0 or notional < instrument.min_notional:
                continue
            margin = notional / leverage
            selected_signals = [
                evaluation.signals[
                    next(
                        position
                        for position, signal in enumerate(evaluation.signals)
                        if signal.agent_id == engine_id
                    )
                ]
                for engine_id in selection.engine_ids
            ]
            stop_distance = self._average_optional(
                selected_signals,
                "stop_distance_pct",
                config.default_stop_distance_pct,
            )
            target_distance = self._average_optional(
                selected_signals,
                "target_distance_pct",
                stop_distance * config.reward_to_risk,
            )
            direction = (
                Decimal("1")
                if selection.side is Side.LONG
                else Decimal("-1")
            )
            stop_price = self._floor_step(
                price
                * (
                    Decimal("1")
                    - direction * stop_distance / Decimal("100")
                ),
                instrument.tick_size,
            )
            target_price = self._floor_step(
                price
                * (
                    Decimal("1")
                    + direction * target_distance / Decimal("100")
                ),
                instrument.tick_size,
            )
            candidate_risk = notional * stop_distance / Decimal("100")
            estimated_fees = notional * Decimal("0.0012")
            estimated_slippage = (
                notional
                * config.slippage_tolerance_pct
                / Decimal("100")
            )
            risk_state = state.model_copy(
                update={"open_risk": allocated_loss}
            )
            admission = policy.admit(
                risk_state,
                candidate_risk=candidate_risk,
                fees=estimated_fees,
                slippage=estimated_slippage,
            )
            if not admission.approved:
                continue
            link_hash = hashlib.sha256(
                f"{preview_id}:{index}:{instrument.symbol}".encode()
            ).hexdigest()[:12]
            order_link_id = f"tsk-{link_hash}-{index}"
            output.append(
                DemoOrderIntent(
                    order_link_id=order_link_id,
                    symbol=instrument.symbol,
                    side=selection.side,
                    quantity=quantity,
                    leverage=leverage,
                    margin=margin,
                    notional=notional,
                    stop_price=stop_price,
                    target_price=target_price,
                    selected_engine_ids=selection.engine_ids,
                    selected_families=selection.engine_families,
                    candidate_risk=candidate_risk,
                    estimated_fees=estimated_fees,
                    estimated_slippage=estimated_slippage,
                    slippage_tolerance_pct=(
                        config.slippage_tolerance_pct
                    ),
                    worst_case_equity=admission.projected_equity,
                )
            )
            allocated_loss += (
                candidate_risk + estimated_fees + estimated_slippage
            )
            remaining_margin -= margin
        return output

    async def _emergency_actions(
        self,
        managed: list[DemoManagedOrder],
        open_orders: list[dict[str, Any]],
        positions: list[dict[str, Any]],
        *,
        reason: str,
        now_ms: int,
    ) -> tuple[int, int]:
        managed_by_id = {order.order_link_id: order for order in managed}
        cancelled = 0
        for raw in open_orders:
            link_id = str(raw.get("order_link_id") or "")
            managed_order = managed_by_id.get(link_id)
            if managed_order is None:
                continue
            await self.client.cancel_order(
                symbol=managed_order.symbol,
                order_link_id=link_id,
            )
            self._update_order(link_id, "cancelled", now_ms)
            cancelled += 1

        active = {
            (order.symbol, order.side)
            for order in managed
            if order.state not in {"closed", "cancelled", "emergency_closed"}
        }
        closed = 0
        for position in positions:
            symbol = str(position.get("symbol") or "")
            side = self._side_from_bybit(str(position.get("side") or ""))
            if (symbol, side) not in active:
                continue
            close_link = "tsk-close-" + hashlib.sha256(
                f"{symbol}:{side.value}:{now_ms}".encode()
            ).hexdigest()[:16]
            await self.client.close_position(
                position,
                order_link_id=close_link,
            )
            for order in managed:
                if order.symbol == symbol and order.side is side:
                    self._update_order(
                        order.order_link_id,
                        "emergency_closed",
                        now_ms,
                    )
            closed += 1
        self._halt(reason, now_ms)
        return cancelled, closed

    async def _close_unprotected(self, intent: DemoOrderIntent) -> None:
        await self.client.close_position(
            {
                "symbol": intent.symbol,
                "side": "Buy" if intent.side is Side.LONG else "Sell",
                "size": intent.quantity,
                "position_idx": 0,
            },
            order_link_id=(
                "tsk-close-"
                + hashlib.sha256(intent.order_link_id.encode()).hexdigest()[:16]
            ),
        )

    def _policy_and_pnl(self) -> tuple[DemoPolicyRecord, Decimal]:
        with self.database.session() as session:
            repository = DemoRepository(session)
            policy = repository.active_policy()
            realized_pnl = repository.realized_pnl()
        if policy is None:
            raise DemoExecutionError("no active demo policy")
        return policy, realized_pnl

    @staticmethod
    def _capital_policy(record: DemoPolicyRecord) -> DemoCapitalPolicy:
        return DemoCapitalPolicy(
            initial_sleeve=record.initial_sleeve,
            reserve_floor=record.reserve_floor,
            entry_stop_equity=record.entry_stop_equity,
            emergency_equity=record.emergency_equity,
            target_equity=record.target_equity,
        )

    @staticmethod
    def _capital_state(
        account: dict[str, Any],
        realized_pnl: Decimal,
    ) -> DemoCapitalState:
        return DemoCapitalState(
            total_equity=Decimal(str(account["total_equity"])),
            realized_tarsky_pnl=realized_pnl,
            unrealized_tarsky_pnl=Decimal(
                str(account.get("unrealized_pnl") or "0")
            ),
            committed_margin=Decimal(
                str(account.get("initial_margin") or "0")
            ),
            open_risk=Decimal("0"),
        )

    @staticmethod
    def _preview_id(
        now_ms: int,
        equity: Decimal,
        actionable: list[tuple[CandidateEvaluation, Any]],
    ) -> str:
        payload = {
            "created_at_ms": now_ms,
            "equity": str(equity),
            "signals": [
                {
                    "cycle_id": evaluation.cycle_id,
                    "symbol": evaluation.candidate.symbol,
                    "side": selection.side.value,
                    "families": list(selection.engine_families),
                }
                for evaluation, selection in actionable
            ],
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return "demo-" + hashlib.sha256(canonical.encode()).hexdigest()[:24]

    @staticmethod
    def _adaptive_leverage(
        confidence: float,
        volatility_pct: Decimal,
        maximum: Decimal,
    ) -> Decimal:
        raw = Decimal("1") + Decimal(str(confidence)) * Decimal("4")
        volatility_penalty = max(
            Decimal("0.25"),
            Decimal("1") - volatility_pct / Decimal("25"),
        )
        return min(maximum, max(Decimal("1"), raw * volatility_penalty)).quantize(
            Decimal("0.01"),
            rounding=ROUND_DOWN,
        )

    @staticmethod
    def _floor_step(value: Decimal, step: Decimal) -> Decimal:
        return (value / step).to_integral_value(rounding=ROUND_DOWN) * step

    @staticmethod
    def _average_optional(
        signals: list[Any],
        field: str,
        default: Decimal,
    ) -> Decimal:
        values = [
            Decimal(str(getattr(signal, field)))
            for signal in signals
            if getattr(signal, field) is not None
        ]
        if not values:
            return default
        return sum(values, start=Decimal("0")) / Decimal(len(values))

    @staticmethod
    def _entry_payload(intent: DemoOrderIntent) -> dict[str, Any]:
        return {
            "category": "linear",
            "symbol": intent.symbol,
            "side": "Buy" if intent.side is Side.LONG else "Sell",
            "orderType": "Market",
            "qty": format(intent.quantity, "f"),
            "positionIdx": 0,
            "orderLinkId": intent.order_link_id,
            "reduceOnly": False,
            "slippageToleranceType": "Percent",
            "slippageTolerance": format(
                intent.slippage_tolerance_pct,
                "f",
            ),
        }

    @staticmethod
    def _protection_payload(intent: DemoOrderIntent) -> dict[str, Any]:
        return {
            "category": "linear",
            "symbol": intent.symbol,
            "tpslMode": "Full",
            "positionIdx": 0,
            "takeProfit": format(intent.target_price, "f"),
            "stopLoss": format(intent.stop_price, "f"),
            "tpOrderType": "Market",
            "slOrderType": "Market",
        }

    def _record_order(
        self,
        preview_id: str,
        intent: DemoOrderIntent,
        acknowledgement: dict[str, str],
        now_ms: int,
    ) -> None:
        with self.database.session() as session:
            DemoRepository(session).record_order(
                DemoManagedOrder(
                    order_link_id=intent.order_link_id,
                    preview_id=preview_id,
                    symbol=intent.symbol,
                    side=intent.side,
                    state="acknowledged",
                    quantity=intent.quantity,
                    leverage=intent.leverage,
                    bybit_order_id=acknowledgement.get("order_id"),
                    created_at_ms=now_ms,
                )
            )
            session.commit()

    def _record_historical_order(
        self,
        preview_id: str,
        intent: DemoOrderIntent,
        historical: dict[str, Any],
        now_ms: int,
    ) -> None:
        self._record_order(
            preview_id,
            intent,
            {"order_id": str(historical.get("order_id") or "")},
            now_ms,
        )
        self._update_order(intent.order_link_id, "reconciled", now_ms)

    def _update_order(
        self,
        order_link_id: str,
        state: str,
        now_ms: int,
    ) -> None:
        with self.database.session() as session:
            DemoRepository(session).update_order(
                order_link_id,
                state=state,
                updated_at_ms=now_ms,
            )
            session.commit()

    def _halt(self, reason: str, now_ms: int) -> None:
        with self.database.session() as session:
            repository = DemoRepository(session)
            if repository.active_policy() is not None:
                repository.mark_halted(reason, halted_at_ms=now_ms)
                session.commit()

    @staticmethod
    def _side_from_bybit(value: str) -> Side:
        return Side.LONG if value.lower() == "buy" else Side.SHORT
