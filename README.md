# Tarsky

Tarsky is a local multi-agent trader with two isolated execution modes:

- paper trading on Bybit public market data;
- private order execution only in Bybit Demo Trading.

It discovers eligible USDT perpetuals, ranks up to 25 candidates, evaluates
selectable Milk, Krieg, Blitz, Original TARS, and Learning TARS engines on
15-minute signals with 4-hour regime confirmation, and applies central capital
and execution controls. No mainnet private order route exists.

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env
```

## Verify Mainnet Data

This command reads public instruments and tickers, then prints no more than 25
ranked candidates. It does not start a run or create an order.

```powershell
.\.venv\Scripts\python.exe scripts\smoke_mainnet.py
```

## Run The API

Build the operator dashboard once:

```powershell
Set-Location web
npm.cmd install
npm.cmd run build
Set-Location ..
```

Then start Tarsky:

```powershell
.\.venv\Scripts\python.exe -m uvicorn tarsky.main:app --host 127.0.0.1 --port 8800
```

Open `http://127.0.0.1:8800/` for the control room. The API and dashboard
share the same local process.

The Exchange panel has three explicit environments:

- `Mainnet read-only`
- `Testnet read-only`
- `Bybit Demo Trading`

Read-only and demo credentials use separate browser-local storage keys. They are
sent to the local API only for the request being authorized and are never
written to Tarsky's SQLite database, run records, configuration, or logs.
Clearing browser credentials removes the selected environment's values.

## Bybit Demo Trading

Switch the Bybit account into Demo Trading before creating the API key. Paste
that dedicated key into the `Bybit Demo Trading` environment in Tarsky. Private
requests are pinned to:

```text
https://api-demo.bybit.com
```

The guarded policy defaults are:

- initial trading sleeve: `$10,000`;
- requested protected reserve: `$90,000`;
- new entries disabled at `$95,000` total equity;
- managed orders and positions closed at `$92,000` total equity;
- goal and managed-close stop at `$180,000` total equity;
- realized Tarsky profit may be reinvested;
- unrealized profit does not expand the sleeve.

The `$90,000` reserve is a requested floor, not a guarantee. Gaps, exchange
latency, liquidation, fees, and slippage can move equity through a trigger
before exits fill. The `$180,000` value is a target and stop condition, not a
promised return.

Demo entries require two agreeing independent agent families. Original TARS and
Learning TARS count as one family. Long and short signals use the same rule.
Every batch is previewed with quantity, leverage, margin, notional, stop,
target, selected families, and modeled worst-case equity before execution.

Autonomous demo cycles run in the Tarsky server process every 15 minutes. The
dashboard can be closed and reopened to inspect, pause, or emergency-stop the
run. Demo credentials are held only in server process memory after explicit
authorization; stopping or restarting Tarsky clears them and pauses autonomy.
The monitor runs before each cycle. Emergency stop cancels only Tarsky-managed
order IDs and closes only managed symbol/direction lineage. Use a dedicated
demo subaccount without unrelated positions on the same symbols.

Useful endpoints:

- `GET /api/health`
- `GET /api/preflight`
- `POST /api/runs/start`
- `POST /api/runs/stop`
- `POST /api/runs/emergency-stop`
- `GET /api/runs/active`
- `GET /api/dashboard`
- `POST /api/cycles/run-once`
- `POST /api/exchanges/bybit/verify`
- `POST /api/exchanges/bybit-demo/verify`
- `POST /api/demo/activate`
- `POST /api/demo/cycles/preview`
- `POST /api/demo/cycles/execute`
- `POST /api/demo/monitor`
- `POST /api/demo/emergency-stop`
- `GET /api/demo/status`
- `GET /api/engines`
- `PATCH /api/engines/{engine_id}`

The scheduler evaluates the latest closed 15-minute cycle at minutes
`0,15,30,45`. Only one run can hold the active lease.

Engine changes made during a run take effect on the next closed cycle. Tarsky
loads existing agents through isolated adapters and does not modify their source
trees.

Example paper run:

```powershell
$body = @{
  budget_mode = "portfolio"
  amount = "10000"
  max_leverage = "5"
  daily_loss_pct = "3"
  engine_ids = @("milk", "krieg", "blitz", "original_tars", "learning_tars")
  weighting = "performance"
  engine_selection = "adaptive"
  market_selection = "autonomous"
} | ConvertTo-Json

Invoke-RestMethod `
  -Method Post `
  -Uri http://127.0.0.1:8800/api/runs/start `
  -ContentType application/json `
  -Body $body
```
