# Tarsky Selectable Agent Engines Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Connect Milk, Krieg, Blitz, Original TARS, and Learning TARS as switchable runtime engines and let Tarsky select the best engine or ensemble for every pair and cycle.

**Architecture:** Tarsky-owned worker processes receive bounded JSON requests over stdin/stdout and execute existing agent code without patching its source. A registry manages worker health and cycle-level enablement; a performance service resolves paper outcomes and supplies shrunk regime-specific weights to the selector.

**Tech Stack:** Python multiprocessing/subprocess, Node.js worker for Milk, Pydantic contracts, SQLAlchemy repositories, pytest, Vitest or Node test runner for the Milk bridge.

---

### Task 1: Define Worker Protocol and Engine Registry

**Files:**
- Create: `src/tarsky/agents/contracts.py`
- Create: `src/tarsky/agents/registry.py`
- Create: `src/tarsky/agents/worker.py`
- Modify: `tests/conftest.py`
- Create: `tests/agents/test_registry.py`
- Create: `tests/agents/test_worker.py`

- [ ] **Step 1: Write failing registry tests**

```python
async def test_engine_toggle_applies_on_next_cycle(registry, engine_factory):
    registry.register(engine_factory("milk"))
    registry.set_enabled("milk", False, effective_cycle_id="cycle-2")
    assert registry.enabled_for("milk", "cycle-1")
    assert not registry.enabled_for("milk", "cycle-2")


async def test_timeout_becomes_abstention(registry, slow_engine):
    registry.register(slow_engine)
    signals = await registry.evaluate_all(request_factory(), timeout_seconds=0.01)
    assert signals[0].abstain_reason == "timeout"
```

- [ ] **Step 2: Implement newline-delimited JSON protocol**

Requests use:

```json
{"id":"cycle:symbol:agent","method":"evaluate","params":{"request":{}}}
```

Responses use:

```json
{"id":"cycle:symbol:agent","ok":true,"result":{"side":"long","confidence":0.7}}
```

Errors use `ok: false` with a stable `code` and redacted `message`.

- [ ] **Step 3: Implement registry health, restart, and cycle toggles**

The registry must enforce one in-flight request per worker, a bounded queue,
deadline cancellation, exponential restart backoff, and health states
`starting`, `ready`, `degraded`, `stopped`.

- [ ] **Step 4: Add worker fixtures**

Extend `tests/conftest.py` with `request_factory`, `engine_factory`,
`slow_engine`, and an isolated `registry` fixture. Test workers implement the
same protocol in-process and never launch real models.

- [ ] **Step 5: Run and commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/agents/test_registry.py tests/agents/test_worker.py -q`

Expected: all tests pass.

```powershell
git add src/tarsky/agents tests/agents
git commit -m "feat: add selectable agent worker runtime"
```

### Task 2: Add the Milk Engine

**Files:**
- Create: `workers/milk/package.json`
- Create: `workers/milk/worker.mjs`
- Create: `workers/milk/normalize.mjs`
- Create: `workers/milk/normalize.test.mjs`
- Create: `src/tarsky/agents/adapters/milk.py`
- Modify: `tests/conftest.py`
- Create: `tests/agents/test_milk_adapter.py`

- [ ] **Step 1: Write failing normalization test**

```javascript
import test from "node:test";
import assert from "node:assert/strict";
import { normalizeMilk } from "./normalize.mjs";

test("normalizes bullish Milk output", () => {
  const result = normalizeMilk("BTCUSDT", "spot", {
    score: { score: 0.6, probability: 0.8, confidence: 63, validation: {} },
    projection: { intervalReturns: { p50: 0.04 } }
  }, 1000);
  assert.equal(result.side, "long");
  assert.equal(result.confidence, 0.63);
});
```

- [ ] **Step 2: Implement the Node worker**

Read `TARSKY_MILK_TA_PATH`, import the module using `pathToFileURL`, call
`TA.trainedForecast(closes, highs, lows, volumes, horizon)`, and emit one
normalized response. The worker must never write under the Milk root.

- [ ] **Step 3: Implement the Python adapter**

The adapter serializes Tarsky candles, maps a 15-minute horizon to 16 bars by
default, validates the response as `AgentSignal`, and returns abstention for
insufficient history.

- [ ] **Step 4: Add Milk adapter fixture**

Add a `milk_adapter` fixture backed by a fake worker response. A separately
marked integration test may launch Node only when `TARSKY_MILK_TA_PATH`
exists.

- [ ] **Step 5: Run and commit**

Run: `node --test workers/milk/normalize.test.mjs`

Run: `.\.venv\Scripts\python.exe -m pytest tests/agents/test_milk_adapter.py -q`

```powershell
git add workers/milk src/tarsky/agents/adapters/milk.py tests/agents/test_milk_adapter.py
git commit -m "feat: connect Milk as a Tarsky engine"
```

### Task 3: Add the Blitz Engine

**Files:**
- Create: `workers/python/blitz_worker.py`
- Create: `src/tarsky/agents/adapters/blitz.py`
- Modify: `tests/conftest.py`
- Create: `tests/agents/test_blitz_adapter.py`

- [ ] **Step 1: Write failing adapter test**

```python
async def test_blitz_adapter_normalizes_dynamic_bybit_symbol(blitz_adapter, request_factory):
    signal = await blitz_adapter.evaluate(request_factory(symbol="DOGEUSDT"))
    assert signal.agent_id == "blitz"
    assert signal.symbol == "DOGEUSDT"
    assert 0 <= signal.confidence <= 1
```

- [ ] **Step 2: Implement worker import isolation**

Load `Blitz/blitz_trader.py` with `importlib.util.spec_from_file_location`.
Construct native `Candle` and `Asset` values from the request, run the existing
component plugins, call `combine_signals`, and normalize the resulting
`ForecastRecord`. Do not call Blitz market-fetch or output-writing functions.

- [ ] **Step 3: Add Blitz adapter fixture**

Add a `blitz_adapter` fixture that points at the configured Blitz source and
uses deterministic candle history from `request_factory`.

- [ ] **Step 4: Run and commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/agents/test_blitz_adapter.py -q`

```powershell
git add workers/python/blitz_worker.py src/tarsky/agents/adapters/blitz.py tests/agents/test_blitz_adapter.py
git commit -m "feat: connect Blitz as a Tarsky engine"
```

### Task 4: Add the Krieg Engine

**Files:**
- Create: `workers/python/krieg_worker.py`
- Create: `src/tarsky/agents/adapters/krieg.py`
- Modify: `tests/conftest.py`
- Create: `tests/agents/test_krieg_adapter.py`

- [ ] **Step 1: Write failing mocked-Kronos test**

```python
async def test_krieg_worker_reuses_loaded_model(krieg_worker, request_factory):
    await krieg_worker.evaluate(request_factory(symbol="BTCUSDT"))
    await krieg_worker.evaluate(request_factory(symbol="ETHUSDT"))
    assert krieg_worker.model_load_count == 1
```

- [ ] **Step 2: Implement persistent Kronos worker**

Load Krieg and Kronos once at process startup. Convert request candles to
Krieg's frame format, invoke its existing forecast-decision path, and normalize
direction, confidence, expected return, and suggested stop/target distances.
Return `capacity` abstention when its bounded queue is full.

- [ ] **Step 3: Add mocked Krieg fixture**

Add `krieg_worker` with a fake model loader and predictor so the test proves
single-load behavior without downloading model weights.

- [ ] **Step 4: Run and commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/agents/test_krieg_adapter.py -q`

```powershell
git add workers/python/krieg_worker.py src/tarsky/agents/adapters/krieg.py tests/agents/test_krieg_adapter.py
git commit -m "feat: connect Krieg as a Tarsky engine"
```

### Task 5: Add Original and Learning TARS Engines

**Files:**
- Create: `workers/python/tars_worker.py`
- Create: `src/tarsky/agents/adapters/tars.py`
- Modify: `tests/conftest.py`
- Create: `tests/agents/test_tars_adapter.py`

- [ ] **Step 1: Write failing mode-isolation tests**

```python
async def test_original_and_learning_tars_are_distinct_engines(tars_adapter, request_factory):
    original = await tars_adapter("original").evaluate(request_factory())
    learning = await tars_adapter("learning").evaluate(request_factory())
    assert original.agent_id == "tars-original"
    assert learning.agent_id == "tars-learning"
```

- [ ] **Step 2: Implement TARS worker**

Load TARS modules from `TARSKY_TARS_ROOT`. Build a temporary Tarsky-owned state
directory per worker. Invoke the existing deterministic/core analysis path with
learning disabled or enabled according to the worker mode. Normalize buy,
sell, hold, confidence, leverage context, and reasons. Timeouts and missing
model-provider dependencies become abstentions.

- [ ] **Step 3: Add TARS fixtures**

Add a `tars_adapter` factory that creates original and learning modes against
a temporary Tarsky-owned runtime directory.

- [ ] **Step 4: Run and commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/agents/test_tars_adapter.py -q`

```powershell
git add workers/python/tars_worker.py src/tarsky/agents/adapters/tars.py tests/agents/test_tars_adapter.py
git commit -m "feat: connect both TARS engines"
```

### Task 6: Track Regime-Specific Engine Performance

**Files:**
- Create: `src/tarsky/agents/performance.py`
- Modify: `src/tarsky/persistence/tables.py`
- Modify: `src/tarsky/persistence/repositories.py`
- Modify: `tests/conftest.py`
- Create: `tests/agents/test_performance.py`

- [ ] **Step 1: Write failing shrinkage test**

```python
def test_small_sample_weight_shrinks_to_neutral(performance_service):
    performance_service.record(agent_id="milk", samples=3, net_return=0.40)
    weight = performance_service.weight_for("milk", context_factory())
    assert 0.9 <= weight <= 1.1
```

- [ ] **Step 2: Implement performance windows**

Persist resolved signal outcomes by agent version, category, liquidity tier,
4-hour regime, and direction. Calculate the documented weighted score and use
Bayesian shrinkage:

```python
shrunk = (samples * observed + 30 * neutral) / (samples + 30)
```

Normalize qualified engine weights to sum to one.

- [ ] **Step 3: Add performance fixtures**

Add `performance_service` with an in-memory repository and `context_factory`
covering category, liquidity tier, regime, and direction.

- [ ] **Step 4: Run and commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/agents/test_performance.py -q`

```powershell
git add src/tarsky/agents/performance.py src/tarsky/persistence tests/agents/test_performance.py
git commit -m "feat: score agent performance by regime"
```

### Task 7: Implement Per-Pair Selection and Ensemble Consensus

**Files:**
- Create: `src/tarsky/agents/selector.py`
- Modify: `tests/conftest.py`
- Create: `tests/agents/test_selector.py`
- Modify: `src/tarsky/services/trader.py`

- [ ] **Step 1: Write failing selection tests**

```python
def test_dominant_qualified_engine_is_selected_alone(selector, signal_factory):
    result = selector.select(
        [
            signal_factory("milk", "long", 0.8),
            signal_factory("krieg", "long", 0.6),
        ],
        weights={"milk": 0.8, "krieg": 0.2},
        sample_counts={"milk": 50, "krieg": 50},
    )
    assert result.selected_engine_ids == ["milk"]


def test_conflicting_weighted_votes_can_abstain(selector, signal_factory):
    result = selector.select(
        [
            signal_factory("milk", "long", 0.7),
            signal_factory("krieg", "short", 0.7),
        ],
        weights={"milk": 0.5, "krieg": 0.5},
        sample_counts={"milk": 40, "krieg": 40},
    )
    assert result.side == "flat"
```

- [ ] **Step 2: Implement selector**

Use a 30-signal qualification floor, configurable dominance margin, 60%
directional consensus, confidence-weighted votes, and equal-weight cold start.
Record selected engine ids, weights, dissent, abstentions, and final confidence.

- [ ] **Step 3: Add selector fixture**

Add a `selector` fixture using the design defaults: 30 resolved signals,
60% weighted directional consensus, and a 15-point dominance margin.

- [ ] **Step 4: Replace fixture gateway**

Update `TraderService` to request all enabled engines, call the selector, and
persist each native signal plus the final decision.

- [ ] **Step 5: Run and commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/agents tests/services -q`

```powershell
git add src/tarsky/agents/selector.py src/tarsky/services/trader.py tests
git commit -m "feat: select the best engine per market cycle"
```

### Task 8: Prove Existing Agent Source Is Unchanged

**Files:**
- Create: `scripts/capture_agent_fingerprints.py`
- Create: `scripts/verify_agent_fingerprints.py`
- Create: `config/agents.example.json`
- Create: `tests/security/test_agent_source_guard.py`

- [ ] **Step 1: Implement manifests and hashing**

The manifest stores agent id, root path, entrypoint, runtime, and excluded
generated directories. Hash tracked source extensions only:

```python
SOURCE_SUFFIXES = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".json", ".toml"}
```

Capture SHA-256 by relative path before integration tests and compare after.

- [ ] **Step 2: Add guard test**

```python
from pathlib import Path

from scripts.verify_agent_fingerprints import load_manifest, verify_fingerprints


def test_agent_source_fingerprints_match():
    agents = load_manifest(Path("config/agents.json"))
    assert verify_fingerprints(Path("data/agent-source-fingerprints.json"), agents) == []
```

- [ ] **Step 3: Run all engine verification**

Run: `node --test workers/milk/normalize.test.mjs`

Run: `.\.venv\Scripts\python.exe -m pytest tests/agents tests/security -q`

Expected: all tests pass and no source differences are reported.

- [ ] **Step 4: Commit**

```powershell
git add scripts config tests/security
git commit -m "test: guard existing agent source trees"
```
