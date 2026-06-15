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


def floor_step(value: Decimal, step: Decimal) -> Decimal:
    return (value / step).to_integral_value(rounding=ROUND_DOWN) * step


def price_step(value: Decimal, step: Decimal, *, up: bool = False) -> Decimal:
    rounding = ROUND_UP if up else ROUND_DOWN
    return (value / step).to_integral_value(rounding=rounding) * step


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


def load_consensus(
    database_path: Path,
    *,
    limit: int,
    minimum_confidence: Decimal = Decimal("0.35"),
) -> list[dict[str, Any]]:
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    try:
        latest_ms = connection.execute(
            "SELECT MAX(decided_at_ms) FROM ensemble_decisions"
        ).fetchone()[0]
        rows = connection.execute(
            """
            SELECT symbol, category, payload
            FROM ensemble_decisions
            WHERE decided_at_ms = ?
            ORDER BY rowid DESC
            """,
            (latest_ms,),
        ).fetchall()
    finally:
        connection.close()

    signals: list[dict[str, Any]] = []
    for row in rows:
        payload = json.loads(row["payload"])
        selected = set((payload.get("diagnostics") or {}).get("selected_engine_ids") or [])
        if (
            row["category"] != "linear"
            or payload.get("side") not in {"long", "short"}
            or "milk" not in selected
            or not selected.intersection({"original_tars", "learning_tars"})
        ):
            continue
        confidence = Decimal(str(payload.get("confidence") or "0"))
        expected_return = Decimal(str(payload.get("expected_return") or "0"))
        if confidence < minimum_confidence:
            continue
        signals.append(
            {
                "symbol": row["symbol"],
                "direction": payload["side"],
                "confidence": confidence,
                "expected_return": expected_return,
                "selected_engine_ids": sorted(selected),
                "score": confidence * abs(expected_return),
            }
        )
    return sorted(signals, key=lambda item: item["score"], reverse=True)[:limit]


def allocate_notional(
    signals: list[dict[str, Any]],
    *,
    gross: Decimal,
    minimum: Decimal,
    maximum: Decimal,
) -> dict[str, Decimal]:
    if not signals:
        return {}
    weights = {
        item["symbol"]: max(item["score"], Decimal("0.000001"))
        for item in signals
    }
    allocations = {item["symbol"]: minimum for item in signals}
    remaining = gross - minimum * Decimal(len(signals))
    if remaining < 0:
        raise ValueError("gross exposure is below aggregate minimum")

    while remaining > Decimal("0.01"):
        eligible = {
            symbol: weight
            for symbol, weight in weights.items()
            if allocations[symbol] < maximum
        }
        if not eligible:
            break
        total_weight = sum(eligible.values(), start=Decimal("0"))
        distributed = Decimal("0")
        for symbol, weight in eligible.items():
            room = maximum - allocations[symbol]
            addition = min(room, remaining * weight / total_weight)
            addition = addition.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
            allocations[symbol] += addition
            distributed += addition
        if distributed <= 0:
            break
        remaining -= distributed

    if remaining > 0:
        for symbol in allocations:
            room = maximum - allocations[symbol]
            addition = min(room, remaining)
            allocations[symbol] += addition
            remaining -= addition
            if remaining <= 0:
                break
    return allocations


async def wait_all_flat(
    client: BybitDemoClient,
    symbols: set[str],
    *,
    timeout_seconds: int = 20,
) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        positions = await retry(client.list_positions)
        if not any(item["symbol"] in symbols for item in positions):
            return True
        await asyncio.sleep(1)
    return False


async def close_symbols(
    client: BybitDemoClient,
    symbols: set[str],
    *,
    link_prefix: str,
) -> None:
    positions = await retry(client.list_positions)
    for index, position in enumerate(positions):
        if position["symbol"] not in symbols:
            continue
        await retry(
            lambda position=position, index=index: client.close_position(
                position,
                order_link_id=f"{link_prefix}-c{index}",
            )
        )
    if not await wait_all_flat(client, symbols):
        raise RuntimeError("batch positions did not close")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--batches", type=int, default=10)
    parser.add_argument("--positions", type=int, default=5)
    parser.add_argument("--hold-seconds", type=int, default=180)
    parser.add_argument("--gross", type=Decimal, default=Decimal("50000"))
    parser.add_argument("--min-notional", type=Decimal, default=Decimal("1000"))
    parser.add_argument("--max-notional", type=Decimal, default=Decimal("15000"))
    parser.add_argument("--stop-pct", type=Decimal, default=Decimal("0.5"))
    parser.add_argument("--target-pct", type=Decimal, default=Decimal("1.0"))
    parser.add_argument("--max-loss", type=Decimal, default=Decimal("500"))
    parser.add_argument(
        "--database",
        type=Path,
        default=Path("data/tarsky.sqlite3"),
    )
    parser.add_argument(
        "--result",
        type=Path,
        default=Path("data/tarsky-demo-batches.json"),
    )
    args = parser.parse_args()

    signals = load_consensus(args.database, limit=args.positions)
    if len(signals) != args.positions:
        raise RuntimeError(
            f"expected {args.positions} current consensus signals, got {len(signals)}"
        )
    allocations = allocate_notional(
        signals,
        gross=args.gross,
        minimum=args.min_notional,
        maximum=args.max_notional,
    )
    if sum(allocations.values(), start=Decimal("0")) > args.gross:
        raise RuntimeError("allocation exceeds gross exposure cap")

    api_key = os.environ["TARSKY_DEMO_KEY"]
    secret = os.environ["TARSKY_DEMO_SECRET"]
    run_id = uuid.uuid4().hex[:8]
    run_prefix = f"tsk-g50-{run_id}"
    started_ms = time.time_ns() // 1_000_000
    results: list[dict[str, Any]] = []
    symbols = {item["symbol"] for item in signals}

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
            for batch_index in range(args.batches):
                realized_total = sum(
                    (
                        Decimal(trade["realized_pnl_after_fees"])
                        for batch in results
                        for trade in batch["trades"]
                    ),
                    start=Decimal("0"),
                )
                if realized_total <= -args.max_loss:
                    raise RuntimeError(
                        f"Tarsky execution loss stop reached: {realized_total}"
                    )

                async with BybitPublicClient() as market:
                    tickers = {
                        item.symbol: item
                        for item in await market.list_tickers(
                            MarketCategory.LINEAR
                        )
                        if item.symbol in symbols
                    }

                batch_started_ms = time.time_ns() // 1_000_000
                entry_links: dict[str, str] = {}
                for position_index, signal in enumerate(signals):
                    symbol = signal["symbol"]
                    instrument = instruments[symbol]
                    ticker = tickers[symbol]
                    quantity = floor_step(
                        allocations[symbol] / ticker.last_price,
                        instrument.qty_step,
                    )
                    if quantity <= 0:
                        raise RuntimeError(f"invalid quantity for {symbol}")
                    await retry(
                        lambda symbol=symbol: client.set_leverage(
                            symbol=symbol,
                            leverage=Decimal("1"),
                        )
                    )
                    entry_link = (
                        f"{run_prefix}-{batch_index:02d}-{position_index}-e"
                    )
                    entry_links[symbol] = entry_link
                    await retry(
                        lambda signal=signal, symbol=symbol, quantity=quantity,
                        entry_link=entry_link: client.create_market_order(
                            {
                                "category": "linear",
                                "symbol": symbol,
                                "side": (
                                    "Buy"
                                    if signal["direction"] == "long"
                                    else "Sell"
                                ),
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

                positions = await retry(client.list_positions)
                opened = {
                    item["symbol"]: item
                    for item in positions
                    if item["symbol"] in symbols
                }
                if set(opened) != symbols:
                    raise RuntimeError("not every batch entry was confirmed")

                for signal in signals:
                    symbol = signal["symbol"]
                    instrument = instruments[symbol]
                    average_price = Decimal(opened[symbol]["average_price"])
                    direction = Decimal("1") if signal["direction"] == "long" else Decimal("-1")
                    stop_price = price_step(
                        average_price
                        * (
                            Decimal("1")
                            - direction * args.stop_pct / Decimal("100")
                        ),
                        instrument.tick_size,
                        up=signal["direction"] == "short",
                    )
                    target_price = price_step(
                        average_price
                        * (
                            Decimal("1")
                            + direction * args.target_pct / Decimal("100")
                        ),
                        instrument.tick_size,
                        up=signal["direction"] == "long",
                    )
                    await retry(
                        lambda symbol=symbol, stop_price=stop_price,
                        target_price=target_price: client.set_trading_stop(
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
                await close_symbols(
                    client,
                    symbols,
                    link_prefix=f"{run_prefix}-{batch_index:02d}",
                )

                executions = await retry(client.executions)
                batch_trades: list[dict[str, Any]] = []
                for signal in signals:
                    symbol = signal["symbol"]
                    related = [
                        item
                        for item in executions
                        if (
                            item["symbol"] == symbol
                            and item["executed_at_ms"] >= batch_started_ms
                        )
                    ]
                    realized = sum(
                        (
                            Decimal(item["closed_pnl"]) - Decimal(item["fee"])
                            for item in related
                        ),
                        start=Decimal("0"),
                    )
                    batch_trades.append(
                        {
                            "trade": batch_index * len(signals)
                            + len(batch_trades)
                            + 1,
                            "symbol": symbol,
                            "direction": signal["direction"],
                            "confidence": str(signal["confidence"]),
                            "expected_return": str(signal["expected_return"]),
                            "selected_engine_ids": signal["selected_engine_ids"],
                            "target_notional": str(allocations[symbol]),
                            "realized_pnl_after_fees": str(realized),
                        }
                    )
                results.append(
                    {
                        "batch": batch_index + 1,
                        "gross_target": str(
                            sum(allocations.values(), start=Decimal("0"))
                        ),
                        "trades": batch_trades,
                        "completed_at_ms": time.time_ns() // 1_000_000,
                    }
                )
                args.result.write_text(
                    json.dumps(
                        {
                            "status": "running",
                            "started_at_ms": started_ms,
                            "completed_batches": len(results),
                            "completed_trades": len(results) * len(signals),
                            "signals": [
                                {
                                    key: str(value)
                                    if isinstance(value, Decimal)
                                    else value
                                    for key, value in item.items()
                                }
                                for item in signals
                            ],
                            "allocations": {
                                key: str(value)
                                for key, value in allocations.items()
                            },
                            "batches": results,
                        },
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                batch_pnl = sum(
                    (
                        Decimal(item["realized_pnl_after_fees"])
                        for item in batch_trades
                    ),
                    start=Decimal("0"),
                )
                print(
                    f"completed batch {batch_index + 1}/{args.batches} "
                    f"trades={(batch_index + 1) * len(signals)} "
                    f"pnl={batch_pnl}",
                    flush=True,
                )
        finally:
            await close_symbols(
                client,
                symbols,
                link_prefix=f"{run_prefix}-cleanup",
            )

        final_account = await retry(client.account_snapshot)
        final_positions = await retry(client.list_positions)

    realized_total = sum(
        (
            Decimal(trade["realized_pnl_after_fees"])
            for batch in results
            for trade in batch["trades"]
        ),
        start=Decimal("0"),
    )
    output = {
        "status": "completed",
        "started_at_ms": started_ms,
        "completed_at_ms": time.time_ns() // 1_000_000,
        "completed_batches": len(results),
        "completed_trades": len(results) * len(signals),
        "gross_target": str(sum(allocations.values(), start=Decimal("0"))),
        "allocations": {key: str(value) for key, value in allocations.items()},
        "tarsky_realized_pnl_after_fees": str(realized_total),
        "initial_equity": str(initial_account["total_equity"]),
        "final_equity": str(final_account["total_equity"]),
        "open_positions": final_positions,
        "batches": results,
    }
    args.result.write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(json.dumps(output, indent=2), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
