# Tarsky

Tarsky is a local autonomous paper trader using Bybit mainnet public data.
It discovers eligible spot and USDT perpetual markets, ranks the top 25,
evaluates selectable agent engines on 15-minute signals with 4-hour regime
confirmation, applies central portfolio risk, and simulates execution.

Version 1 is deliberately paper-only. It has no private Bybit credentials and
contains no live-order endpoint.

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

```powershell
.\.venv\Scripts\python.exe -m uvicorn tarsky.main:app --host 127.0.0.1 --port 8800
```

Useful endpoints:

- `GET /api/health`
- `GET /api/preflight`
- `POST /api/runs/start`
- `POST /api/runs/stop`
- `POST /api/runs/emergency-stop`
- `GET /api/runs/active`
- `GET /api/dashboard`
- `POST /api/cycles/run-once`

The scheduler evaluates the latest closed 15-minute cycle at minutes
`0,15,30,45`. Only one run can hold the active lease.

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
