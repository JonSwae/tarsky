from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import time
import uuid
from decimal import ROUND_DOWN, ROUND_UP, Decimal
from pathlib import Path
from typing import Any, Awaitable, Callable, TypeVar

from tarsky.domain.models import MarketCategory
from tarsky.market.bybit import BybitPublicClient
from tarsky.market.bybit_demo import BybitDemoClient, BybitDemoError


T = TypeVar("T")
ALLOWED_REASONS = {"confidence_below_floor"}


def floor_step(value: Decimal, step: Decimal) -> Decimal:
    return (value / step).to_integral_value(rounding=ROUND_DOWN) * step


def price_step(value: Decimal, step: Decimal, *, up: bool = False) -> Decimal:
    rounding = ROUND_UP if up else ROUND_DOWN
    return (value / step).to_integral_value(rounding=rounding) * step


def load_agent_signals(
    database_path: Path,
    *,
    agent: str,
    limit: int = 5,
) -> list[dict[str, Any]]:
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    try:
        latest_ms = connection.execute(
            """
            SELECT MAX(generated_at_ms)
            FROM agent_signals
            WHERE agent_id = ?
            """,
            (agent,),
        ).fetchone()[0]
        rows = connection.execute(
            """
            SELECT rowid, symbol, category, payload
            FROM agent_signals
            WHERE agent_id = ? AND generated_at_ms = ?
            ORDER BY rowid DESC
            LIMIT 100
            """,
            (agent, latest_ms),
        ).fetchall()
    finally:
        connection.close()

    selected: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row["category"] != "linear" or row["symbol"] in selected:
            continue
        payload = json.loads(row["payload"])
        diagnostics = payload.get("diagnostics") or {}
        if agent == "blitz":
            direction = diagnostics.get("shadow_direction")
            confidence = Decimal(str(diagnostics.get("confidence") or "0"))
            agreement = Decimal(str(diagnostics.get("agreement") or "0"))
            eligible = (
                payload.get("abstain_reason") in ALLOWED_REASONS
                and confidence >= Decimal("0.40")
                and agreement >= Decimal("1")
            )
            signal_score = Decimal(
                str(diagnostics.get("ensemble_score") or "0")
            )
            expected_return = Decimal(
                str(diagnostics.get("expected_return_pct") or "0")
            )
            reason = payload.get("abstain_reason")
        else:
            direction = payload.get("side")
            confidence = Decimal(str(payload.get("confidence") or "0"))
            agreement = Decimal("1")
            eligible = (
                payload.get("abstain_reason") is None
                and confidence >= Decimal("0.40")
            )
            signal_score = Decimal(str(diagnostics.get("score") or "0"))
            expected_return = Decimal(
                str(payload.get("expected_return") or "0")
            )
            reason = "accepted"
        if direction not in {"long", "short"} or not eligible:
            continue
        selected[row["symbol"]] = {
            "symbol": row["symbol"],
            "direction": direction,
            "confidence": confidence,
            "agreement": agreement,
            "signal_score": signal_score,
            "expected_return": expected_return,
            "reason": reason,
        }

    return sorted(
        selected.values(),
        key=lambda signal: (
            signal["confidence"],
            abs(signal["signal_score"]),
        ),
        reverse=True,
    )[:limit]


async def retry(
    operation: Callable[[], Awaitable[T]],
    *,
    attempts: int = 5,
) -> T:
    for attempt in range(attempts):
        try:
            return await operation()
        except BybitDemoError as error:
            if attempt == attempts - 1:
                raise
            delay = 2 ** attempt if str(error).startswith("10006:") else 1 + attempt
            await asyncio.sleep(delay)
    raise RuntimeError("retry loop exhausted")


async def wait_for_position(
    client: BybitDemoClient,
    symbol: str,
    *,
    present: bool,
    timeout_seconds: int = 15,
) -> dict[str, Any] | None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        positions = await retry(client.list_positions)
        position = next(
            (item for item in positions if item["symbol"] == symbol),
            None,
        )
        if (position is not None) is present:
            return position if present else {}
        await asyncio.sleep(1)
    return None


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", choices=("blitz", "milk"), default="blitz")
    parser.add_argument("--signal-limit", type=int, default=5)
    parser.add_argument("--trades", type=int, default=50)
    parser.add_argument("--duration-seconds", type=int, default=3600)
    parser.add_argument("--hold-seconds", type=int, default=30)
    parser.add_argument("--notional", type=Decimal, default=Decimal("400"))
    parser.add_argument("--max-loss", type=Decimal, default=Decimal("500"))
    parser.add_argument(
        "--database",
        type=Path,
        default=Path("data/tarsky.sqlite3"),
    )
    parser.add_argument(
        "--result",
        type=Path,
        default=Path("data/blitz-demo-roundtrips.json"),
    )
    args = parser.parse_args()

    api_key = os.environ["TARSKY_DEMO_KEY"]
    secret = os.environ["TARSKY_DEMO_SECRET"]
    signals = load_agent_signals(
        args.database,
        agent=args.agent,
        limit=args.signal_limit,
    )
    if not signals:
        raise RuntimeError(f"no eligible {args.agent} signals")

    run_token = uuid.uuid4().hex[:8]
    link_prefix = f"tsk-{args.agent[0]}50-{run_token}"
    started_ms = time.time_ns() // 1_000_000
    deadline = time.monotonic() + args.duration_seconds
    results: list[dict[str, Any]] = []
    current_symbol: str | None = None

    async with BybitPublicClient() as market:
        instruments = {
            item.symbol: item
            for item in await market.list_instruments(MarketCategory.LINEAR)
        }

    async with BybitDemoClient(api_key=api_key, secret=secret) as client:
        initial_account = await retry(client.account_snapshot)
        if await retry(client.list_positions):
            raise RuntimeError("demo account must be flat before starting")

        try:
            for index in range(args.trades):
                if time.monotonic() + args.hold_seconds + 20 >= deadline:
                    raise RuntimeError("run deadline reached before 50 completed trades")
                realized_total = sum(
                    (
                        Decimal(item["realized_pnl_after_fees"])
                        for item in results
                    ),
                    start=Decimal("0"),
                )
                if realized_total <= -args.max_loss:
                    raise RuntimeError(
                        f"Tarsky execution loss stop reached: {realized_total}"
                    )

                signal = signals[index % len(signals)]
                symbol = signal["symbol"]
                instrument = instruments[symbol]
                async with BybitPublicClient() as market:
                    ticker = next(
                        item
                        for item in await market.list_tickers(
                            MarketCategory.LINEAR
                        )
                        if item.symbol == symbol
                    )
                quantity = floor_step(
                    max(args.notional, instrument.min_notional) / ticker.last_price,
                    instrument.qty_step,
                )
                if quantity <= 0:
                    raise RuntimeError(f"invalid quantity for {symbol}")

                await retry(
                    lambda: client.set_leverage(
                        symbol=symbol,
                        leverage=Decimal("1"),
                    )
                )
                entry_link = f"{link_prefix}-{index:02d}-e"
                exit_link = f"{link_prefix}-{index:02d}-x"
                entry_side = "Buy" if signal["direction"] == "long" else "Sell"
                trade_started_ms = time.time_ns() // 1_000_000
                current_symbol = symbol
                await retry(
                    lambda: client.create_market_order(
                        {
                            "category": "linear",
                            "symbol": symbol,
                            "side": entry_side,
                            "orderType": "Market",
                            "qty": format(quantity, "f"),
                            "positionIdx": 0,
                            "orderLinkId": entry_link,
                            "reduceOnly": False,
                            "slippageToleranceType": "Percent",
                            "slippageTolerance": "0.30",
                        }
                    )
                )
                position = await wait_for_position(client, symbol, present=True)
                if position is None:
                    raise RuntimeError(f"{symbol} entry was not confirmed")

                average_price = Decimal(position["average_price"])
                if signal["direction"] == "long":
                    stop_price = price_step(
                        average_price * Decimal("0.9965"),
                        instrument.tick_size,
                    )
                    target_price = price_step(
                        average_price * Decimal("1.007"),
                        instrument.tick_size,
                    )
                else:
                    stop_price = price_step(
                        average_price * Decimal("1.0035"),
                        instrument.tick_size,
                        up=True,
                    )
                    target_price = price_step(
                        average_price * Decimal("0.993"),
                        instrument.tick_size,
                    )

                await retry(
                    lambda: client.set_trading_stop(
                        {
                            "category": "linear",
                            "symbol": symbol,
                            "tpslMode": "Full",
                            "positionIdx": 0,
                            "takeProfit": format(target_price, "f"),
                            "stopLoss": format(stop_price, "f"),
                            "tpOrderType": "Market",
                            "slOrderType": "Market",
                        }
                    )
                )

                await asyncio.sleep(args.hold_seconds)
                open_position = await wait_for_position(
                    client,
                    symbol,
                    present=True,
                    timeout_seconds=2,
                )
                if open_position is not None:
                    await retry(
                        lambda: client.close_position(
                            open_position,
                            order_link_id=exit_link,
                        )
                    )
                if await wait_for_position(client, symbol, present=False) is None:
                    raise RuntimeError(f"{symbol} did not close")
                current_symbol = None

                executions = await retry(client.executions)
                related = [
                    item
                    for item in executions
                    if (
                        item["symbol"] == symbol
                        and item["executed_at_ms"] >= trade_started_ms
                    )
                ]
                realized = sum(
                    (
                        Decimal(item["closed_pnl"]) - Decimal(item["fee"])
                        for item in related
                    ),
                    start=Decimal("0"),
                )
                result = {
                    "trade": index + 1,
                    "symbol": symbol,
                    "direction": signal["direction"],
                    "confidence": str(signal["confidence"]),
                    "notional_target": str(args.notional),
                    "quantity": str(quantity),
                    "entry_price": str(average_price),
                    "stop_price": str(stop_price),
                    "target_price": str(target_price),
                    "realized_pnl_after_fees": str(realized),
                    "completed_at_ms": time.time_ns() // 1_000_000,
                }
                results.append(result)
                args.result.write_text(
                    json.dumps(
                        {
                            "status": "running",
                            "started_at_ms": started_ms,
                            "target_trades": args.trades,
                            "agent": args.agent,
                            "completed_trades": len(results),
                            "signals": [
                                {
                                    key: str(value)
                                    if isinstance(value, Decimal)
                                    else value
                                    for key, value in item.items()
                                }
                                for item in signals
                            ],
                            "trades": results,
                        },
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                print(
                    f"completed {index + 1}/{args.trades} "
                    f"{symbol} {signal['direction']} pnl={realized}",
                    flush=True,
                )
        finally:
            if current_symbol is not None:
                positions = await retry(client.list_positions)
                position = next(
                    (
                        item
                        for item in positions
                        if item["symbol"] == current_symbol
                    ),
                    None,
                )
                if position is not None:
                    await retry(
                        lambda: client.close_position(
                            position,
                            order_link_id=f"{link_prefix}-cleanup",
                        )
                    )
                    await wait_for_position(
                        client,
                        current_symbol,
                        present=False,
                    )

        final_account = await retry(client.account_snapshot)
        final_positions = await retry(client.list_positions)

    output = {
        "status": "completed",
        "started_at_ms": started_ms,
        "completed_at_ms": time.time_ns() // 1_000_000,
        "target_trades": args.trades,
        "agent": args.agent,
        "completed_trades": len(results),
        "initial_equity": str(initial_account["total_equity"]),
        "final_equity": str(final_account["total_equity"]),
        "equity_change": str(
            Decimal(final_account["total_equity"])
            - Decimal(initial_account["total_equity"])
        ),
        "tarsky_realized_pnl_after_fees": str(
            sum(
                (
                    Decimal(item["realized_pnl_after_fees"])
                    for item in results
                ),
                start=Decimal("0"),
            )
        ),
        "open_positions": final_positions,
        "trades": results,
    }
    args.result.write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(json.dumps(output, indent=2), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
