from decimal import Decimal

from tarsky.agents.gateway import MomentumFixtureGateway
from tarsky.domain.models import (
    AgentSignal,
    Candle,
    Instrument,
    MarketCategory,
    Side,
    Ticker,
)
from tarsky.paper.broker import PaperBroker
from tarsky.paper.portfolio import PaperPortfolio
from tarsky.risk.engine import RiskEngine, RiskLimits
from tarsky.services.trader import TraderService


class FakeBybit:
    def __init__(self, cycle_time_ms: int) -> None:
        self.cycle_time_ms = cycle_time_ms
        self.kline_calls = 0
        self.instruments = [
            Instrument(
                symbol="BTCUSDT" if index == 0 else f"C{index:02d}USDT",
                category=MarketCategory.LINEAR,
                base_coin="BTC" if index == 0 else f"C{index:02d}",
                quote_coin="USDT",
                settle_coin="USDT",
                contract_type="LinearPerpetual",
                launch_time_ms=1,
                tick_size=Decimal("0.1"),
                qty_step=Decimal("0.001"),
                min_notional=Decimal("5"),
                max_leverage=Decimal("20"),
            )
            for index in range(30)
        ]
        self.tickers = [
            Ticker(
                symbol=instrument.symbol,
                category=instrument.category,
                timestamp_ms=cycle_time_ms,
                last_price=Decimal("100"),
                bid_price=Decimal("99.9"),
                ask_price=Decimal("100.1"),
                turnover_24h=Decimal("100000000") - Decimal(index * 1000),
                volume_24h=Decimal("100000"),
            )
            for index, instrument in enumerate(self.instruments)
        ]

    async def list_instruments(self, category: MarketCategory):
        if category is MarketCategory.LINEAR:
            return self.instruments
        return []

    async def list_tickers(self, category: MarketCategory):
        if category is MarketCategory.LINEAR:
            return self.tickers
        return []

    async def get_klines(
        self,
        category: MarketCategory,
        symbol: str,
        interval_minutes: int,
        limit: int = 1000,
    ):
        del category, limit
        self.kline_calls += 1
        rising = symbol == "BTCUSDT"
        prior = Decimal("99") if rising else Decimal("101")
        latest = Decimal("100")
        return [
            Candle(
                start_ms=self.cycle_time_ms - interval_minutes * 120_000,
                interval_minutes=interval_minutes,
                open=prior,
                high=prior + Decimal("1"),
                low=prior - Decimal("1"),
                close=prior,
                volume=Decimal("1000"),
                turnover=Decimal("100000"),
            ),
            Candle(
                start_ms=self.cycle_time_ms - interval_minutes * 60_000,
                interval_minutes=interval_minutes,
                open=prior,
                high=max(prior, latest) + Decimal("1"),
                low=min(prior, latest) - Decimal("1"),
                close=latest,
                volume=Decimal("1000"),
                turnover=Decimal("100000"),
            ),
        ]


class AlwaysLongGateway:
    async def evaluate(self, request):
        return [
            AgentSignal(
                agent_id="always-long",
                symbol=request.instrument.symbol,
                category=request.instrument.category,
                side=Side.LONG,
                confidence=0.65,
                generated_at_ms=request.cycle_time_ms,
                stop_distance_pct=2,
                target_distance_pct=4,
            )
        ]


async def test_cycle_discovers_ranks_decides_and_opens_one_paper_position():
    cycle_time_ms = 40 * 86_400_000
    market = FakeBybit(cycle_time_ms)
    portfolio = PaperPortfolio(initial_cash=Decimal("10000"))
    service = TraderService(
        run_id="run-1",
        market=market,
        engine_gateway=MomentumFixtureGateway(),
        risk_engine=RiskEngine(RiskLimits()),
        broker=PaperBroker(),
        portfolio=portfolio,
    )

    result = await service.run_cycle(cycle_time_ms=cycle_time_ms)

    assert result.universe_count > 25
    assert len(result.candidates) == 25
    assert result.orders_created == 1
    assert result.positions_opened == 1
    assert portfolio.get("BTCUSDT") is not None
    assert market.kline_calls == 50


async def test_cycle_respects_requested_new_position_limit():
    cycle_time_ms = 40 * 86_400_000
    market = FakeBybit(cycle_time_ms)
    portfolio = PaperPortfolio(initial_cash=Decimal("10000"))
    service = TraderService(
        run_id="run-1",
        market=market,
        engine_gateway=AlwaysLongGateway(),
        risk_engine=RiskEngine(
            RiskLimits(max_position_notional=Decimal("1000"))
        ),
        broker=PaperBroker(),
        portfolio=portfolio,
        candidate_limit=10,
    )

    result = await service.run_cycle(
        cycle_time_ms=cycle_time_ms,
        max_new_positions=5,
    )

    assert result.orders_created == 5
    assert result.positions_opened == 5
    assert portfolio.snapshot().open_position_count == 5


async def test_candidate_evaluation_is_read_only_and_linear_only():
    cycle_time_ms = 40 * 86_400_000
    market = FakeBybit(cycle_time_ms)
    portfolio = PaperPortfolio(initial_cash=Decimal("10000"))
    service = TraderService(
        run_id="run-1",
        market=market,
        engine_gateway=AlwaysLongGateway(),
        risk_engine=RiskEngine(RiskLimits()),
        broker=PaperBroker(),
        portfolio=portfolio,
        candidate_limit=3,
    )

    evaluations = await service.evaluate_candidates(cycle_time_ms)

    assert len(evaluations) == 3
    assert all(
        evaluation.candidate.category is MarketCategory.LINEAR
        for evaluation in evaluations
    )
    assert all(len(evaluation.signals) == 1 for evaluation in evaluations)
    assert all(
        evaluation.volatility_pct > 0 for evaluation in evaluations
    )
    assert portfolio.snapshot().open_position_count == 0
