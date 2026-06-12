# Bybit Demo Execution Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add demo-only Bybit execution that can deploy and reinvest a $10,000 risk sleeve while protecting a requested $90,000 account reserve and never exposing a mainnet order route.

**Architecture:** Keep public market discovery and existing agents unchanged. Add an exact-domain private demo client, pure capital and consensus policy modules, a demo execution service that previews immutable batches before submission, request-local credentials at the API boundary, and a browser-local scheduler that supplies credentials for each authorized cycle.

**Tech Stack:** Python 3.13, FastAPI, Pydantic, SQLAlchemy, httpx/respx, pytest, React, Vite, Vitest, Bybit V5 REST API.

---

## File Structure

- Create `src/tarsky/demo/models.py`: immutable demo account, policy, preview, order, execution, and status models.
- Create `src/tarsky/demo/policy.py`: capital sleeve, reserve thresholds, target handling, and worst-case checks.
- Create `src/tarsky/demo/consensus.py`: independent-family directional admission.
- Create `src/tarsky/market/bybit_demo.py`: exact-domain signed Bybit Demo client.
- Create `src/tarsky/services/demo.py`: preview, execution, reconciliation, monitor, and emergency-stop orchestration.
- Create `tests/demo/test_policy.py`: capital and reserve tests.
- Create `tests/demo/test_consensus.py`: long/short family-consensus tests.
- Create `tests/market/test_bybit_demo.py`: signing, domain, account, order, leverage, stop, and reconciliation client tests.
- Create `tests/services/test_demo.py`: service-level preview, idempotency, partial failure, target, and emergency tests.
- Modify `src/tarsky/api.py`: secret request models and demo endpoints.
- Modify `src/tarsky/persistence/tables.py`: non-secret demo policy, preview, execution, and managed-order rows.
- Create `src/tarsky/persistence/demo.py`: demo repositories and journal helpers.
- Modify `web/src/credentials.js`: separate demo credential storage.
- Modify `web/src/api.js`: demo API calls.
- Modify `web/src/App.jsx`: demo connection, reserve metrics, preview confirmation, scheduler, and emergency controls.
- Modify `web/src/styles.css`: distinct demo visual states.
- Modify frontend tests and security tests.

### Task 1: Exact-Domain Bybit Demo Client

**Files:**
- Create: `src/tarsky/market/bybit_demo.py`
- Create: `tests/market/test_bybit_demo.py`
- Modify: `src/tarsky/market/__init__.py`

- [ ] **Step 1: Write failing exact-domain and signing tests**

```python
def test_demo_client_rejects_non_demo_private_domain():
    with pytest.raises(ValueError, match="api-demo.bybit.com"):
        BybitDemoClient(
            api_key="demo-key",
            secret="demo-secret",
            base_url="https://api.bybit.com",
        )


def test_post_signature_uses_canonical_json_body():
    body = '{"category":"linear","symbol":"BTCUSDT"}'
    signature = BybitDemoClient.sign(
        api_key="key",
        secret="secret",
        timestamp_ms=1_700_000_000_000,
        recv_window_ms=5_000,
        payload=body,
    )
    expected = hmac.new(
        b"secret",
        b'1700000000000key5000{"category":"linear","symbol":"BTCUSDT"}',
        hashlib.sha256,
    ).hexdigest()
    assert signature == expected
```

- [ ] **Step 2: Run the tests and verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\market\test_bybit_demo.py -q
```

Expected: collection/import failure because `BybitDemoClient` does not exist.

- [ ] **Step 3: Implement the minimal signed client foundation**

```python
DEMO_BASE_URL = "https://api-demo.bybit.com"


class BybitDemoClient:
    def __init__(self, *, api_key: str, secret: str, base_url: str = DEMO_BASE_URL, ...):
        if base_url.rstrip("/") != DEMO_BASE_URL:
            raise ValueError("private demo requests require https://api-demo.bybit.com")
        ...

    @staticmethod
    def sign(*, api_key: str, secret: str, timestamp_ms: int,
             recv_window_ms: int, payload: str) -> str:
        message = f"{timestamp_ms}{api_key}{recv_window_ms}{payload}".encode()
        return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
```

- [ ] **Step 4: Add mocked tests for wallet, positions, leverage, order creation, trading stop, open orders, order history, executions, cancellation, and close**

Each test must assert:

- request URL starts with `https://api-demo.bybit.com`
- server time is fetched before signing
- secrets do not appear in returned exceptions
- POST body is compact canonical JSON
- `orderLinkId` is preserved
- Bybit nonzero `retCode` fails closed

- [ ] **Step 5: Implement request helpers and typed methods**

Required methods:

```python
async def account_snapshot(self) -> DemoAccountSnapshot
async def list_positions(self) -> list[DemoPosition]
async def list_open_orders(self) -> list[DemoOrderState]
async def order_history(self, *, order_link_id: str) -> list[DemoOrderState]
async def executions(self, *, order_link_id: str | None = None) -> list[DemoExecution]
async def set_leverage(self, *, symbol: str, leverage: Decimal) -> None
async def create_market_order(self, order: DemoOrderIntent) -> DemoOrderAck
async def set_trading_stop(self, protection: DemoProtectionIntent) -> None
async def cancel_order(self, *, symbol: str, order_link_id: str) -> None
async def close_position(self, position: DemoPosition, *, order_link_id: str) -> DemoOrderAck
```

- [ ] **Step 6: Verify and commit**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\market\test_bybit_demo.py -q
git add src/tarsky/market/bybit_demo.py src/tarsky/market/__init__.py tests/market/test_bybit_demo.py
git commit -m "feat: add exact-domain Bybit demo client"
```

### Task 2: Capital Sleeve And Reserve Policy

**Files:**
- Create: `src/tarsky/demo/__init__.py`
- Create: `src/tarsky/demo/models.py`
- Create: `src/tarsky/demo/policy.py`
- Create: `tests/demo/test_policy.py`

- [ ] **Step 1: Write failing capital-policy tests**

```python
def test_initial_sleeve_is_limited_to_ten_thousand():
    policy = DemoCapitalPolicy(reference_equity=Decimal("100000"))
    status = policy.evaluate(
        DemoCapitalState(
            total_equity=Decimal("100000"),
            realized_tarsky_pnl=Decimal("0"),
            committed_margin=Decimal("0"),
        )
    )
    assert status.deployable_capital == Decimal("10000")


def test_realized_profit_can_be_reinvested_but_unrealized_profit_cannot():
    policy = DemoCapitalPolicy(reference_equity=Decimal("100000"))
    status = policy.evaluate(
        DemoCapitalState(
            total_equity=Decimal("103000"),
            realized_tarsky_pnl=Decimal("2000"),
            unrealized_tarsky_pnl=Decimal("1000"),
            committed_margin=Decimal("0"),
        )
    )
    assert status.deployable_capital == Decimal("12000")


@pytest.mark.parametrize(
    ("equity", "entries_enabled", "emergency_close", "target_reached"),
    [
        ("95000", False, False, False),
        ("92000", False, True, False),
        ("180000", False, True, True),
    ],
)
def test_equity_thresholds(equity, entries_enabled, emergency_close, target_reached):
    ...
```

- [ ] **Step 2: Run tests and verify RED**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\demo\test_policy.py -q
```

- [ ] **Step 3: Implement immutable models and pure policy**

Constants:

```python
INITIAL_SLEEVE = Decimal("10000")
RESERVE_FLOOR = Decimal("90000")
ENTRY_STOP_EQUITY = Decimal("95000")
EMERGENCY_EQUITY = Decimal("92000")
TARGET_EQUITY = Decimal("180000")
```

Policy formulas:

```python
earned_sleeve = INITIAL_SLEEVE + max(realized_tarsky_pnl, Decimal("0"))
reserve_capacity = max(total_equity - RESERVE_FLOOR, Decimal("0"))
gross_sleeve = min(earned_sleeve, reserve_capacity)
available_margin = max(gross_sleeve - committed_margin, Decimal("0"))
```

Worst-case admission:

```python
projected_equity = total_equity - open_risk - candidate_risk - fees - slippage
approved = entries_enabled and projected_equity > EMERGENCY_EQUITY
```

- [ ] **Step 4: Verify and commit**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\demo\test_policy.py -q
git add src/tarsky/demo tests/demo/test_policy.py
git commit -m "feat: add demo capital reserve policy"
```

### Task 3: Independent-Family Consensus

**Files:**
- Create: `src/tarsky/demo/consensus.py`
- Create: `tests/demo/test_consensus.py`

- [ ] **Step 1: Write failing long, short, duplicate-family, and abstention tests**

```python
def test_two_independent_families_can_approve_short():
    result = DemoConsensus().select(
        [
            signal("milk", Side.SHORT, 0.8),
            signal("blitz", Side.SHORT, 0.7),
            signal("original_tars", Side.LONG, 0.6),
        ]
    )
    assert result.side is Side.SHORT
    assert set(result.engine_families) == {"milk", "blitz"}


def test_original_and_learning_tars_count_as_one_family():
    result = DemoConsensus().select(
        [
            signal("original_tars", Side.LONG, 0.8),
            signal("learning_tars", Side.LONG, 0.8),
        ]
    )
    assert result.side is Side.FLAT
    assert result.reason == "insufficient_independent_families"


def test_single_actionable_engine_cannot_open_demo_position():
    ...
```

- [ ] **Step 2: Run tests and verify RED**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\demo\test_consensus.py -q
```

- [ ] **Step 3: Implement family mapping and symmetric voting**

```python
ENGINE_FAMILY = {
    "milk": "milk",
    "krieg": "krieg",
    "blitz": "blitz",
    "original_tars": "tars",
    "learning_tars": "tars",
}
```

Rules:

- remove flat/degraded signals
- keep the strongest signal per family
- require two agreeing families
- calculate long and short weighted confidence identically
- return flat if neither direction crosses the same threshold

- [ ] **Step 4: Verify and commit**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\demo\test_consensus.py -q
git add src/tarsky/demo/consensus.py tests/demo/test_consensus.py
git commit -m "feat: require independent demo trading consensus"
```

### Task 4: Persistent Non-Secret Demo State

**Files:**
- Modify: `src/tarsky/persistence/tables.py`
- Create: `src/tarsky/persistence/demo.py`
- Create: `tests/persistence/test_demo.py`

- [ ] **Step 1: Write failing repository tests**

Tests must prove:

- policy stores reference equity, sleeve, reserve, triggers, target, and status
- preview stores only non-secret order intents
- managed order stores `orderLinkId`, symbol, side, state, and Bybit order ID
- realized Tarsky PnL derives only from managed executions
- no field named key, secret, signature, credential, or raw request exists

- [ ] **Step 2: Run tests and verify RED**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\persistence\test_demo.py -q
```

- [ ] **Step 3: Add focused tables and repository methods**

Tables:

```python
class DemoPolicyRow(Base): ...
class DemoPreviewRow(Base): ...
class DemoManagedOrderRow(Base): ...
class DemoExecutionRow(Base): ...
```

Repository operations:

```python
activate_policy(...)
active_policy()
save_preview(...)
preview(preview_id)
claim_preview(preview_id)
record_order(...)
managed_orders(...)
record_execution(...)
realized_pnl()
mark_halted(reason)
```

- [ ] **Step 4: Verify and commit**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\persistence\test_demo.py -q
git add src/tarsky/persistence/tables.py src/tarsky/persistence/demo.py tests/persistence/test_demo.py
git commit -m "feat: persist non-secret demo execution state"
```

### Task 5: Preview And Execution Service

**Files:**
- Create: `src/tarsky/services/demo.py`
- Create: `tests/services/test_demo.py`
- Modify: `src/tarsky/services/trader.py`

- [ ] **Step 1: Expose reusable candidate evaluation without changing agent sources**

Add a result type containing candidate, all engine signals, family consensus,
and risk inputs. Keep existing paper `run_cycle` behavior intact.

- [ ] **Step 2: Write failing preview tests**

Tests:

- public scan uses only USDT linear candidates
- preview rejects single-engine entries
- preview supports both long and short
- total initial margin never exceeds available sleeve
- worst-case projected equity stays above $92,000
- preview ID and `orderLinkId` values are deterministic
- preview contains no credentials

- [ ] **Step 3: Implement preview**

```python
async def preview(
    self,
    *,
    credentials: DemoCredentials,
    config: DemoCycleConfig,
) -> DemoBatchPreview:
    account = await demo.account_snapshot()
    positions = await demo.list_positions()
    capital = policy.evaluate(...)
    reconcile(...)
    evaluations = await trader.evaluate_candidates(...)
    intents = allocate_margin(evaluations, capital.available_margin)
    return repository.save_preview(...)
```

- [ ] **Step 4: Write failing execution tests**

Tests:

- executing the same preview twice submits one order
- execution refuses expired or changed previews
- leverage is set before entry
- entry acknowledgement is reconciled before stop attachment
- protective-stop failure immediately closes the position and halts entries
- partial batch failure stops subsequent entries
- external positions are never closed

- [ ] **Step 5: Implement immutable preview execution**

For each intent:

1. claim preview atomically
2. query history by `orderLinkId`
3. set leverage
4. submit market order with slippage tolerance
5. poll order/execution state
6. attach full-position market TP/SL
7. record non-secret result

- [ ] **Step 6: Implement monitor and emergency stop**

Monitor:

- reconcile account, orders, positions, executions
- update realized managed PnL
- halt entries at $95,000
- cancel and close managed lineage at $92,000
- cancel and close at $180,000

Emergency:

- cancel only managed open orders
- close only managed positions
- mark policy halted

- [ ] **Step 7: Verify and commit**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\services\test_demo.py tests\services\test_trader_cycle.py -q
git add src/tarsky/services/demo.py src/tarsky/services/trader.py tests/services/test_demo.py
git commit -m "feat: add guarded demo preview and execution service"
```

### Task 6: Demo API Surface

**Files:**
- Modify: `src/tarsky/api.py`
- Modify: `tests/api/test_runs.py`
- Create: `tests/api/test_demo.py`

- [ ] **Step 1: Write failing endpoint security tests**

Tests must prove:

- `/api/exchanges/bybit-demo/verify` always uses demo domain
- `/api/demo/cycles/preview` accepts request-local secret fields
- `/api/demo/cycles/execute` requires preview ID and explicit confirmation
- `/api/demo/monitor` and emergency stop require credentials
- responses never echo key/secret
- request bodies are absent from logs and persistence
- mainnet order endpoint does not exist

- [ ] **Step 2: Run tests and verify RED**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\api\test_demo.py -q
```

- [ ] **Step 3: Add secret request models**

```python
class DemoCredentialsRequest(BaseModel):
    api_key: SecretStr = Field(min_length=8, max_length=256)
    secret: SecretStr = Field(min_length=8, max_length=512)


class DemoActivateRequest(DemoCredentialsRequest):
    initial_sleeve: Decimal = Field(default=Decimal("10000"), gt=0, le=10000)
    reserve_floor: Decimal = Field(default=Decimal("90000"), ge=90000)
    target_equity: Decimal = Field(default=Decimal("180000"), gt=100000)
```

- [ ] **Step 4: Add endpoints with safe response models**

```text
POST /api/exchanges/bybit-demo/verify
POST /api/demo/activate
POST /api/demo/cycles/preview
POST /api/demo/cycles/execute
POST /api/demo/monitor
POST /api/demo/emergency-stop
GET  /api/demo/status
```

- [ ] **Step 5: Verify and commit**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\api\test_demo.py tests\api\test_runs.py -q
git add src/tarsky/api.py tests/api/test_demo.py tests/api/test_runs.py
git commit -m "feat: expose demo-only trading API"
```

### Task 7: Browser-Local Demo Control Surface

**Files:**
- Modify: `web/src/credentials.js`
- Modify: `web/src/credentials.test.js`
- Modify: `web/src/api.js`
- Modify: `web/src/api.test.js`
- Modify: `web/src/App.jsx`
- Modify: `web/src/styles.css`
- Add or modify: `web/src/App.test.jsx`

- [ ] **Step 1: Write failing storage and API tests**

```javascript
test("demo credentials use a separate storage key", () => {
  saveDemoCredentials({ api_key: "demo-key", secret: "demo-secret" }, storage);
  expect(storage.getItem("tarsky.bybit.demo.credentials.v1")).toContain("demo-key");
  expect(storage.getItem("tarsky.bybit.credentials.v1")).toBeNull();
});

test("execute sends credentials and explicit preview confirmation", async () => {
  await api.executeDemo({ api_key: "k", secret: "s" }, "preview-1", true);
  expect(fetch).toHaveBeenCalledWith(
    "/api/demo/cycles/execute",
    expect.objectContaining({ method: "POST" }),
  );
});
```

- [ ] **Step 2: Run tests and verify RED**

```powershell
Set-Location web
npm.cmd run test
Set-Location ..
```

- [ ] **Step 3: Implement separate demo credential helpers and API calls**

Add:

```javascript
loadDemoCredentials()
saveDemoCredentials()
clearDemoCredentials()
```

API calls:

```javascript
verifyBybitDemo
activateDemo
previewDemo
executeDemo
monitorDemo
emergencyStopDemo
demoStatus
```

- [ ] **Step 4: Implement the distinct demo UI**

Requirements:

- selector labels `Mainnet read-only`, `Testnet read-only`, `Bybit Demo Trading`
- demo key warning says key must be created while switched into Demo Trading
- demo metrics show total equity, protected reserve, sleeve, margin committed,
  distance to emergency, and target progress
- preview table shows side, quantity, leverage, margin, notional, stop, target,
  selected independent families, and worst-case equity
- execute button remains disabled until explicit confirmation checkbox is set
- confirmation text states $10,000 initial sleeve, $92,000 emergency trigger,
  $90,000 requested reserve, and `api-demo.bybit.com`
- scheduler uses `setInterval` while tab is open and demo is active
- monitor runs before any preview or execute action
- emergency stop is visually distinct and always reachable

- [ ] **Step 5: Verify frontend and build**

```powershell
Set-Location web
npm.cmd run test
npm.cmd run build
Set-Location ..
```

- [ ] **Step 6: Commit**

```powershell
git add web/src web/dist
git commit -m "feat: add browser-local Bybit demo controls"
```

### Task 8: Security, Documentation, And End-To-End Verification

**Files:**
- Modify: `tests/security/test_paper_only.py`
- Create: `tests/security/test_demo_only.py`
- Modify: `README.md`
- Modify: `design-qa.md`

- [ ] **Step 1: Replace the old blanket order-route assertion with exact isolation assertions**

```python
def test_private_order_domain_is_demo_only():
    source = read_tarsky_source()
    assert "https://api-demo.bybit.com" in source
    assert 'base_url="https://api.bybit.com"' not in demo_order_source


def test_no_mainnet_order_endpoint_exists():
    routes = {route.path for route in create_app(...).routes}
    assert "/api/mainnet/order" not in routes
    assert "/api/exchanges/bybit/order" not in routes
```

- [ ] **Step 2: Add credential and agent-source guards**

Assertions:

- demo credentials absent from SQLite after API calls
- demo credentials absent from application logs
- source fingerprints for Milk, Krieg, Blitz, and both TARS engines match
- no changes exist in external agent directories

- [ ] **Step 3: Update README**

Document:

- Bybit Demo key creation
- exact demo domain
- $10,000 sleeve and reserve behavior
- browser-tab requirement
- inability to guarantee the exact $90,000 floor
- target is not a promised return
- emergency-stop behavior

- [ ] **Step 4: Run full verification**

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q src
Set-Location web
npm.cmd run test
npm.cmd run build
Set-Location ..
git diff --check
```

Expected:

- all backend tests pass
- all frontend tests pass
- frontend build exits 0
- compileall exits 0
- diff check emits no errors

- [ ] **Step 5: Run mocked end-to-end demo flow**

Exercise:

1. verify demo credentials
2. activate policy at $100,000 equity
3. preview mixed long and short candidates
4. execute a confirmed immutable preview
5. verify leverage, entries, and protective stops
6. monitor and reconcile
7. trigger mocked $92,000 equity
8. verify managed orders cancel and managed positions close
9. verify external position remains untouched

- [ ] **Step 6: Verify agent fingerprints**

Run the repository's fingerprint guard:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\security\test_agent_source_guard.py -q
```

- [ ] **Step 7: Commit final integration**

```powershell
git add README.md design-qa.md tests/security
git commit -m "test: verify guarded Bybit demo execution"
```

## Real Demo Smoke-Test Gate

Do not submit any real demo order until:

1. the full verification suite passes;
2. the dashboard is visibly connected to `Bybit Demo Trading`;
3. the supplied key verifies against `https://api-demo.bybit.com`;
4. verified equity is at least $100,000;
5. the user reviews the generated preview in the browser;
6. the explicit confirmation checkbox is set.

The first smoke order must use the smallest permitted quantity on one liquid
USDT perpetual, immediately attach a protective stop and target, reconcile the
result, and then close. Only after that succeeds may autonomous demo cycles be
enabled.
