# Tarsky Bybit Demo Execution Design

## Objective

Add a guarded execution mode for Bybit Demo Trading. Tarsky may allocate an
initial $10,000 risk sleeve from an expected $100,000 demo account, reinvest
realized profits, and pursue a $180,000 total-equity target without routing any
order to Bybit mainnet.

The $180,000 figure is a target and stop condition, not a promised return.
No exchange integration can guarantee that equity never crosses an exact floor
because fills can gap or slip. Tarsky therefore acts before the requested
$90,000 reserve floor is reached.

## Environment Isolation

- Demo private API base URL is fixed to `https://api-demo.bybit.com`.
- Public market data continues to use `https://api.bybit.com`.
- Demo mode accepts only API credentials created inside Bybit Demo Trading.
- The execution client rejects any private base URL other than the exact demo
  domain.
- Existing mainnet verification remains read-only and cannot create orders.
- Tarsky has no mainnet order endpoint or environment switch for order routes.

## Credential Handling

- Demo credentials have a separate browser-local storage key from mainnet
  verification credentials.
- The browser sends credentials only to demo verification, preview, execution,
  monitoring, cancellation, and emergency-close requests.
- The backend never writes credentials to configuration, SQLite, logs, run
  records, order journals, or agent state.
- Credentials are not retained by the backend after a request completes.
- Autonomous demo operation therefore requires the local dashboard tab to
  remain open. The browser schedules authorized cycles and supplies credentials
  for each request.
- Clearing demo credentials disables subsequent demo API actions immediately.

## Capital Model

On demo activation, Tarsky records these non-secret policy values:

- Reference equity: the verified demo account equity, expected to be at least
  $100,000.
- Protected reserve floor: $90,000.
- Initial deployable sleeve: the lesser of $10,000 and reference equity minus
  the reserve floor.
- Target equity: $180,000.

Deployable capital is:

`initial sleeve + positive realized demo PnL`

and is always capped by:

`current total equity - protected reserve floor`

Unrealized profit does not increase deployable capital. Realized losses reduce
the sleeve. Deposits or unrelated account gains do not automatically expand the
initial sleeve unless they are identified as realized Tarsky PnL.

The capital limit applies to initial margin committed across Tarsky-managed
positions. Gross notional may be higher when leverage is used, but leverage
remains bounded by the user's configured maximum and the instrument limit.

## Reserve Protection

- New entries stop when total equity is at or below $95,000.
- All Tarsky demo orders are cancelled and Tarsky-managed positions are closed
  when total equity is at or below $92,000.
- The $2,000 distance between the emergency trigger and requested reserve is a
  gap and slippage buffer.
- Entry previews are rejected if worst-case stop losses, fees, and estimated
  slippage could reduce equity below $92,000.
- If equity reaches or exceeds $180,000, Tarsky cancels open orders, closes
  Tarsky-managed positions, and disables further entries.
- Emergency close-all remains available from the dashboard.

These controls reduce the probability of crossing $90,000 but cannot make an
absolute exchange-fill guarantee.

## Signal Admission

Existing agent source trees remain unchanged.

- Only USDT-settled linear contracts are eligible for demo execution.
- A direction requires agreement from at least two independent engine
  families.
- Original TARS and Learning TARS count as one family because they use the same
  underlying decision implementation.
- Abstentions do not become directional votes.
- A single actionable engine cannot open a demo position.
- Long and short decisions use identical consensus and risk thresholds.
- Degraded engines are recorded and excluded from the vote.
- Performance weighting may influence size only after sufficient qualified
  history; otherwise directional votes use equal family weights.

## Order Lifecycle

1. The browser requests a current account and position snapshot from Bybit
   Demo Trading.
2. Tarsky reconciles Tarsky-managed orders and positions using deterministic
   order-link IDs.
3. Tarsky scans the public Bybit universe and evaluates enabled agents.
4. Central risk computes permitted margin, leverage, quantity, stop, target,
   fees, and reserve-floor impact.
5. The API returns a preview containing symbols, sides, quantities, leverage,
   margin, notional, stops, targets, and reserve calculations.
6. The same browser request authorizes execution of that immutable preview.
7. Tarsky sets leverage, submits demo orders, verifies acknowledgements, and
   attaches stop-loss and take-profit protection.
8. Every non-secret request result is journaled.

The first implementation supports market entries for USDT perpetuals in
one-way position mode. It will not trade spot, options, inverse contracts,
USDC contracts, or hedge mode.

## Idempotency And Reconciliation

- Every order uses a deterministic `orderLinkId` derived from run, cycle,
  symbol, direction, and intent.
- Repeating an execution request returns the existing result rather than
  creating another position.
- Before each cycle, Tarsky fetches open orders, positions, and executions from
  the demo account.
- Unknown external positions are displayed but excluded from Tarsky sizing and
  are never closed by Tarsky.
- Emergency close affects only positions carrying Tarsky order lineage.

## API Surface

New endpoints:

- `POST /api/exchanges/bybit-demo/verify`
- `POST /api/demo/cycles/preview`
- `POST /api/demo/cycles/execute`
- `POST /api/demo/monitor`
- `POST /api/demo/emergency-stop`
- `GET /api/demo/status`

Credential-bearing requests use secret Pydantic fields and safe response
models. Responses never echo credentials, signatures, or complete raw Bybit
payloads.

## Dashboard

The Exchange panel gains a distinct **Bybit Demo Trading** environment. The
dashboard must visibly distinguish:

- Internal paper
- Bybit Demo
- Mainnet read-only verification

Demo mode displays:

- Current total equity
- Protected reserve: $90,000
- Deployable sleeve
- Realized Tarsky PnL
- Margin committed
- Distance to emergency trigger
- Progress toward $180,000
- Managed and external positions
- Last preview and execution results

Starting demo execution requires an explicit confirmation summarizing the
account, $10,000 initial sleeve, $92,000 emergency trigger, $90,000 requested
reserve, and demo-only domain.

## Failure Handling

- Timestamp signing uses Bybit server time.
- Authentication, permission, position-mode, leverage, order, and stop failures
  are classified separately.
- A partially accepted batch stops further entries and immediately reconciles.
- A position without confirmed protective exits triggers an immediate close
  attempt and disables new entries.
- Network uncertainty is resolved by querying order history with `orderLinkId`
  before retrying.
- All failures are redacted before logging or returning to the browser.

## Testing

Backend tests cover:

- Exact demo-domain enforcement
- Demo credential redaction and non-persistence
- Bybit HMAC signing for GET and POST
- Server-time synchronization
- Capital sleeve and realized-profit reinvestment
- $95,000 entry stop and $92,000 emergency trigger
- Target-equity shutdown at $180,000
- Worst-case reserve checks
- Independent-family consensus for long and short
- Idempotent order submission
- Partial batch failure and reconciliation
- Protective-exit failure handling
- Tarsky-only emergency closure
- Mainnet order-route absence

Frontend tests cover:

- Separate demo credential storage
- Environment labeling
- Capital and reserve presentation
- Confirmation requirements
- No secret rendering or response echo
- Emergency-stop controls

End-to-end verification uses mocked Bybit Demo responses. A real demo-account
smoke test is performed only after the user supplies a dedicated demo API key
with trade permission and withdrawals disabled.

## Non-Goals

- No mainnet order execution
- No promise of reaching $180,000
- No modification of Milk, Krieg, Blitz, Original TARS, or Learning TARS source
- No server-side credential persistence
- No automated demo-fund requests
- No trading when the dashboard tab is closed
- No martingale, uncapped leverage, or reserve-floor override
