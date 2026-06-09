# Tarsky Dashboard and Deployment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver a clear local dashboard for configuring and observing Tarsky, then package the same paper-trading system for resilient 24/7 cloud deployment.

**Architecture:** A Next.js web app consumes the FastAPI control plane and uses server-sent events for live portfolio, candidate, worker, and decision updates. Docker Compose provides local production parity with PostgreSQL; cloud configuration separates API/web and scheduler/engine workers while retaining a single active-run lease.

**Tech Stack:** Next.js, TypeScript, React, Tailwind CSS, Vitest, Playwright, Docker Compose, PostgreSQL, FastAPI.

---

### Task 1: Scaffold the Dashboard and Typed API Client

**Files:**
- Create: `web/package.json`
- Create: `web/tsconfig.json`
- Create: `web/next.config.mjs`
- Create: `web/app/layout.tsx`
- Create: `web/app/page.tsx`
- Create: `web/app/globals.css`
- Create: `web/lib/api.ts`
- Create: `web/lib/types.ts`
- Create: `web/tests/fixtures.ts`
- Create: `web/tests/api.test.ts`

- [ ] **Step 1: Write the failing API client test**

```typescript
import { describe, expect, it, vi } from "vitest";
import { getPreflight } from "../lib/api";

describe("getPreflight", () => {
  it("returns paper-only status", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({
      ok: true,
      json: async () => ({ executionMode: "paper", bybitEnvironment: "mainnet" }),
    })));
    await expect(getPreflight()).resolves.toMatchObject({ executionMode: "paper" });
  });
});
```

- [ ] **Step 2: Add Next.js and test configuration**

Use scripts:

```json
{
  "dependencies": {
    "next": "^15.3.0",
    "react": "^19.1.0",
    "react-dom": "^19.1.0"
  },
  "devDependencies": {
    "@playwright/test": "^1.52.0",
    "@testing-library/jest-dom": "^6.6.0",
    "@testing-library/react": "^16.3.0",
    "@types/node": "^22.15.0",
    "@types/react": "^19.1.0",
    "@types/react-dom": "^19.1.0",
    "jsdom": "^26.1.0",
    "typescript": "^5.8.0",
    "vitest": "^3.1.0"
  },
  "scripts": {
    "dev": "next dev -p 8801",
    "build": "next build",
    "start": "next start -p 8801",
    "test": "vitest run",
    "typecheck": "tsc --noEmit"
  }
}
```

- [ ] **Step 3: Implement typed fetch wrapper**

`web/lib/api.ts` must reject non-2xx responses with the backend's structured
error and expose `getPreflight`, `startRun`, `stopRun`, `killRun`, and
`getDashboard`.

- [ ] **Step 4: Add typed UI fixtures**

`web/tests/fixtures.ts` exports `positionFixture`, `dashboardFixture`, and
`preflightFixture`. Each returns a complete object matching `web/lib/types.ts`
and applies `Partial<T>` overrides.

- [ ] **Step 5: Run and commit**

Run: `cd web; npm install`

Run: `npm run test`

Run: `npm run typecheck`

```powershell
git add web
git commit -m "feat: scaffold Tarsky dashboard"
```

### Task 2: Build Run Configuration and Preflight

**Files:**
- Create: `web/components/run-config-form.tsx`
- Create: `web/components/preflight-panel.tsx`
- Create: `web/tests/run-config-form.test.tsx`
- Modify: `web/app/page.tsx`

- [ ] **Step 1: Write failing form behavior test**

```tsx
it("defaults to performance weighting and adaptive leverage", () => {
  render(<RunConfigForm onStart={vi.fn()} />);
  expect(screen.getByLabelText("Performance weighted")).toBeChecked();
  expect(screen.getByLabelText("Adaptive leverage")).toBeChecked();
  expect(screen.getByText(/mainnet data.*paper execution/i)).toBeVisible();
});
```

- [ ] **Step 2: Implement form**

Include budget mode, amount, maximum leverage, daily loss behavior, maximum
positions, enabled engines, weighting mode, filters, and Run. Do not render API
key fields or a live-mode toggle.

- [ ] **Step 3: Implement preflight**

Show Bybit REST/WebSocket, database, scheduler, and every engine worker as
`ready`, `degraded`, or `unavailable`. Run is disabled when the database,
market data, or all engines are unavailable.

- [ ] **Step 4: Run and commit**

Run: `cd web; npm run test; npm run typecheck`

```powershell
git add web
git commit -m "feat: configure and preflight Tarsky runs"
```

### Task 3: Build the Live Trading Dashboard

**Files:**
- Create: `web/components/portfolio-summary.tsx`
- Create: `web/components/positions-table.tsx`
- Create: `web/components/candidate-funnel.tsx`
- Create: `web/components/engine-leaderboard.tsx`
- Create: `web/components/decision-feed.tsx`
- Create: `web/components/risk-events.tsx`
- Create: `web/tests/dashboard.test.tsx`
- Modify: `web/app/page.tsx`

- [ ] **Step 1: Write failing dashboard test**

```tsx
it("shows which engine Tarsky selected for an open position", () => {
  render(<PositionsTable positions={[positionFixture({ selectedEngine: "krieg" })]} />);
  expect(screen.getByText("Krieg")).toBeVisible();
  expect(screen.getByText("USDT Perpetual")).toBeVisible();
  expect(screen.getByText("Paper")).toBeVisible();
});
```

- [ ] **Step 2: Implement dashboard surfaces**

Render run controls, equity, PnL, drawdown, exposure, positions, universe
counts, top 25, filter rejections, engine weights, selected engine, dissent,
risk blocks, orders, and audit events.

- [ ] **Step 3: Run and commit**

Run: `cd web; npm run test; npm run typecheck`

```powershell
git add web
git commit -m "feat: display autonomous paper trading state"
```

### Task 4: Add Server-Sent Events

**Files:**
- Create: `src/tarsky/events.py`
- Modify: `src/tarsky/api.py`
- Create: `tests/api/test_events.py`
- Create: `web/hooks/use-tarsky-events.ts`
- Create: `web/tests/events.test.ts`

- [ ] **Step 1: Write failing backend event test**

```python
def test_event_stream_emits_dashboard_update(client, event_bus):
    event_bus.publish("dashboard", {"equity": "10001"})
    with client.stream("GET", "/api/events") as response:
        assert "event: dashboard" in next(response.iter_text())
```

- [ ] **Step 2: Implement bounded event bus and SSE endpoint**

Each subscriber receives a bounded queue. Slow subscribers drop intermediate
dashboard refreshes but never drop risk or kill-switch events.

- [ ] **Step 3: Implement React hook**

The hook reconnects with exponential backoff and refreshes the dashboard after
`run`, `cycle`, `position`, `risk`, and `health` events.

- [ ] **Step 4: Run and commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/api/test_events.py -q`

Run: `cd web; npm run test; npm run typecheck`

```powershell
git add src/tarsky tests/api web
git commit -m "feat: stream Tarsky dashboard updates"
```

### Task 5: Add End-to-End Browser Verification

**Files:**
- Create: `web/playwright.config.ts`
- Create: `web/e2e/paper-run.spec.ts`
- Create: `scripts/start_local.ps1`

- [ ] **Step 1: Implement browser test**

```typescript
test("starts and stops one paper run", async ({ page }) => {
  await page.goto("http://127.0.0.1:8801");
  await expect(page.getByText("BYBIT MAINNET DATA / PAPER EXECUTION")).toBeVisible();
  await page.getByLabel("Amount").fill("10000");
  await page.getByRole("button", { name: "Run Tarsky" }).click();
  await expect(page.getByText("Running")).toBeVisible();
  await page.getByRole("button", { name: "Stop" }).click();
  await expect(page.getByText("Stopped")).toBeVisible();
});
```

- [ ] **Step 2: Implement local launcher**

The script starts FastAPI on `8800` and Next.js on `8801`, waits for both
health endpoints, and exits non-zero if either process fails.

- [ ] **Step 3: Run and commit**

Run: `cd web; npx playwright test`

```powershell
git add web/playwright.config.ts web/e2e scripts/start_local.ps1
git commit -m "test: verify Tarsky paper run in browser"
```

### Task 6: Add PostgreSQL and Docker Compose Parity

**Files:**
- Create: `Dockerfile.backend`
- Create: `web/Dockerfile`
- Create: `docker-compose.yml`
- Create: `.env.docker.example`
- Create: `tests/deployment/test_compose.py`

- [ ] **Step 1: Write failing Compose validation test**

```python
def test_compose_has_healthchecks_and_no_bybit_secrets():
    config = yaml.safe_load(Path("docker-compose.yml").read_text())
    assert {"db", "api", "worker", "web"} <= set(config["services"])
    for service in config["services"].values():
        assert "BYBIT_API_SECRET" not in str(service)
```

- [ ] **Step 2: Implement services**

- `db`: PostgreSQL with persistent volume and healthcheck.
- `api`: FastAPI control plane.
- `worker`: scheduler and engine workers with a single active-run lease.
- `web`: Next.js dashboard.

Mount configured existing-agent source paths read-only and map engine runtime
state to Tarsky-owned volumes.

- [ ] **Step 3: Validate and commit**

Run: `docker compose config`

Run: `.\.venv\Scripts\python.exe -m pytest tests/deployment/test_compose.py -q`

```powershell
git add Dockerfile.backend web/Dockerfile docker-compose.yml .env.docker.example tests/deployment
git commit -m "chore: package Tarsky for local production parity"
```

### Task 7: Add Cloud Security and Operations

**Files:**
- Create: `src/tarsky/auth.py`
- Create: `src/tarsky/observability.py`
- Create: `docs/deployment.md`
- Create: `docs/operations.md`
- Create: `tests/security/test_cloud_auth.py`
- Modify: `src/tarsky/api.py`

- [ ] **Step 1: Write failing auth test**

```python
def test_non_local_bind_requires_auth_secret(settings_factory):
    with pytest.raises(ValueError):
        settings_factory(bind_host="0.0.0.0", auth_secret=None)
```

- [ ] **Step 2: Implement cloud guards**

Require authentication and secure-cookie settings for non-loopback binds.
Expose `/metrics` without portfolio details, structured JSON logs, run-stall
alerts, worker health, stale-data alerts, and database backup instructions.

- [ ] **Step 3: Document recovery**

Document deployment, rollback, database restore, worker restart, daily-loss
reset, emergency stop, and proof that cloud deployment does not enable live
orders.

- [ ] **Step 4: Run and commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/security -q`

Run: `cd web; npm run build`

```powershell
git add src/tarsky docs tests/security web
git commit -m "feat: secure and document 24x7 deployment"
```

### Task 8: Final Verification

**Files:**
- Modify: `README.md`
- Create: `docs/verification.md`

- [ ] **Step 1: Run backend verification**

Run: `.\.venv\Scripts\python.exe -m pytest -q`

Expected: all tests pass.

- [ ] **Step 2: Run frontend verification**

Run: `cd web; npm run test; npm run typecheck; npm run build`

Expected: all commands pass.

- [ ] **Step 3: Run deployment and browser verification**

Run: `docker compose config`

Run: `cd web; npx playwright test`

Expected: Compose validates and the complete paper-run flow passes.

- [ ] **Step 4: Verify agent source fingerprints**

Run: `.\.venv\Scripts\python.exe scripts/verify_agent_fingerprints.py`

Expected: `No existing agent source changes detected.`

- [ ] **Step 5: Commit verification record**

```powershell
git add README.md docs/verification.md
git commit -m "docs: record Tarsky verification"
```
