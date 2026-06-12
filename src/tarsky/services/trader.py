from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from tarsky.agents.gateway import EngineGateway
from tarsky.agents.performance import PerformanceContext, PerformanceService
from tarsky.agents.selector import EngineSelector
from tarsky.domain.models import (
    AgentRequest,
    AgentSignal,
    Candidate,
    Candle,
    Instrument,
    MarketCategory,
    OrderSide,
    PaperOrder,
    PaperPosition,
    Side,
    Ticker,
)
from tarsky.market.ranking import rank_candidates
from tarsky.market.universe import EligibilityPolicy, STABLECOINS
from tarsky.paper.broker import PaperBroker, PaperOrderRejected
from tarsky.paper.portfolio import PaperPortfolio
from tarsky.persistence.journal import NullTradingJournal, TradingJournal
from tarsky.risk.engine import RiskEngine, RiskRequest


class PublicMarket(Protocol):
    async def list_instruments(
        self,
        category: MarketCategory,
    ) -> list[Instrument]: ...

    async def list_tickers(self, category: MarketCategory) -> list[Ticker]: ...

    async def get_klines(
        self,
        category: MarketCategory,
        symbol: str,
        interval_minutes: int,
        limit: int = 1000,
    ) -> list[Candle]: ...


@dataclass(frozen=True)
class CycleResult:
    run_id: str
    cycle_id: str
    universe_count: int
    candidates: tuple[Candidate, ...]
    signals_evaluated: int
    risk_approved: int
    orders_created: int
    positions_opened: int


@dataclass(frozen=True)
class CandidateEvaluation:
    cycle_id: str
    candidate: Candidate
    signals: tuple[AgentSignal, ...]
    weights: dict[str, float] | None
    sample_counts: dict[str, int] | None
    engine_health: dict[str, str]
    volatility_pct: Decimal


class TraderService:
    def __init__(
        self,
        *,
        run_id: str,
        market: PublicMarket,
        engine_gateway: EngineGateway,
        risk_engine: RiskEngine,
        broker: PaperBroker,
        portfolio: PaperPortfolio,
        journal: TradingJournal | None = None,
        candidate_limit: int = 25,
        selector: EngineSelector | None = None,
        performance: PerformanceService | None = None,
        weighting: str = "performance",
    ) -> None:
        self.run_id = run_id
        self.market = market
        self.engine_gateway = engine_gateway
        self.risk_engine = risk_engine
        self.broker = broker
        self.portfolio = portfolio
        self.journal = journal or NullTradingJournal()
        self.candidate_limit = candidate_limit
        self.selector = selector or EngineSelector()
        self.performance = performance
        self.weighting = weighting
        self._candle_cache: dict[
            tuple[MarketCategory, str],
            tuple[list[Candle], list[Candle]],
        ] = {}
        self._candle_semaphore = asyncio.Semaphore(5)

    async def evaluate_candidates(
        self,
        cycle_time_ms: int,
    ) -> tuple[CandidateEvaluation, ...]:
        self._candle_cache.clear()
        cycle_id = f"{self.run_id}:{cycle_time_ms}"
        instruments, tickers = await asyncio.gather(
            self.market.list_instruments(MarketCategory.LINEAR),
            self.market.list_tickers(MarketCategory.LINEAR),
        )
        quote_rates = self._quote_rates(instruments, tickers)
        policy = EligibilityPolicy(now_ms=cycle_time_ms)
        ticker_map = {ticker.symbol: ticker for ticker in tickers}
        eligible: list[Candidate] = []
        for instrument in instruments:
            ticker = ticker_map.get(instrument.symbol)
            if ticker is None:
                continue
            result = policy.evaluate(
                instrument,
                ticker,
                quote_rates.get(instrument.quote_coin),
            )
            if result.eligible:
                eligible.append(
                    Candidate(
                        instrument=instrument,
                        ticker=ticker,
                        turnover_usdt=result.turnover_usdt,
                        spread_bps=result.spread_bps,
                    )
                )

        pre_ranked = rank_candidates(eligible, limit=self.candidate_limit)
        enriched = await asyncio.gather(
            *(self._enrich(candidate) for candidate in pre_ranked)
        )
        candidates = rank_candidates(
            enriched,
            limit=self.candidate_limit,
        )
        output: list[CandidateEvaluation] = []
        for candidate in candidates:
            candles_15m, candles_4h = await self._candles(candidate)
            request = AgentRequest(
                run_id=self.run_id,
                cycle_id=cycle_id,
                cycle_time_ms=cycle_time_ms,
                instrument=candidate.instrument,
                ticker=candidate.ticker,
                candles_15m=tuple(candles_15m),
                candles_4h=tuple(candles_4h),
                portfolio=self.portfolio.snapshot(),
            )
            signals = await self.engine_gateway.evaluate(request)
            weights, sample_counts = self._engine_weights(
                signals,
                candidate,
                candles_4h,
            )
            health_reader = getattr(self.engine_gateway, "health", None)
            health = health_reader() if health_reader is not None else {}
            output.append(
                CandidateEvaluation(
                    cycle_id=cycle_id,
                    candidate=candidate,
                    signals=tuple(signals),
                    weights=weights,
                    sample_counts=sample_counts,
                    engine_health=health,
                    volatility_pct=self._volatility_pct(candles_15m),
                )
            )
        return tuple(output)

    async def run_cycle(
        self,
        cycle_time_ms: int,
        *,
        max_new_positions: int | None = None,
    ) -> CycleResult:
        self._candle_cache.clear()
        cycle_id = f"{self.run_id}:{cycle_time_ms}"
        with self.journal.cycle(self.run_id, cycle_id, cycle_time_ms) as journal:
            instruments, tickers = await self._load_universe()
            quote_rates = self._quote_rates(instruments, tickers)
            policy = EligibilityPolicy(now_ms=cycle_time_ms)
            ticker_map = {
                (ticker.category, ticker.symbol): ticker for ticker in tickers
            }

            eligible: list[Candidate] = []
            for instrument in instruments:
                ticker = ticker_map.get((instrument.category, instrument.symbol))
                if ticker is None:
                    continue
                result = policy.evaluate(
                    instrument,
                    ticker,
                    quote_rates.get(instrument.quote_coin),
                )
                if result.eligible:
                    eligible.append(
                        Candidate(
                            instrument=instrument,
                            ticker=ticker,
                            turnover_usdt=result.turnover_usdt,
                            spread_bps=result.spread_bps,
                        )
                    )

            pre_ranked = rank_candidates(
                eligible,
                limit=self.candidate_limit,
            )
            enriched = await asyncio.gather(
                *(self._enrich(candidate) for candidate in pre_ranked)
            )
            candidates = rank_candidates(enriched, limit=self.candidate_limit)

            signals_evaluated = 0
            risk_approved = 0
            orders_created = 0
            positions_opened = 0
            for candidate in candidates:
                if (
                    max_new_positions is not None
                    and positions_opened >= max_new_positions
                ):
                    break
                if self.portfolio.get(candidate.symbol) is not None:
                    continue
                candles_15m, candles_4h = await self._candles(candidate)
                request = AgentRequest(
                    run_id=self.run_id,
                    cycle_id=cycle_id,
                    cycle_time_ms=cycle_time_ms,
                    instrument=candidate.instrument,
                    ticker=candidate.ticker,
                    candles_15m=tuple(candles_15m),
                    candles_4h=tuple(candles_4h),
                    portfolio=self.portfolio.snapshot(),
                )
                signals = await self.engine_gateway.evaluate(request)
                signals_evaluated += len(signals)
                for signal in signals:
                    journal.signal(signal)
                if not signals:
                    continue
                weights, sample_counts = self._engine_weights(
                    signals,
                    candidate,
                    candles_4h,
                )
                selected = self.selector.select(
                    signals,
                    weights=weights,
                    sample_counts=sample_counts,
                ).to_signal()
                journal.ensemble(selected)
                if selected.side is Side.FLAT:
                    continue

                risk = self.risk_engine.evaluate(
                    RiskRequest(
                        symbol=candidate.symbol,
                        category=candidate.category,
                        side=selected.side,
                        price=candidate.ticker.last_price,
                        stop_distance_pct=Decimal(
                            str(selected.stop_distance_pct or 2)
                        ),
                        confidence=selected.confidence,
                        volatility_pct=self._volatility_pct(candles_15m),
                        spread_bps=candidate.spread_bps,
                        available_depth_usdt=max(
                            candidate.instrument.min_notional,
                            candidate.ticker.last_price
                            * candidate.ticker.volume_24h
                            * Decimal("0.01"),
                        ),
                        instrument_max_leverage=candidate.instrument.max_leverage,
                        portfolio=self.portfolio.snapshot(),
                        data_age_seconds=max(
                            0,
                            (cycle_time_ms - candidate.ticker.timestamp_ms) // 1000,
                        ),
                    )
                )
                journal.risk(
                    candidate.symbol,
                    candidate.category.value,
                    risk,
                    cycle_time_ms,
                )
                if not risk.approved:
                    continue
                risk_approved += 1

                order = self._order(
                    cycle_id,
                    cycle_time_ms,
                    candidate,
                    selected,
                    risk.quantity,
                    risk.leverage,
                )
                try:
                    fill = self.broker.execute(
                        order,
                        candidate.instrument,
                        bid=candidate.ticker.bid_price,
                        ask=candidate.ticker.ask_price,
                        available_quantity=candidate.ticker.volume_24h,
                        timestamp_ms=cycle_time_ms,
                    )
                except PaperOrderRejected as error:
                    journal.audit(
                        "paper_order_rejected",
                        {"symbol": candidate.symbol, "reason": str(error)},
                        cycle_time_ms,
                    )
                    continue
                journal.order(order)
                journal.fill(fill)
                orders_created += 1

                position = self._position(
                    fill.id,
                    cycle_time_ms,
                    selected,
                    fill.quantity,
                    fill.price,
                    risk.leverage,
                    risk.stop_price,
                    risk.target_price,
                )
                self.portfolio.add(position)
                journal.position(self.run_id, position, cycle_time_ms)
                positions_opened += 1

            journal.snapshot(self.run_id, self.portfolio.snapshot(), cycle_time_ms)
            journal.audit(
                "cycle_complete",
                {
                    "universe_count": len(eligible),
                    "candidate_count": len(candidates),
                    "signals_evaluated": signals_evaluated,
                    "risk_approved": risk_approved,
                    "orders_created": orders_created,
                    "positions_opened": positions_opened,
                },
                cycle_time_ms,
            )
            return CycleResult(
                run_id=self.run_id,
                cycle_id=cycle_id,
                universe_count=len(eligible),
                candidates=tuple(candidates),
                signals_evaluated=signals_evaluated,
                risk_approved=risk_approved,
                orders_created=orders_created,
                positions_opened=positions_opened,
            )

    async def _load_universe(
        self,
    ) -> tuple[list[Instrument], list[Ticker]]:
        spot_instruments, linear_instruments, spot_tickers, linear_tickers = (
            await asyncio.gather(
                self.market.list_instruments(MarketCategory.SPOT),
                self.market.list_instruments(MarketCategory.LINEAR),
                self.market.list_tickers(MarketCategory.SPOT),
                self.market.list_tickers(MarketCategory.LINEAR),
            )
        )
        return (
            [*spot_instruments, *linear_instruments],
            [*spot_tickers, *linear_tickers],
        )

    async def _candles(
        self,
        candidate: Candidate,
    ) -> tuple[list[Candle], list[Candle]]:
        key = (candidate.category, candidate.symbol)
        cached = self._candle_cache.get(key)
        if cached is not None:
            return cached
        async with self._candle_semaphore:
            candles = await asyncio.gather(
                self.market.get_klines(
                    candidate.category,
                    candidate.symbol,
                    15,
                    limit=200,
                ),
                self.market.get_klines(
                    candidate.category,
                    candidate.symbol,
                    240,
                    limit=200,
                ),
            )
        result = (candles[0], candles[1])
        self._candle_cache[key] = result
        return result

    async def _enrich(self, candidate: Candidate) -> Candidate:
        candles_15m, candles_4h = await self._candles(candidate)
        if len(candles_15m) < 2 or len(candles_4h) < 2:
            return candidate.model_copy(update={"data_quality_score": 0.0})
        volatility = min(1.0, float(self._volatility_pct(candles_15m)) / 10)
        short_trend = self._return_score(candles_15m)
        regime_trend = self._return_score(candles_4h)
        return candidate.model_copy(
            update={
                "volatility_score": volatility,
                "trend_score": (short_trend + regime_trend) / 2,
            }
        )

    @staticmethod
    def _quote_rates(
        instruments: list[Instrument],
        tickers: list[Ticker],
    ) -> dict[str, Decimal]:
        rates = {coin: Decimal("1") for coin in STABLECOINS}
        rates["USDT"] = Decimal("1")
        ticker_map = {
            (ticker.category, ticker.symbol): ticker for ticker in tickers
        }
        for instrument in instruments:
            if instrument.quote_coin != "USDT":
                continue
            ticker = ticker_map.get((instrument.category, instrument.symbol))
            if ticker is not None:
                rates[instrument.base_coin] = ticker.last_price
        return rates

    @staticmethod
    def _volatility_pct(candles: list[Candle]) -> Decimal:
        if not candles:
            return Decimal("0")
        ranges = [
            (candle.high - candle.low) / candle.close * Decimal("100")
            for candle in candles
        ]
        return sum(ranges, start=Decimal("0")) / Decimal(len(ranges))

    def _engine_weights(
        self,
        signals: list[AgentSignal],
        candidate: Candidate,
        candles_4h: list[Candle],
    ) -> tuple[dict[str, float] | None, dict[str, int] | None]:
        if self.weighting != "performance" or self.performance is None:
            return None, None
        liquidity_tier = (
            "high"
            if candidate.turnover_usdt >= Decimal("100000000")
            else "medium"
            if candidate.turnover_usdt >= Decimal("10000000")
            else "low"
        )
        regime = "range"
        if len(candles_4h) >= 2:
            move = abs(
                (candles_4h[-1].close - candles_4h[0].close)
                / candles_4h[0].close
            )
            if move >= Decimal("0.01"):
                regime = "trend"
        raw: dict[str, float] = {}
        sample_counts: dict[str, int] = {}
        for signal in signals:
            context = PerformanceContext(
                category=candidate.category,
                liquidity_tier=liquidity_tier,
                regime=regime,
                direction=(
                    signal.side if signal.side is not Side.FLAT else Side.LONG
                ),
            )
            raw[signal.agent_id] = self.performance.raw_weight_for(
                signal.agent_id,
                context,
            )
            sample_counts[signal.agent_id] = self.performance.sample_count(
                signal.agent_id,
                context,
            )
        total = sum(raw.values())
        weights = (
            {agent_id: value / total for agent_id, value in raw.items()}
            if total > 0
            else None
        )
        return weights, sample_counts

    @staticmethod
    def _return_score(candles: list[Candle]) -> float:
        if len(candles) < 2:
            return 0.0
        change = abs((candles[-1].close - candles[0].close) / candles[0].close)
        return min(1.0, float(change * Decimal("10")))

    def _order(
        self,
        cycle_id: str,
        timestamp_ms: int,
        candidate: Candidate,
        signal: AgentSignal,
        quantity: Decimal,
        leverage: Decimal,
    ) -> PaperOrder:
        idempotency_key = (
            f"{self.run_id}:{cycle_id}:{candidate.category.value}:"
            f"{candidate.symbol}:{signal.side.value}"
        )
        order_id = hashlib.sha256(idempotency_key.encode()).hexdigest()[:24]
        return PaperOrder(
            id=order_id,
            run_id=self.run_id,
            cycle_id=cycle_id,
            idempotency_key=idempotency_key,
            symbol=candidate.symbol,
            category=candidate.category,
            side=OrderSide.BUY if signal.side is Side.LONG else OrderSide.SELL,
            quantity=quantity,
            leverage=leverage,
            created_at_ms=timestamp_ms,
        )

    @staticmethod
    def _position(
        position_id: str,
        timestamp_ms: int,
        signal: AgentSignal,
        quantity: Decimal,
        price: Decimal,
        leverage: Decimal,
        stop_price: Decimal | None,
        target_price: Decimal | None,
    ) -> PaperPosition:
        liquidation_price = None
        if signal.category is MarketCategory.LINEAR:
            direction = Decimal("-1") if signal.side is Side.LONG else Decimal("1")
            liquidation_price = price * (
                Decimal("1") + direction * Decimal("0.9") / leverage
            )
        return PaperPosition(
            id=position_id,
            symbol=signal.symbol,
            category=signal.category,
            side=signal.side,
            quantity=quantity,
            entry_price=price,
            mark_price=price,
            leverage=leverage,
            stop_price=stop_price,
            target_price=target_price,
            trailing_stop_pct=Decimal("1.5"),
            liquidation_price=liquidation_price,
            opened_at_ms=timestamp_ms,
            selected_engine_ids=tuple(
                signal.diagnostics.get("selected_engine_ids", [signal.agent_id])
            ),
        )
