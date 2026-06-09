# Tarsky Automated Trading Platform Design

## Summary

Tarsky is a fully automated paper-trading platform that uses Bybit mainnet
market data and dynamically chooses the strongest available trading agent for
each market and decision cycle.

Tarsky is the trader. Milk, Krieg, Blitz, Original TARS, and Learning TARS are
selectable runtime engines. Tarsky can activate one engine, switch engines on a
later cycle, or combine several engines into an ensemble. Tarsky discovers
markets, filters candidates, selects an engine or ensemble, applies portfolio
risk rules, chooses spot or perpetual execution, manages positions, and records
every decision.

Version 1 is paper-only. It must not accept Bybit API trading credentials, call
private order endpoints, or contain a hidden live-trading switch.

## Confirmed Product Decisions

- Exchange: Bybit.
- Data environment: Bybit mainnet public market data.
- Execution environment: internal paper broker only.
- Markets: eligible Bybit spot pairs and USDT perpetual contracts.
- Universe: automatically discover every eligible market.
- Candidate funnel: run expensive agents only on the top 25 candidates per
  cycle.
- Timeframes: 15-minute decisions with 4-hour trend and regime confirmation.
- Schedule: evaluate after each confirmed 15-minute candle close.
- Portfolio count: one active trading configuration at a time.
- Position budget: support total-portfolio and fixed-amount-per-trade modes.
- Leverage: adaptive, bounded by a user-defined maximum.
- Market choice: Tarsky autonomously chooses spot or perpetual execution.
- Position management: central stop-loss, take-profit, trailing-stop, and
  agent-reversal exits.
- Daily loss behavior: configurable, with manual restart as the default.
- Agent selection: performance-weighted by default, with equal weighting
  available.
- Existing agent source protection: Tarsky must not rewrite or patch their
  source code or repositories. It invokes them as real runtime engines through
  Tarsky-owned adapters.
- Deployment: local development first, followed by a cloud-ready 24/7 runtime.

## Goals

- Start one autonomous paper portfolio from a dashboard.
- Discover and understand the current Bybit spot and USDT perpetual universe.
- Filter unsafe, illiquid, stale, and newly listed markets before model work.
- Evaluate the top 25 candidates with currently enabled agent engines.
- Select the best agent or weighted ensemble separately for every pair and
  cycle.
- Abstain when data, agent confidence, consensus, or risk quality is weak.
- Simulate realistic fills, fees, slippage, funding, leverage, liquidation,
  and position exits against mainnet market data.
- Preserve an auditable trail from raw market snapshot to final portfolio
  action.
- Add future agents through a Tarsky-owned adapter and manifest without
  modifying the agent.
- Run locally and retain a direct path to a 24/7 cloud deployment.

## Non-Goals

- No live orders in version 1.
- No Bybit private API keys or account connection in version 1.
- No modification of Milk, Krieg, Blitz, TARS, Taurus, Sandy, or other agent
  projects.
- No promise that an agent or ensemble is profitable.
- No requirement to run every expensive agent on every Bybit market.
- No options, inverse futures, USDC perpetuals, lending, margin borrowing, or
  copy trading in version 1.
- No simultaneous independent portfolios in version 1.

## System Architecture

```mermaid
flowchart LR
    UI["Tarsky Dashboard"] --> API["FastAPI Control Plane"]
    API --> Scheduler["15m Scheduler"]
    Scheduler --> Discovery["Bybit Market Discovery"]
    Discovery --> Funnel["Eligibility + Top-25 Funnel"]
    Funnel --> Data["15m / 4h Market Data Cache"]
    Data --> Router["Agent Router"]
    Router --> Milk["Milk Adapter Worker"]
    Router --> Krieg["Krieg Adapter Worker"]
    Router --> Blitz["Blitz Adapter Worker"]
    Router --> TarsOriginal["Original TARS Adapter Worker"]
    Router --> TarsLearning["Learning TARS Adapter Worker"]
    Milk --> Selector["Agent Selector / Ensemble"]
    Krieg --> Selector
    Blitz --> Selector
    TarsOriginal --> Selector
    TarsLearning --> Selector
    Selector --> Risk["Central Risk Engine"]
    Risk --> Broker["Mainnet-Data Paper Broker"]
    Broker --> Portfolio["Portfolio + Position Manager"]
    Portfolio --> Risk
    API --> Store["PostgreSQL / SQLite"]
    Scheduler --> Store
    Broker --> Store
```

Tarsky is a modular control plane. Agent computations run in isolated worker
processes so one slow model or runtime failure cannot stop market monitoring,
risk management, or the other agents.

## Technology Direction

- Backend: Python and FastAPI.
- Local database: SQLite for a zero-setup development path.
- Cloud database: PostgreSQL through the same repository interfaces.
- Scheduling: a persistent scheduler with a single active-run lease.
- Agent execution: isolated subprocess workers with strict request deadlines.
- Milk bridge: a Node worker that imports Milk's existing `ta.js` without
  changing Milk's source.
- UI: Next.js dashboard using the existing workspace's general frontend
  conventions without modifying the existing root application.
- Market connectivity: Bybit V5 public REST and WebSocket APIs.
- Packaging: Docker Compose for local parity and a cloud worker/web split.

The first implementation should remain a modular monolith. Separate network
microservices are unnecessary until measured load requires them.

## Bybit Market Data Design

### Instrument Discovery

At startup and periodically thereafter, Tarsky queries Bybit V5 instruments for
`spot` and `linear`.

The linear response must be paginated. Bybit documents that more than 500
linear symbols exist and requires `cursor` pagination to retrieve the full
set.

An instrument is structurally eligible when:

- Its status is `Trading`.
- It is not a pre-listing or auction-stage contract.
- A linear instrument is a USDT-settled perpetual.
- A spot instrument has a reliable conversion path from its quote asset to
  USDT for portfolio accounting.
- Its instrument metadata provides valid tick size, quantity step, and minimum
  order amount or notional.

Instrument specifications are refreshed because Bybit documents that some
quantity limits can change over time.

### Broad Universe Snapshot

Tarsky fetches category-wide ticker snapshots for spot and linear markets.
These snapshots provide last price, best bid and ask, 24-hour volume and
turnover, and derivative fields such as open interest and funding.

The broad snapshot is inexpensive and is used to rank the entire eligible
universe before historical candles or agent inference are requested.

### Eligibility Filters

Initial safety defaults are configurable but fail closed:

- Minimum listing age: 30 days.
- Minimum 24-hour USDT-equivalent turnover:
  - Spot: 1,000,000 USDT.
  - USDT perpetual: 5,000,000 USDT.
- Maximum top-of-book spread: 40 basis points.
- Exclude pre-listing, special-treatment, halted, or incomplete instruments.
- Exclude markets without enough closed candles for both timeframes.
- Exclude invalid, crossed, zero, or stale quotes.
- Exclude markets with extreme one-cycle volatility or data gaps.
- Exclude stablecoin-to-stablecoin markets by default.

These filters protect the candidate funnel. Passing a filter never guarantees
that a trade is safe.

### Top-25 Candidate Funnel

Eligible markets receive a cheap pre-score using:

- Liquidity and turnover.
- Bid-ask spread.
- 15-minute realized volatility.
- 4-hour trend strength.
- Momentum and reversal opportunity.
- Open interest and funding quality for perpetuals.
- Market-data completeness and freshness.

The highest-ranked 25 unique opportunities proceed to agent evaluation. Spot
and perpetual variants of the same base asset may both remain candidates, but
Tarsky later chooses at most one opening instrument for that directional idea.

### Candle and Streaming Data

For top candidates, Tarsky loads closed 15-minute and 240-minute candles from
the Bybit Kline endpoint and caches them by category, symbol, and interval.
Open candles may be displayed but must not produce a decision.

WebSockets monitor active candidates and open paper positions:

- Ticker streams for price, spread, funding, and open interest changes.
- Confirmed 15-minute and 4-hour kline updates.
- Level-1 or bounded-depth order books for fill and slippage estimates.

Connections use heartbeat, reconnect, backoff, snapshot reset, and staleness
checks. Spot subscriptions must be batched because Bybit limits the number of
arguments in an individual spot subscription request.

## Normalized Agent Contract

Every adapter implements the following conceptual interface:

```text
describe() -> AgentDescriptor
health() -> AgentHealth
evaluate(AgentRequest) -> AgentSignal
```

`AgentRequest` contains:

- Run and cycle identifiers.
- Instrument and market type.
- Closed 15-minute candles.
- Closed 4-hour candles.
- Current ticker, spread, order-book, funding, and open-interest context.
- Current paper portfolio and existing position context.
- Decision deadline.
- Deterministic seed where the underlying engine supports one.

`AgentSignal` contains:

- Agent name and version fingerprint.
- `long`, `short`, or `flat`.
- Confidence normalized to `0.0` through `1.0`.
- Expected return and forecast horizon when available.
- Suggested invalidation, stop, target, and holding period when available.
- Data and model freshness.
- Diagnostics and human-readable reasons.
- Runtime duration.
- `abstain` status and reason.

Adapters may translate an agent's native output but may not fabricate fields.
Missing values remain explicitly missing.

## Selectable Agent Engine Adapters

Every listed agent is an executable engine, not a passive reference. An engine
can be enabled or disabled while a run is active, with the change taking effect
at the next safe cycle boundary. Tarsky may choose a different engine for each
pair and each cycle. Source-code ownership remains with the existing project;
all integration and normalization code belongs to Tarsky.

### Milk

- Runs in a persistent Node worker.
- Dynamically imports Milk's existing TA engine from its configured path.
- Calls the existing trained forecast logic with normalized candle arrays.
- Converts score, probability, validation quality, projection bands, and
  indicators into an `AgentSignal`.
- Does not write to the Milk directory.

### Krieg

- Runs in a persistent Python worker with Kronos loaded once.
- Imports and executes Krieg with its Kronos dependency without modifying
  Krieg's source.
- Converts Tarsky candles into Krieg's native candle/frame structures.
- Applies a strict inference deadline and may abstain when the worker is
  overloaded or model history is insufficient.
- Never launches a separate full backtest during a trading cycle.

### Blitz

- Runs in a persistent Python worker.
- Imports and executes Blitz's data classes and signal components without
  modifying Blitz's source.
- Constructs dynamic asset metadata for arbitrary eligible Bybit symbols.
- Uses Tarsky-provided candles instead of invoking Blitz's own network fetch
  loop.
- Converts the resulting forecast or intent into an `AgentSignal`; Blitz never
  executes the paper order itself.

### Original TARS

- Runs through a Tarsky-owned worker that invokes the existing TARS analysis
  path with learning disabled.
- Uses bounded market context supplied by Tarsky where the current TARS
  interface permits it.
- Abstains on timeout, dependency failure, unsupported market, or missing
  provider capability.

### Learning TARS

- Uses the same adapter boundary with the existing learning mode enabled.
- Learning outcomes generated while TARS is used as an engine are written to a
  Tarsky-owned runtime state area. The existing TARS source remains unchanged,
  while Learning TARS still operates as a distinct selectable engine.

### Future Agents

A future agent is added by creating:

- An adapter implementation.
- An agent manifest.
- Contract tests.
- A version fingerprint.
- Capability declarations for timeframes, market types, latency, and required
  dependencies.

The existing agent's source remains untouched.

## Agent Selection and Ensemble Logic

Tarsky chooses agents separately for every candidate and cycle.

### Performance Context

Agent performance is tracked by:

- Agent version.
- Spot or perpetual market type.
- Base-asset liquidity tier.
- 4-hour regime: trending up, trending down, ranging, or high volatility.
- Direction: long or short.

Resolved paper signals update:

- Net return after simulated fees, slippage, and funding.
- Directional accuracy.
- Profit factor.
- Maximum adverse excursion.
- Drawdown contribution.
- Confidence calibration.
- Runtime reliability and timeout rate.

### Default Performance Weight

The default score combines:

- 30% risk-adjusted net return.
- 20% drawdown control.
- 20% directional accuracy.
- 15% confidence calibration.
- 10% runtime reliability and freshness.
- 5% sample depth.

Metrics use bounded windows and shrink toward a neutral global prior when the
sample is small. No agent receives full performance weight before at least 30
resolved, comparable paper signals.

### Selection Rules

- If one qualified agent exceeds the next agent by a configurable dominance
  margin and has enough evidence, Tarsky may select it alone.
- Otherwise, Tarsky creates a performance-weighted ensemble of qualified
  agents.
- Equal weighting remains an available mode and is the cold-start fallback.
- A trade requires a configurable weighted directional consensus, default
  60%, and a minimum combined confidence.
- Opposing votes reduce confidence; missing or abstaining agents do not count
  as supporting votes.
- If evidence is weak, stale, contradictory, or below threshold, the result is
  `flat` and no order is created.

## Spot Versus Perpetual Selection

After direction selection, Tarsky chooses an instrument:

- A short signal requires a USDT perpetual.
- A long signal may use spot or a USDT perpetual.
- Spot is preferred when funding, leverage need, liquidation risk, and spread
  make the perpetual unattractive.
- A perpetual is preferred when capital efficiency materially improves the
  risk-adjusted setup and all leverage and liquidation gates pass.
- Tarsky must not open both spot and perpetual positions for the same
  directional idea unless a future hedging design explicitly permits it.

## Central Risk Engine

Agents recommend direction. They never control final size, leverage, or
execution.

The central risk engine applies:

- Global kill switch and run status.
- Total paper budget.
- Fixed-per-trade or portfolio-allocation sizing mode.
- Maximum open positions.
- Per-trade risk cap.
- Per-symbol and correlated-exposure caps.
- Maximum daily loss.
- Maximum portfolio drawdown.
- Adaptive leverage cap.
- Minimum liquidation-distance buffer.
- Spread, depth, slippage, and volume-participation limits.
- Funding-rate limits.
- Cooldown after losses or repeated reversals.
- Stale-data and disconnected-market-data blocks.
- One position per base directional idea.

Adaptive leverage starts from 1x and may increase only when volatility, stop
distance, liquidity, confidence, and liquidation buffer permit it. The user
sets a hard maximum that Tarsky cannot exceed.

When the daily loss threshold is reached, the default behavior is:

- Block all new entries.
- Continue managing and safely closing existing positions.
- Require a manual restart.

An optional setting may instead resume after the next UTC day.

## Mainnet-Data Paper Broker

The paper broker is the only execution implementation in version 1.

It simulates:

- Market and limit orders.
- Bid/ask crossing.
- Quantity and price rounding from current instrument metadata.
- Minimum order amounts and notionals.
- Order-book-aware slippage.
- Partial fills and unfilled cancellations.
- Maker and taker fees.
- Perpetual funding.
- Isolated paper margin and adaptive leverage.
- Liquidation.
- Realized and unrealized PnL.
- Spot quote-asset conversion to USDT.

Every paper order has a deterministic idempotency key derived from the run,
cycle, instrument, direction, and decision version. Repeated scheduler work
cannot create duplicate positions.

Paper state is reconciled from persisted orders, fills, and positions after a
restart. It is not reconstructed from an agent's output files.

## Position Management

Open positions are monitored independently from the 15-minute signal cycle.

An exit may be triggered by:

- Hard stop-loss.
- Take-profit.
- Trailing stop.
- Maximum holding time.
- Agent or ensemble reversal confirmed on a closed candle.
- Risk-engine deleveraging.
- Daily loss or drawdown protection.
- Market-data staleness or instrument status change.
- Manual stop or emergency kill.

Emergency stop blocks entries immediately and closes or marks positions
according to the configured paper liquidation policy.

## Run Lifecycle

Only one active run is allowed.

1. User configures budget mode, amount, maximum leverage, risk limits, enabled
   agents, weighting mode, and optional overrides.
2. Tarsky validates data connectivity, worker health, database health, and risk
   settings.
3. User presses Run.
4. Tarsky acquires the active-run lease and starts market monitoring.
5. On each confirmed 15-minute close, Tarsky discovers, filters, ranks, and
   evaluates candidates.
6. Agent selection produces a normalized decision.
7. Risk approves, resizes, or rejects the decision.
8. The paper broker simulates execution.
9. Position management continues between scan cycles.
10. Stop prevents new entries; emergency stop additionally invokes the
    configured paper-close behavior.

## Dashboard

### Setup

- Prominent `BYBIT MAINNET DATA / PAPER EXECUTION` status.
- Budget mode and amount.
- Maximum leverage.
- Risk profile and individual limits.
- Agent mode:
  - Automatic agent selection.
  - Selected eligible agents.
  - Performance-weighted or equal-weight voting.
- Universe summary and current eligibility filters.
- Preflight health.
- Run button.

### Live Dashboard

- Run, Stop, and Emergency Stop.
- Equity, cash, exposure, PnL, drawdown, and daily loss.
- Open positions with spot/perpetual, leverage, stop, target, and selected
  agent.
- Candidate funnel showing universe count, eligible count, top 25, and reject
  reasons.
- Agent leaderboard by regime and market type.
- Current decisions, votes, weights, confidence, and risk outcome.
- Paper orders and fills.
- Market-data and worker health.
- Immutable audit timeline.

The UI must never describe paper fills as real Bybit orders.

## Persistence Model

Core records:

- `instruments`
- `market_snapshots`
- `candles`
- `runs`
- `run_configs`
- `scan_cycles`
- `candidates`
- `agent_signals`
- `agent_performance`
- `ensemble_decisions`
- `risk_decisions`
- `paper_orders`
- `paper_fills`
- `paper_positions`
- `portfolio_snapshots`
- `risk_events`
- `audit_logs`
- `worker_health`

Agent signals and decisions are append-only. Corrections create new records
rather than rewriting historical reasoning.

## Failure Handling

- Bybit REST or WebSocket outage: block new entries and mark data stale.
- Partial market outage: exclude affected instruments.
- Agent timeout: record abstention and continue with qualified agents.
- Agent crash: restart with bounded backoff; do not stop position monitoring.
- Database failure: stop new entries; keep a bounded in-memory emergency
  monitor until persistence recovers or the run is halted.
- Scheduler duplication: active-run lease and cycle idempotency prevent double
  work.
- Insufficient consensus: no trade.
- Invalid instrument metadata: no trade.
- Paper-broker inconsistency: halt entries and require reconciliation.
- Cloud restart: restore run, portfolio, scheduler lease, and subscriptions
  from persisted state.

## Security

- Version 1 stores no exchange trading credentials.
- Public Bybit endpoints are the only exchange connections.
- Existing agent source directories are protected from Tarsky code changes.
  Writable runtime outputs are redirected to Tarsky-owned state directories
  where an engine needs them.
- Adapter paths are allowlisted and resolved before workers start.
- Worker subprocesses receive bounded JSON requests, not arbitrary shell text.
- Logs redact environment values and provider credentials used by existing
  agents.
- The dashboard binds to localhost by default.
- Cloud deployment requires authentication, TLS, secret management, and
  network restrictions before exposure.

## Testing

### Unit Tests

- Instrument pagination and normalization.
- Eligibility filters and top-25 ranking.
- Closed-candle enforcement.
- Spot quote conversion.
- Every adapter's normalization and abstention behavior.
- Performance weighting, shrinkage, dominance, and cold start.
- Consensus and disagreement handling.
- Spot/perpetual selection.
- Adaptive leverage and all risk gates.
- Fee, slippage, funding, partial-fill, liquidation, and PnL calculations.
- Idempotency and restart reconciliation.

### Contract Tests

- Milk adapter against its current TA export.
- Krieg adapter against its current candle and Kronos interfaces.
- Blitz adapter against its current forecast structures.
- Original and Learning TARS adapter capability and timeout behavior.
- A filesystem guard proving existing agent trees are unchanged.

### Integration Tests

- Recorded Bybit REST and WebSocket fixtures.
- Full scan from universe discovery through paper fill.
- Agent crash and timeout isolation.
- Database restart and active-run recovery.
- Daily loss stop and manual/UTC restart behavior.
- Emergency stop while positions are open.

### End-to-End Tests

- Configure and start one run from the dashboard.
- Observe top-25 selection and agent votes.
- Open, monitor, and close a paper position.
- Stop and resume after a process restart.
- Confirm every UI surface labels execution as paper.

## Deployment Stages

### Stage 1: Local

- SQLite.
- Local FastAPI and Next.js processes.
- Local agent worker processes.
- Bybit mainnet public data.
- One active paper run.

### Stage 2: Local Production Parity

- Docker Compose.
- PostgreSQL.
- Redis-backed scheduler and worker leases if needed.
- Restart and recovery testing.

### Stage 3: Cloud 24/7

- Separate web/API and worker processes.
- Managed PostgreSQL.
- Authenticated dashboard.
- TLS, health checks, alerts, backups, and deployment rollback.
- Existing agent runtimes packaged as selectable workers, with source layers
  protected and writable state mapped to Tarsky storage.

Live trading requires a separate future design and is not unlocked merely by
deploying Tarsky to the cloud.

## Official Bybit References

- Instruments:
  https://bybit-exchange.github.io/docs/v5/market/instrument
- Historical klines:
  https://bybit-exchange.github.io/docs/v5/market/kline
- Category-wide tickers:
  https://bybit-exchange.github.io/docs/v5/market/tickers
- WebSocket ticker:
  https://bybit-exchange.github.io/docs/v5/websocket/public/ticker
- WebSocket kline:
  https://bybit-exchange.github.io/docs/v5/websocket/public/kline
- WebSocket order book:
  https://bybit-exchange.github.io/docs/v5/websocket/public/orderbook
- WebSocket connection and heartbeat:
  https://bybit-exchange.github.io/docs/v5/ws/connect
- Rate limits:
  https://bybit-exchange.github.io/docs/v5/rate-limit
- Official Python connector:
  https://github.com/bybit-exchange/pybit

## Acceptance Criteria

1. Tarsky exists as a new independent project and no existing agent file is
   modified.
2. It discovers the complete eligible Bybit spot and USDT perpetual universe.
3. It applies listing-age, liquidity, spread, history, volatility, and
   freshness filters.
4. It sends only the top 25 candidates to expensive agent evaluation.
5. Milk, Krieg, Blitz, Original TARS, and Learning TARS run as selectable
   engines through normalized Tarsky-owned adapters.
6. Tarsky selects an agent or performance-weighted ensemble separately per
   pair and cycle.
7. It uses confirmed 15-minute decisions and 4-hour regime confirmation.
8. It autonomously chooses spot or perpetual execution.
9. Adaptive leverage never exceeds the configured cap.
10. Central risk can veto every trade and manages every open position.
11. The paper broker models fees, slippage, funding, partial fills,
    liquidation, and PnL from Bybit mainnet data.
12. Daily loss protection, stop, and emergency stop work after restarts.
13. The dashboard clearly exposes the candidate funnel, agent selection,
    decisions, risk blocks, positions, and audit history.
14. Version 1 contains no live-order path or private Bybit credential flow.
15. Local automated tests and end-to-end paper-flow verification pass.
