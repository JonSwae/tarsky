# Tarsky Core Paper Trader Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a locally runnable Tarsky backend that discovers Bybit mainnet markets, selects the top 25 candidates, applies central risk rules, and executes one autonomous paper portfolio.

**Architecture:** A Python package under `src/tarsky` owns domain contracts, Bybit public-data access, universe filtering, risk, paper execution, persistence, scheduling, and a FastAPI control plane. Agent selection is represented by a deterministic engine gateway in this phase so the complete market-to-paper-fill pipeline is testable before real agent workers are connected.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, httpx, websockets, APScheduler, SQLite, pytest, respx.

---

### Task 1: Bootstrap the Independent Python Project

**Files:**
- Create: `.gitignore`
- Create: `README.md`
- Create: `pyproject.toml`
- Create: `src/tarsky/__init__.py`
- Create: `tests/test_package.py`

- [ ] **Step 1: Write the failing package test**

```python
from tarsky import __version__


def test_package_version():
    assert __version__ == "0.1.0"
```

- [ ] **Step 2: Run the test and verify import failure**

Run: `python -m pytest tests/test_package.py -q`

Expected: FAIL with `ModuleNotFoundError: No module named 'tarsky'`.

- [ ] **Step 3: Add package metadata and dependencies**

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "tarsky"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
  "apscheduler>=3.10,<4",
  "fastapi>=0.115,<1",
  "httpx>=0.28,<1",
  "pydantic-settings>=2.7,<3",
  "sqlalchemy>=2.0,<3",
  "uvicorn[standard]>=0.34,<1",
  "websockets>=15,<16",
]

[project.optional-dependencies]
dev = [
  "pyyaml>=6,<7",
  "pytest>=8.3,<9",
  "pytest-asyncio>=0.25,<1",
  "respx>=0.22,<1",
]

[tool.hatch.build.targets.wheel]
packages = ["src/tarsky"]

[tool.pytest.ini_options]
pythonpath = ["src"]
testpaths = ["tests"]
asyncio_mode = "auto"
```

```python
__version__ = "0.1.0"
```

The `.gitignore` must contain:

```gitignore
.env
.pytest_cache/
.ruff_cache/
.venv/
__pycache__/
*.pyc
*.sqlite3
data/
web/node_modules/
web/.next/
```

- [ ] **Step 4: Install and run the package test**

Run: `python -m venv .venv`

Run: `.\.venv\Scripts\python.exe -m pip install -e ".[dev]"`

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_package.py -q`

Expected: `1 passed`.

- [ ] **Step 5: Commit**

```powershell
git add .gitignore README.md pyproject.toml src/tarsky/__init__.py tests/test_package.py
git commit -m "chore: bootstrap Tarsky backend"
```

### Task 2: Define Domain Contracts and Settings

**Files:**
- Create: `src/tarsky/config.py`
- Create: `src/tarsky/domain/__init__.py`
- Create: `src/tarsky/domain/models.py`
- Create: `tests/conftest.py`
- Create: `tests/domain/test_models.py`
- Create: `.env.example`

- [ ] **Step 1: Write failing domain validation tests**

```python
from decimal import Decimal

import pytest
from pydantic import ValidationError

from tarsky.domain.models import AgentSignal, Instrument, MarketCategory, Side


def test_instrument_rejects_non_positive_tick_size():
    with pytest.raises(ValidationError):
        Instrument(
            symbol="BTCUSDT",
            category=MarketCategory.LINEAR,
            base_coin="BTC",
            quote_coin="USDT",
            settle_coin="USDT",
            launch_time_ms=1,
            tick_size=Decimal("0"),
            qty_step=Decimal("0.001"),
            min_notional=Decimal("5"),
        )


def test_agent_signal_confidence_is_bounded():
    with pytest.raises(ValidationError):
        AgentSignal(
            agent_id="milk",
            symbol="BTCUSDT",
            category=MarketCategory.SPOT,
            side=Side.LONG,
            confidence=1.1,
            generated_at_ms=1,
        )
```

- [ ] **Step 2: Run tests and verify missing-model failure**

Run: `.\.venv\Scripts\python.exe -m pytest tests/domain/test_models.py -q`

Expected: FAIL importing `tarsky.domain.models`.

- [ ] **Step 3: Implement strict shared models**

Define string enums `MarketCategory(SPOT, LINEAR)`, `Side(LONG, SHORT, FLAT)`,
`OrderSide(BUY, SELL)`, `OrderType(MARKET, LIMIT)`, and `RunStatus(STOPPED,
STARTING, RUNNING, PAUSED, KILLED, ERROR)`.

Implement frozen Pydantic models:

```python
class Instrument(BaseModel):
    model_config = ConfigDict(frozen=True)
    symbol: str
    category: MarketCategory
    base_coin: str
    quote_coin: str
    settle_coin: str | None = None
    launch_time_ms: int
    tick_size: Decimal = Field(gt=0)
    qty_step: Decimal = Field(gt=0)
    min_notional: Decimal = Field(gt=0)
    max_leverage: Decimal = Field(default=Decimal("1"), ge=1)
    status: str = "Trading"
    is_pre_listing: bool = False
    special_treatment: bool = False


class Candle(BaseModel):
    model_config = ConfigDict(frozen=True)
    start_ms: int
    interval_minutes: int
    open: Decimal = Field(gt=0)
    high: Decimal = Field(gt=0)
    low: Decimal = Field(gt=0)
    close: Decimal = Field(gt=0)
    volume: Decimal = Field(ge=0)
    turnover: Decimal = Field(ge=0)
    confirmed: bool = True


class Ticker(BaseModel):
    model_config = ConfigDict(frozen=True)
    symbol: str
    category: MarketCategory
    timestamp_ms: int
    last_price: Decimal = Field(gt=0)
    bid_price: Decimal = Field(gt=0)
    ask_price: Decimal = Field(gt=0)
    turnover_24h: Decimal = Field(ge=0)
    volume_24h: Decimal = Field(ge=0)
    open_interest_value: Decimal = Field(default=Decimal("0"), ge=0)
    funding_rate: Decimal = Decimal("0")


class AgentSignal(BaseModel):
    model_config = ConfigDict(frozen=True)
    agent_id: str
    symbol: str
    category: MarketCategory
    side: Side
    confidence: float = Field(ge=0, le=1)
    generated_at_ms: int
    expected_return: float | None = None
    stop_distance_pct: float | None = Field(default=None, gt=0)
    target_distance_pct: float | None = Field(default=None, gt=0)
    abstain_reason: str | None = None
    diagnostics: dict[str, object] = Field(default_factory=dict)
```

Add `Candidate`, `PortfolioSnapshot`, `RiskDecision`, `PaperOrder`,
`PaperFill`, and `PaperPosition` using `Decimal` for money and quantity.

- [ ] **Step 4: Add shared test factories**

`tests/conftest.py` must provide fixture factories used throughout the plans:

```python
@pytest.fixture
def fixture_json():
    def load(relative: str) -> dict:
        return json.loads((Path(__file__).parent / "fixtures" / relative).read_text())
    return load


@pytest.fixture
def instrument_factory():
    def build(**overrides):
        values = {
            "symbol": "BTCUSDT",
            "category": MarketCategory.LINEAR,
            "base_coin": "BTC",
            "quote_coin": "USDT",
            "settle_coin": "USDT",
            "launch_time_ms": 1,
            "tick_size": Decimal("0.1"),
            "qty_step": Decimal("0.001"),
            "min_notional": Decimal("5"),
            "max_leverage": Decimal("100"),
        }
        values.update(overrides)
        return Instrument(**values)
    return build
```

Add matching factories for `Ticker`, `Candidate`, and `AgentSignal`. Each
factory must construct a valid minimal domain object and apply keyword
overrides. Component-specific factories are added in the task that defines
their component types.

- [ ] **Step 5: Implement settings**

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="TARSKY_")
    database_url: str = "sqlite:///./data/tarsky.sqlite3"
    bybit_rest_url: str = "https://api.bybit.com"
    paper_only: bool = True
    top_candidate_count: int = 25
    scan_interval_minutes: int = 15
    regime_interval_minutes: int = 240
    min_listing_age_days: int = 30
    min_spot_turnover_usdt: Decimal = Decimal("1000000")
    min_linear_turnover_usdt: Decimal = Decimal("5000000")
    max_spread_bps: Decimal = Decimal("40")

    @model_validator(mode="after")
    def enforce_paper_only(self):
        if not self.paper_only:
            raise ValueError("Tarsky v1 is paper-only")
        return self
```

- [ ] **Step 6: Run tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/domain/test_models.py -q`

Expected: all tests pass.

- [ ] **Step 7: Commit**

```powershell
git add .env.example src/tarsky/config.py src/tarsky/domain tests/domain
git commit -m "feat: define Tarsky domain contracts"
```

### Task 3: Build the Bybit Public REST Client

**Files:**
- Create: `src/tarsky/market/__init__.py`
- Create: `src/tarsky/market/bybit.py`
- Create: `tests/market/test_bybit.py`
- Create: `tests/fixtures/bybit/instruments_linear_page1.json`
- Create: `tests/fixtures/bybit/instruments_linear_page2.json`
- Create: `tests/fixtures/bybit/tickers_spot.json`
- Create: `tests/fixtures/bybit/klines_15m.json`

- [ ] **Step 1: Write failing pagination and parsing tests**

```python
import httpx
import respx

from tarsky.domain.models import MarketCategory
from tarsky.market.bybit import BybitPublicClient


@respx.mock
async def test_linear_instruments_follow_cursor(fixture_json):
    first = fixture_json("bybit/instruments_linear_page1.json")
    second = fixture_json("bybit/instruments_linear_page2.json")
    route = respx.get("https://api.bybit.com/v5/market/instruments-info")
    route.side_effect = [
        httpx.Response(200, json=first),
        httpx.Response(200, json=second),
    ]

    async with BybitPublicClient() as client:
        instruments = await client.list_instruments(MarketCategory.LINEAR)

    assert [item.symbol for item in instruments] == ["BTCUSDT", "ETHUSDT"]
    assert route.call_count == 2
```

Add tests that reverse Bybit's reverse-chronological kline response and reject
non-zero `retCode`.

- [ ] **Step 2: Run the tests and verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest tests/market/test_bybit.py -q`

Expected: FAIL importing `BybitPublicClient`.

- [ ] **Step 3: Implement the client**

```python
class BybitApiError(RuntimeError):
    pass


class BybitPublicClient:
    def __init__(self, base_url: str = "https://api.bybit.com", timeout: float = 10):
        self._client = httpx.AsyncClient(base_url=base_url, timeout=timeout)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self._client.aclose()

    async def _get(self, path: str, params: dict[str, object]) -> dict:
        response = await self._client.get(path, params=params)
        response.raise_for_status()
        payload = response.json()
        if payload.get("retCode") != 0:
            raise BybitApiError(f"{payload.get('retCode')}: {payload.get('retMsg')}")
        return payload
```

Implement:

```python
async def list_instruments(self, category: MarketCategory) -> list[Instrument]
async def list_tickers(self, category: MarketCategory) -> list[Ticker]
async def get_klines(
    self,
    category: MarketCategory,
    symbol: str,
    interval_minutes: int,
    limit: int = 1000,
) -> list[Candle]
```

Linear discovery must request `limit=1000` and continue with
`nextPageCursor`. Spot discovery makes one request because Bybit does not
paginate spot instruments.

- [ ] **Step 4: Run the tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/market/test_bybit.py -q`

Expected: all tests pass.

- [ ] **Step 5: Commit**

```powershell
git add src/tarsky/market tests/market tests/fixtures/bybit
git commit -m "feat: add Bybit public market client"
```

### Task 3A: Build Resilient Bybit Public WebSocket Streams

**Files:**
- Create: `src/tarsky/market/stream.py`
- Create: `tests/market/test_stream.py`

- [ ] **Step 1: Write failing snapshot, heartbeat, and reconnect tests**

```python
async def test_orderbook_snapshot_replaces_local_state(stream):
    await stream.handle(orderbook_message(update_id=10, bids=[["100", "2"]]))
    await stream.handle(orderbook_message(update_id=1, bids=[["99", "3"]]))
    assert stream.orderbook("BTCUSDT").best_bid == Decimal("99")


async def test_stream_sends_ping_every_twenty_seconds(fake_socket, stream):
    await stream.run_heartbeat(fake_socket, ticks=2)
    assert fake_socket.sent == [
        '{"op":"ping"}',
        '{"op":"ping"}',
    ]


async def test_disconnect_reconnects_with_bounded_backoff(stream, socket_factory):
    socket_factory.fail_once(ConnectionError("closed"))
    await stream.run_until_ready()
    assert socket_factory.connect_count == 2
```

- [ ] **Step 2: Implement stream manager**

Create separate spot and linear connection pools. Batch spot subscription
requests to no more than 10 arguments, keep each connection's argument string
below Bybit's documented limit, send a ping every 20 seconds, and resubscribe
after reconnect.

Handle:

- `tickers.{symbol}`
- `kline.15.{symbol}`
- `kline.240.{symbol}`
- `orderbook.1.{symbol}`

Only kline messages with `confirm=true` may publish a closed-candle event.
Order-book snapshots replace local state; delta handling follows Bybit update
semantics.

- [ ] **Step 3: Run tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/market/test_stream.py -q`

Expected: all tests pass.

- [ ] **Step 4: Commit**

```powershell
git add src/tarsky/market/stream.py tests/market/test_stream.py
git commit -m "feat: stream resilient Bybit market data"
```

### Task 4: Implement Eligibility Filters and Top-25 Ranking

**Files:**
- Create: `src/tarsky/market/universe.py`
- Create: `src/tarsky/market/ranking.py`
- Create: `tests/market/test_universe.py`
- Create: `tests/market/test_ranking.py`

- [ ] **Step 1: Write failing eligibility tests**

```python
from decimal import Decimal

from tarsky.market.universe import EligibilityPolicy


def test_rejects_new_or_wide_spread_market(instrument_factory, ticker_factory):
    policy = EligibilityPolicy(now_ms=40 * 86_400_000)
    new_market = instrument_factory(launch_time_ms=20 * 86_400_000)
    wide = ticker_factory(bid_price=Decimal("99"), ask_price=Decimal("101"))

    result = policy.evaluate(new_market, wide, quote_to_usdt=Decimal("1"))

    assert not result.eligible
    assert "listing_age" in result.reasons
    assert "spread" in result.reasons
```

- [ ] **Step 2: Write failing deterministic ranking test**

```python
def test_ranker_returns_at_most_25_and_is_deterministic(candidate_factory):
    candidates = [candidate_factory(symbol=f"C{i}USDT", pre_score=i) for i in range(40)]
    first = rank_candidates(candidates, limit=25)
    second = rank_candidates(list(reversed(candidates)), limit=25)
    assert [item.symbol for item in first] == [item.symbol for item in second]
    assert len(first) == 25
```

- [ ] **Step 3: Implement policy and ranker**

`EligibilityPolicy.evaluate()` returns `EligibilityResult(eligible, reasons,
spread_bps, turnover_usdt)`. It must check status, pre-listing, special
treatment, listing age, quote conversion, turnover, crossed quotes, and spread.

`rank_candidates()` computes:

```python
score = (
    0.35 * liquidity_score
    + 0.20 * spread_score
    + 0.20 * volatility_opportunity_score
    + 0.15 * trend_strength_score
    + 0.10 * data_quality_score
)
```

Sort by `(-score, category.value, symbol)` for deterministic ties.

- [ ] **Step 4: Run tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/market/test_universe.py tests/market/test_ranking.py -q`

Expected: all tests pass.

- [ ] **Step 5: Commit**

```powershell
git add src/tarsky/market/universe.py src/tarsky/market/ranking.py tests/market
git commit -m "feat: filter and rank Bybit markets"
```

### Task 5: Implement the Central Risk Engine

**Files:**
- Create: `src/tarsky/risk/__init__.py`
- Create: `src/tarsky/risk/engine.py`
- Modify: `tests/conftest.py`
- Create: `tests/risk/test_engine.py`

- [ ] **Step 1: Write failing risk tests**

```python
from decimal import Decimal

from tarsky.risk.engine import RiskEngine, RiskLimits


def test_daily_loss_blocks_entry_but_allows_reduce_only(risk_request_factory):
    engine = RiskEngine(RiskLimits(max_daily_loss_pct=Decimal("3")))
    blocked = engine.evaluate(
        risk_request_factory(daily_pnl=Decimal("-31"), equity=Decimal("1000"))
    )
    closing = engine.evaluate(
        risk_request_factory(
            daily_pnl=Decimal("-31"),
            equity=Decimal("1000"),
            reduce_only=True,
        )
    )
    assert not blocked.approved
    assert "daily_loss_limit" in blocked.reasons
    assert closing.approved


def test_adaptive_leverage_never_exceeds_user_or_instrument_cap(risk_request_factory):
    engine = RiskEngine(RiskLimits(max_leverage=Decimal("8")))
    decision = engine.evaluate(
        risk_request_factory(instrument_max_leverage=Decimal("5"), confidence=0.99)
    )
    assert decision.leverage <= Decimal("5")
```

- [ ] **Step 2: Run tests and verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest tests/risk/test_engine.py -q`

Expected: FAIL importing the risk engine.

- [ ] **Step 3: Implement deterministic gates and sizing**

Create `RiskLimits` and `RiskRequest`. `RiskEngine.evaluate()` must:

1. Allow reduce-only exits through entry-only limits.
2. Block kill switch, stopped run, stale data, daily loss, drawdown, spread,
   low depth, correlated exposure, max positions, and invalid stop distance.
3. Compute risk budget as `equity * per_trade_risk_pct`.
4. Compute quantity from risk budget divided by stop distance.
5. Cap notional by fixed amount or remaining portfolio budget.
6. Choose leverage from confidence and volatility, bounded by user and
   instrument maximums.
7. Require the configured liquidation buffer for perpetuals.

Use:

```python
raw_leverage = Decimal("1") + Decimal(str(confidence)) * Decimal("4")
volatility_penalty = max(Decimal("0.25"), Decimal("1") - volatility_pct * 4)
adaptive = raw_leverage * volatility_penalty
leverage = min(adaptive, limits.max_leverage, instrument_max_leverage)
```

- [ ] **Step 4: Add the risk request factory**

Extend `tests/conftest.py` with `risk_request_factory`, constructing a valid
`RiskRequest` with fresh data, available budget, one allowed position slot, a
valid stop distance, and keyword overrides.

- [ ] **Step 5: Run tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/risk/test_engine.py -q`

Expected: all tests pass.

- [ ] **Step 6: Commit**

```powershell
git add src/tarsky/risk tests/risk
git commit -m "feat: add central portfolio risk engine"
```

### Task 6: Implement the Mainnet-Data Paper Broker

**Files:**
- Create: `src/tarsky/paper/__init__.py`
- Create: `src/tarsky/paper/broker.py`
- Create: `src/tarsky/paper/portfolio.py`
- Modify: `tests/conftest.py`
- Create: `tests/paper/test_broker.py`
- Create: `tests/paper/test_portfolio.py`

- [ ] **Step 1: Write failing fill tests**

```python
from decimal import Decimal


def test_market_buy_crosses_ask_and_charges_slippage(paper_broker, order_factory):
    fill = paper_broker.fill_market(
        order_factory(side="buy", quantity=Decimal("2")),
        bid=Decimal("99"),
        ask=Decimal("100"),
        available_ask_quantity=Decimal("10"),
    )
    assert fill.price > Decimal("100")
    assert fill.quantity == Decimal("2")
    assert fill.fee > 0


def test_fill_is_idempotent(paper_broker, order_factory):
    order = order_factory(idempotency_key="same")
    first = paper_broker.execute(order)
    second = paper_broker.execute(order)
    assert first.id == second.id
```

- [ ] **Step 2: Write failing funding and liquidation tests**

```python
def test_linear_position_applies_funding_and_liquidates(portfolio, position_factory):
    position = position_factory(leverage=Decimal("10"), side="long")
    portfolio.add(position)
    portfolio.apply_funding("BTCUSDT", Decimal("0.001"))
    event = portfolio.mark("BTCUSDT", Decimal("89"))
    assert event.liquidated
    assert portfolio.get("BTCUSDT") is None
```

- [ ] **Step 3: Implement broker and portfolio**

The broker must round price and quantity to instrument steps, reject orders
below minimum notional, estimate slippage from participation, persist one fill
per idempotency key, and distinguish maker/taker fees.

Use:

```python
slippage_bps = min(
    settings.max_simulated_slippage_bps,
    settings.base_slippage_bps
    + settings.impact_bps_per_10pct * participation_rate / Decimal("0.10"),
)
```

The portfolio must support spot long positions and linear long/short positions,
funding, mark-to-market, realized PnL, hard stop, target, trailing stop, and
liquidation.

- [ ] **Step 4: Add paper component fixtures**

Extend `tests/conftest.py` with `paper_broker`, `order_factory`, `portfolio`,
and `position_factory`. Use an in-memory fill repository so idempotency is
tested without sharing state between tests.

- [ ] **Step 5: Run tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/paper -q`

Expected: all tests pass.

- [ ] **Step 6: Commit**

```powershell
git add src/tarsky/paper tests/paper
git commit -m "feat: add realistic paper broker"
```

### Task 6A: Monitor and Exit Positions Between Scan Cycles

**Files:**
- Create: `src/tarsky/services/position_monitor.py`
- Create: `tests/services/test_position_monitor.py`

- [ ] **Step 1: Write failing exit tests**

```python
async def test_monitor_closes_position_at_hard_stop(monitor, position_factory):
    monitor.portfolio.add(position_factory(stop_price=Decimal("95")))
    result = await monitor.on_price("BTCUSDT", Decimal("94.9"), timestamp_ms=1000)
    assert result.closed
    assert result.reason == "stop_loss"


async def test_stale_stream_blocks_entries_without_abandoning_positions(monitor):
    monitor.on_stream_stale("linear")
    assert monitor.entry_gate.blocked
    assert monitor.running
```

- [ ] **Step 2: Implement independent monitor**

The monitor consumes ticker/order-book events continuously and evaluates hard
stop, target, trailing stop, liquidation, funding, instrument-status, and
emergency-stop exits. It persists marks at a bounded cadence and submits
reduce-only paper orders through the same idempotent broker.

Market-data staleness must block entries immediately. Existing positions remain
under the last-known stop policy and cause a critical risk event if fresh marks
do not return within the configured timeout.

- [ ] **Step 3: Run tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/services/test_position_monitor.py -q`

Expected: all tests pass.

- [ ] **Step 4: Commit**

```powershell
git add src/tarsky/services/position_monitor.py tests/services/test_position_monitor.py
git commit -m "feat: monitor and exit paper positions"
```

### Task 7: Add Persistence and Active-Run Leasing

**Files:**
- Create: `src/tarsky/persistence/__init__.py`
- Create: `src/tarsky/persistence/database.py`
- Create: `src/tarsky/persistence/tables.py`
- Create: `src/tarsky/persistence/repositories.py`
- Create: `tests/persistence/test_repositories.py`

- [ ] **Step 1: Write failing repository tests**

```python
def test_only_one_run_can_hold_active_lease(run_repository):
    first = run_repository.start(config={"paper": True})
    with pytest.raises(ActiveRunExists):
        run_repository.start(config={"paper": True})
    run_repository.stop(first.id, "manual")
    second = run_repository.start(config={"paper": True})
    assert second.id != first.id


def test_agent_signals_are_append_only(signal_repository, signal_factory):
    saved = signal_repository.append(signal_factory())
    with pytest.raises(AppendOnlyViolation):
        signal_repository.update(saved.id, {"confidence": 0})
```

- [ ] **Step 2: Implement tables**

Create SQLAlchemy tables for `runs`, `scan_cycles`, `instruments`,
`agent_signals`, `ensemble_decisions`, `risk_decisions`, `paper_orders`,
`paper_fills`, `paper_positions`, `portfolio_snapshots`, `risk_events`, and
`audit_logs`.

Use a partial uniqueness strategy supported by both SQLite and PostgreSQL by
maintaining a singleton `active_run_lease` row with optimistic versioning.

- [ ] **Step 3: Implement repositories and transaction boundaries**

Repositories must expose typed methods and commit only at service boundaries.
Paper order insertion must enforce a unique idempotency key.

- [ ] **Step 4: Run tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/persistence -q`

Expected: all tests pass.

- [ ] **Step 5: Commit**

```powershell
git add src/tarsky/persistence tests/persistence
git commit -m "feat: persist runs decisions and paper state"
```

### Task 8: Build One Complete Autonomous Scan Cycle

**Files:**
- Create: `src/tarsky/agents/__init__.py`
- Create: `src/tarsky/agents/gateway.py`
- Create: `src/tarsky/services/__init__.py`
- Create: `src/tarsky/services/scanner.py`
- Create: `src/tarsky/services/trader.py`
- Modify: `tests/conftest.py`
- Create: `tests/services/test_trader_cycle.py`

- [ ] **Step 1: Write the failing end-to-end service test**

```python
async def test_cycle_discovers_ranks_decides_and_opens_one_paper_position(
    fake_bybit,
    fake_engine_gateway,
    service_factory,
):
    service = service_factory(fake_bybit, fake_engine_gateway)
    result = await service.run_cycle(cycle_time_ms=1_800_000)
    assert result.universe_count > 25
    assert len(result.candidates) == 25
    assert result.orders_created == 1
    assert result.positions_opened == 1
```

- [ ] **Step 2: Implement a temporary deterministic engine gateway**

```python
class EngineGateway(Protocol):
    async def evaluate(self, request: AgentRequest) -> list[AgentSignal]: ...


class MomentumFixtureGateway:
    async def evaluate(self, request: AgentRequest) -> list[AgentSignal]:
        close_15m = request.candles_15m[-1].close
        prior_15m = request.candles_15m[-2].close
        close_4h = request.candles_4h[-1].close
        prior_4h = request.candles_4h[-2].close
        aligned = close_15m > prior_15m and close_4h > prior_4h
        return [
            AgentSignal(
                agent_id="fixture",
                symbol=request.instrument.symbol,
                category=request.instrument.category,
                side=Side.LONG if aligned else Side.FLAT,
                confidence=0.65 if aligned else 0.2,
                generated_at_ms=request.cycle_time_ms,
            )
        ]
```

- [ ] **Step 3: Add service request fixtures**

Extend `tests/conftest.py` with `request_factory`, `fake_bybit`,
`fake_engine_gateway`, and `service_factory`. The fake Bybit client must expose
more than 25 eligible markets and deterministic candles with exactly one
aligned long setup.

- [ ] **Step 4: Implement scan orchestration**

`TraderService.run_cycle()` must:

1. Refresh instruments and tickers.
2. Apply eligibility.
3. Load 15-minute and 4-hour candles only for the pre-ranked set.
4. Rank the final top 25.
5. Request engine signals with deadlines.
6. Pass decisions through risk.
7. Select spot or linear.
8. Submit idempotent paper orders.
9. Persist all results and audit events.

- [ ] **Step 5: Run the integration test**

Run: `.\.venv\Scripts\python.exe -m pytest tests/services/test_trader_cycle.py -q`

Expected: all tests pass.

- [ ] **Step 6: Commit**

```powershell
git add src/tarsky/agents src/tarsky/services tests/services
git commit -m "feat: run autonomous paper trading cycles"
```

### Task 9: Add Scheduler and FastAPI Control Plane

**Files:**
- Create: `src/tarsky/api.py`
- Create: `src/tarsky/scheduler.py`
- Create: `src/tarsky/main.py`
- Create: `tests/api/test_runs.py`
- Create: `tests/api/test_health.py`

- [ ] **Step 1: Write failing API tests**

```python
def test_start_run_returns_paper_mode(client):
    response = client.post(
        "/api/runs/start",
        json={
            "budget_mode": "portfolio",
            "amount": "10000",
            "max_leverage": "5",
            "daily_loss_pct": "3",
        },
    )
    assert response.status_code == 201
    assert response.json()["execution_mode"] == "paper"


def test_second_active_run_is_rejected(client):
    payload = {"budget_mode": "portfolio", "amount": "10000", "max_leverage": "5"}
    assert client.post("/api/runs/start", json=payload).status_code == 201
    assert client.post("/api/runs/start", json=payload).status_code == 409
```

- [ ] **Step 2: Implement endpoints**

Create:

- `GET /api/health`
- `GET /api/preflight`
- `POST /api/runs/start`
- `POST /api/runs/stop`
- `POST /api/runs/emergency-stop`
- `GET /api/runs/active`
- `GET /api/dashboard`
- `POST /api/cycles/run-once`

The start endpoint must reject any payload containing `api_key`, `api_secret`,
or `live`.

- [ ] **Step 3: Implement scheduler**

Use APScheduler with a cron trigger on minute `0,15,30,45`. Before work, verify
the active lease and the latest Bybit server time. Generate a deterministic
cycle id from run id and candle close time.

- [ ] **Step 4: Run API tests and full suite**

Run: `.\.venv\Scripts\python.exe -m pytest -q`

Expected: all tests pass.

- [ ] **Step 5: Smoke-run the API**

Run: `.\.venv\Scripts\python.exe -m uvicorn tarsky.main:app --host 127.0.0.1 --port 8800`

Run in a second terminal:

```powershell
Invoke-RestMethod http://127.0.0.1:8800/api/health
```

Expected: JSON with `status: "ok"` and `execution_mode: "paper"`.

- [ ] **Step 6: Commit**

```powershell
git add src/tarsky/api.py src/tarsky/scheduler.py src/tarsky/main.py tests/api
git commit -m "feat: expose Tarsky paper trader API"
```

### Task 10: Verify Mainnet Public Data Without Trading Credentials

**Files:**
- Create: `scripts/smoke_mainnet.py`
- Create: `tests/security/test_paper_only.py`
- Modify: `README.md`

- [ ] **Step 1: Write paper-only security tests**

```python
def test_source_contains_no_private_bybit_order_endpoint():
    source = Path("src").read_text() if Path("src").is_file() else "\n".join(
        path.read_text(encoding="utf-8")
        for path in Path("src").rglob("*.py")
    )
    assert "/v5/order/create" not in source
    assert "api_secret" not in source.lower()


def test_existing_agent_sources_are_outside_tarsky_git_index():
    tracked = subprocess.check_output(["git", "ls-files"], text=True).splitlines()
    assert all(not path.startswith("../") for path in tracked)
```

- [ ] **Step 2: Implement the smoke script**

The script must fetch spot and linear instruments and tickers, report counts,
run eligibility, and print the top 25 without starting a run or creating an
order.

- [ ] **Step 3: Run verification**

Run: `.\.venv\Scripts\python.exe -m pytest -q`

Run: `.\.venv\Scripts\python.exe scripts/smoke_mainnet.py`

Expected: tests pass and the script reports non-zero spot/linear counts plus no
more than 25 ranked candidates.

- [ ] **Step 4: Commit**

```powershell
git add README.md scripts/smoke_mainnet.py tests/security/test_paper_only.py
git commit -m "test: verify Bybit mainnet paper pipeline"
```
