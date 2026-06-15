import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowClockwise,
  ChartLineUp,
  CheckCircle,
  CirclesFour,
  Database,
  Eye,
  EyeSlash,
  Gauge,
  Lightning,
  LinkSimple,
  Play,
  PlugsConnected,
  Pulse,
  ShieldCheck,
  SlidersHorizontal,
  Stop,
  Trash,
  TrendDown,
  Warning,
} from "@phosphor-icons/react";

import { api } from "./api";
import { DemoPanel } from "./DemoPanel";
import {
  clearBrowserCredentials,
  clearDemoCredentials,
  loadBrowserCredentials,
  loadDemoCredentials,
  preferredExchangeMode,
  saveBrowserCredentials,
  saveDemoCredentials,
} from "./credentials";
import {
  startTarskyControl,
  stopTarskyControl,
} from "./runControl";

const ENGINE_LABELS = {
  milk: "Milk",
  krieg: "Krieg",
  blitz: "Blitz",
  original_tars: "Original TARS",
  learning_tars: "Learning TARS",
};

const DEFAULT_ENGINES = Object.keys(ENGINE_LABELS);
const EMPTY_CREDENTIALS = {
  environment: "mainnet",
  account_type: "UNIFIED",
  api_key: "",
  secret: "",
};
const EMPTY_DEMO_CREDENTIALS = {
  api_key: "",
  secret: "",
};

function formatMoney(value) {
  const parsed = Number(value || 0);
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 2,
  }).format(parsed);
}

function titleCase(value) {
  return String(value || "")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function StatusPill({ state = "idle" }) {
  const label =
    state === "running"
      ? "Running"
      : state === "analysis"
        ? "Analysis only"
        : titleCase(state);
  return <span className={`status-pill status-${state}`}>{label}</span>;
}

function MetricCard({ icon: Icon, label, value, note, tone = "neutral" }) {
  return (
    <article className={`metric-card tone-${tone}`}>
      <div className="metric-icon">
        <Icon size={19} weight="duotone" />
      </div>
      <div>
        <span>{label}</span>
        <strong>{value}</strong>
        <small>{note}</small>
      </div>
    </article>
  );
}

function EngineToggle({ engineId, enabled, health, disabled, onToggle }) {
  return (
    <button
      className={`engine-toggle ${enabled ? "selected" : ""}`}
      type="button"
      disabled={disabled}
      onClick={() => onToggle(engineId, !enabled)}
      aria-pressed={enabled}
    >
      <span className={`health-dot health-${health || "starting"}`} />
      <span>
        <strong>{ENGINE_LABELS[engineId]}</strong>
        <small>{enabled ? "Enabled" : "Standby"} / {health || "not started"}</small>
      </span>
      <span className="toggle-track" aria-hidden="true">
        <span />
      </span>
    </button>
  );
}

export function App() {
  const [preflight, setPreflight] = useState(null);
  const [dashboard, setDashboard] = useState({
    active_run: null,
    portfolio: null,
    positions: [],
    engines: {},
  });
  const [enabledEngines, setEnabledEngines] = useState(DEFAULT_ENGINES);
  const [lastCycle, setLastCycle] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [showSecret, setShowSecret] = useState(false);
  const [connection, setConnection] = useState(null);
  const [demoConnection, setDemoConnection] = useState(null);
  const [demoStatus, setDemoStatus] = useState(null);
  const [exchangeMode, setExchangeMode] = useState(
    () => preferredExchangeMode(),
  );
  const [credentials, setCredentials] = useState(
    () => loadBrowserCredentials() || EMPTY_CREDENTIALS,
  );
  const [demoCredentials, setDemoCredentials] = useState(
    () => loadDemoCredentials() || EMPTY_DEMO_CREDENTIALS,
  );
  const [config, setConfig] = useState({
    budget_mode: "portfolio",
    amount: "10000",
    max_leverage: "5",
    daily_loss_pct: "3",
    weighting: "performance",
    engine_selection: "adaptive",
    market_selection: "autonomous",
  });

  const refresh = useCallback(async () => {
    const [nextPreflight, nextDashboard, nextDemoStatus] = await Promise.all([
      api.preflight(),
      api.dashboard(),
      api.demoStatus(),
    ]);
    setPreflight(nextPreflight);
    setDashboard(nextDashboard);
    setDemoStatus(nextDemoStatus);
    if (nextDashboard.active_run?.config?.engine_ids) {
      setEnabledEngines(nextDashboard.active_run.config.engine_ids);
    }
  }, []);

  useEffect(() => {
    refresh().catch((nextError) => setError(nextError.message));
    const timer = window.setInterval(() => {
      refresh().catch(() => {});
    }, 5000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const activeRun = dashboard.active_run;
  const portfolio = dashboard.portfolio;
  const isRunning = activeRun?.status === "running";
  const demoAutonomous = Boolean(demoStatus?.automation?.active);
  const engineHealth = dashboard.engines || {};
  const positions = dashboard.positions || [];
  const isDemoMode = exchangeMode === "demo";
  const runStatus = isDemoMode
    ? demoAutonomous
      ? "running"
      : isRunning
        ? "analysis"
        : "idle"
    : activeRun?.status || "idle";
  const needsDemoAutonomy = isDemoMode && !demoAutonomous;
  const showStartControl = !isRunning || needsDemoAutonomy;
  const selectedCredentials = isDemoMode ? demoCredentials : credentials;
  const selectedConnection = isDemoMode ? demoConnection : connection;

  const exposurePct = useMemo(() => {
    if (!portfolio?.equity) return 0;
    return Math.min(100, (Number(portfolio.gross_exposure) / Number(portfolio.equity)) * 100);
  }, [portfolio]);

  async function perform(action, callback) {
    setBusy(action);
    setError("");
    try {
      await callback();
      await refresh();
    } catch (nextError) {
      setError(nextError.message);
    } finally {
      setBusy("");
    }
  }

  function updateConfig(field, value) {
    setConfig((current) => ({ ...current, [field]: value }));
  }

  function updateCredentials(field, value) {
    if (isDemoMode) {
      setDemoCredentials((current) => ({ ...current, [field]: value }));
      setDemoConnection(null);
    } else {
      setCredentials((current) => ({ ...current, [field]: value }));
      setConnection(null);
    }
  }

  async function connectBybit() {
    setBusy("connect");
    setError("");
    try {
      if (isDemoMode) {
        const result = await api.verifyBybitDemo(demoCredentials);
        saveDemoCredentials(demoCredentials);
        setDemoConnection(result);
      } else {
        const nextCredentials = {
          ...credentials,
          environment: exchangeMode,
        };
        const result = await api.verifyBybit(nextCredentials);
        saveBrowserCredentials(nextCredentials);
        setCredentials(nextCredentials);
        setConnection(result);
      }
    } catch (nextError) {
      if (isDemoMode) setDemoConnection(null);
      else setConnection(null);
      setError(nextError.message);
    } finally {
      setBusy("");
    }
  }

  function disconnectBybit() {
    if (isDemoMode) {
      clearDemoCredentials();
      setDemoCredentials(EMPTY_DEMO_CREDENTIALS);
      setDemoConnection(null);
    } else {
      clearBrowserCredentials();
      setCredentials({
        ...EMPTY_CREDENTIALS,
        environment: exchangeMode,
      });
      setConnection(null);
    }
    setShowSecret(false);
  }

  function selectDemoConnection() {
    setExchangeMode("demo");
    setShowSecret(false);
    window.requestAnimationFrame(() => {
      document.getElementById("exchange")?.scrollIntoView({
        behavior: "smooth",
        block: "start",
      });
    });
  }

  function toggleBeforeStart(engineId) {
    setEnabledEngines((current) =>
      current.includes(engineId)
        ? current.filter((item) => item !== engineId)
        : [...current, engineId],
    );
  }

  async function toggleDuringRun(engineId, enabled) {
    setEnabledEngines((current) =>
      enabled
        ? [...new Set([...current, engineId])]
        : current.filter((item) => item !== engineId),
    );
    try {
      await api.toggleEngine(engineId, enabled);
      await refresh();
    } catch (nextError) {
      setError(nextError.message);
      await refresh();
    }
  }

  async function startTarsky() {
    return startTarskyControl({
      client: api,
      demoMode: isDemoMode,
      demoCredentials,
      config,
      enabledEngines,
      confirmDemo: (message) => window.confirm(message),
    });
  }

  async function stopTarsky() {
    return stopTarskyControl({
      client: api,
      demoAutonomous,
    });
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-card">
          <div className="brand-mark">T</div>
          <div>
            <span>AUTONOMOUS TRADING</span>
            <strong>Tarsky</strong>
          </div>
        </div>

        <nav aria-label="Tarsky sections">
          <a className="nav-item active" href="#control">
            <CirclesFour size={19} weight="fill" />
            Control room
          </a>
          <a className="nav-item" href="#portfolio">
            <ChartLineUp size={19} />
            Portfolio
          </a>
          <a className="nav-item" href="#exchange">
            <PlugsConnected size={19} />
            Exchange
          </a>
          <a className="nav-item" href="#demo-trading">
            <ShieldCheck size={19} />
            Demo trading
          </a>
          <a className="nav-item" href="#engines">
            <Lightning size={19} />
            Agent engines
          </a>
          <a className="nav-item" href="#risk">
            <ShieldCheck size={19} />
            Risk system
          </a>
        </nav>

        <div className="sidebar-spacer" />
        <div className="mode-card">
          <span>EXECUTION MODE</span>
          <strong>{demoConnection ? "Paper + Demo" : "Paper"}</strong>
          <small>Mainnet orders remain unavailable</small>
        </div>
        <div className="availability">
          <span className="health-dot health-ready" />
          <div>
            <small>System availability</small>
            <strong>{preflight?.ready ? "Ready" : "Checking"}</strong>
          </div>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar" id="control">
          <div>
            <span className="eyebrow">MULTI-AGENT PAPER + DEMO EXECUTION</span>
            <h1>Tarsky Control Room</h1>
            <p>
              Autonomous pair selection, engine consensus, and portfolio risk
              on Bybit market data, with guarded execution available only in
              Bybit Demo Trading.
            </p>
          </div>
          <div className="topbar-actions">
            <button className="icon-button" type="button" onClick={refresh} aria-label="Refresh dashboard">
              <ArrowClockwise size={20} />
            </button>
            <StatusPill state={runStatus} />
            {showStartControl ? (
              <button
                className="primary-button"
                type="button"
                disabled={busy || enabledEngines.length === 0}
                onClick={() => perform("start", startTarsky)}
              >
                <Play size={18} weight="fill" />
                {busy === "start"
                  ? "Starting"
                  : needsDemoAutonomy
                    ? "Run Tarsky Demo"
                    : "Run Tarsky"}
              </button>
            ) : (
              <button
                className="secondary-button"
                type="button"
                disabled={busy}
                onClick={() => perform("stop", stopTarsky)}
              >
                <Stop size={18} weight="fill" />
                Stop
              </button>
            )}
          </div>
        </header>

        {error ? (
          <div className="alert error-alert" role="alert">
            <Warning size={20} weight="fill" />
            <span>{error}</span>
            <button type="button" onClick={() => setError("")}>Dismiss</button>
          </div>
        ) : null}

        <section className="metrics-grid" id="portfolio">
          <MetricCard
            icon={Gauge}
            label="Marked equity"
            value={formatMoney(portfolio?.equity || config.amount)}
            note="paper ledger"
            tone="accent"
          />
          <MetricCard
            icon={Pulse}
            label="Open positions"
            value={portfolio?.open_position_count ?? 0}
            note={`${portfolio?.open_position_count ?? 0} of 8 slots`}
          />
          <MetricCard
            icon={ChartLineUp}
            label="Gross exposure"
            value={formatMoney(portfolio?.gross_exposure || 0)}
            note={`${exposurePct.toFixed(1)}% of equity`}
          />
          <MetricCard
            icon={TrendDown}
            label="Daily realized"
            value={formatMoney(portfolio?.daily_realized_pnl || 0)}
            note={`${portfolio?.drawdown_pct || 0}% drawdown`}
            tone={Number(portfolio?.daily_realized_pnl || 0) < 0 ? "danger" : "positive"}
          />
          <MetricCard
            icon={Database}
            label="Eligible universe"
            value={lastCycle?.universe_count ?? "--"}
            note={lastCycle ? `${lastCycle.candidates.length} ranked` : "awaiting scan"}
          />
          <MetricCard
            icon={CheckCircle}
            label="Orders this cycle"
            value={lastCycle?.orders_created ?? 0}
            note="idempotent paper fills"
            tone="positive"
          />
        </section>

        <section className="panel connection-panel" id="exchange">
          <div className="panel-heading">
            <div>
              <span className="eyebrow">EXCHANGE CONNECTION</span>
              <h2>Connect Bybit</h2>
            </div>
            <span
              className={`status-pill ${
                selectedConnection ? "status-ready" : "status-idle"
              }`}
            >
              {selectedConnection ? "Connected" : "Browser local"}
            </span>
          </div>

          <div className="connection-layout">
            <div className="connection-form">
              <div className="form-grid connection-fields">
                <label>
                  Exchange
                  <select value="bybit" disabled>
                    <option value="bybit">Bybit</option>
                  </select>
                </label>
                <label>
                  Environment
                  <select
                    value={exchangeMode}
                    onChange={(event) => {
                      const mode = event.target.value;
                      setExchangeMode(mode);
                      if (mode !== "demo") {
                        setCredentials((current) => ({
                          ...current,
                          environment: mode,
                        }));
                      }
                      setShowSecret(false);
                    }}
                  >
                    <option value="mainnet">Mainnet read-only</option>
                    <option value="testnet">Testnet read-only</option>
                    <option value="demo">Bybit Demo Trading</option>
                  </select>
                </label>
                <label>
                  Account type
                  <select value={credentials.account_type} disabled>
                    <option value="UNIFIED">Unified account</option>
                  </select>
                </label>
                <label>
                  API key
                  <input
                    autoComplete="off"
                    spellCheck="false"
                    value={selectedCredentials.api_key}
                    onChange={(event) =>
                      updateCredentials("api_key", event.target.value.trim())
                    }
                    placeholder="Paste Bybit API key"
                  />
                </label>
                <label className="secret-field">
                  API secret
                  <div className="secret-input">
                    <input
                      autoComplete="new-password"
                      spellCheck="false"
                      type={showSecret ? "text" : "password"}
                      value={selectedCredentials.secret}
                      onChange={(event) =>
                        updateCredentials("secret", event.target.value.trim())
                      }
                      placeholder="Paste Bybit API secret"
                    />
                    <button
                      className="secret-toggle"
                      type="button"
                      onClick={() => setShowSecret((current) => !current)}
                      aria-label={showSecret ? "Hide API secret" : "Show API secret"}
                    >
                      {showSecret ? <EyeSlash size={18} /> : <Eye size={18} />}
                    </button>
                  </div>
                </label>
              </div>

              <div className="connection-actions">
                <button
                  className="primary-button"
                  type="button"
                  disabled={
                    Boolean(busy) ||
                    !selectedCredentials.api_key ||
                    !selectedCredentials.secret
                  }
                  onClick={connectBybit}
                >
                  <LinkSimple size={18} weight="bold" />
                  {busy === "connect"
                    ? "Verifying"
                    : selectedConnection
                      ? "Refresh connection"
                      : isDemoMode
                        ? "Connect Bybit Demo"
                        : "Connect Bybit"}
                </button>
                <button
                  className="secondary-button"
                  type="button"
                  disabled={Boolean(busy)}
                  onClick={disconnectBybit}
                >
                  <Trash size={17} />
                  Clear browser credentials
                </button>
              </div>
            </div>

            <aside className="connection-summary">
              {selectedConnection ? (
                <>
                  <div className="connection-status">
                    <CheckCircle size={24} weight="fill" />
                    <div>
                      <span>AUTHENTICATED</span>
                      <strong>
                        Bybit {titleCase(selectedConnection.environment)}
                        {selectedConnection.key_hint
                          ? ` ${selectedConnection.key_hint}`
                          : ""}
                      </strong>
                    </div>
                  </div>
                  <dl>
                    <div>
                      <dt>Account type</dt>
                      <dd>{selectedConnection.account_type}</dd>
                    </div>
                    <div>
                      <dt>Total equity</dt>
                      <dd>{formatMoney(selectedConnection.total_equity)}</dd>
                    </div>
                    <div>
                      <dt>Available balance</dt>
                      <dd>{formatMoney(selectedConnection.available_balance)}</dd>
                    </div>
                  </dl>
                </>
              ) : (
                <div className="connection-empty">
                  <PlugsConnected size={30} weight="duotone" />
                  <strong>No authenticated account yet</strong>
                  <span>
                    {isDemoMode
                      ? "Switch into Demo Trading on Bybit, create a dedicated demo key, then connect it here."
                      : "Paper trading still works with public mainnet data. Connect to verify account access and balances."}
                  </span>
                </div>
              )}
              <div className="credential-policy">
                <ShieldCheck size={20} weight="duotone" />
                <span>
                  {isDemoMode
                    ? "Demo keys are saved under a separate browser-local slot and sent only to api-demo.bybit.com for authorized requests."
                    : "Saved only in this browser profile. Read-only credentials are used transiently for verification and are not written to Tarsky storage."}
                </span>
              </div>
            </aside>
          </div>
        </section>

        <DemoPanel
          credentials={demoCredentials}
          connected={Boolean(demoConnection)}
          isRunning={isRunning}
          maxLeverage={config.max_leverage}
          dailyLossPct={config.daily_loss_pct}
          engineIds={enabledEngines}
          weighting={config.weighting}
          exchangeMode={exchangeMode}
          onError={setError}
          onSelectDemo={selectDemoConnection}
          onStarted={refresh}
        />

        <div className="content-grid">
          <section className="panel run-panel">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">MISSION SETUP</span>
                <h2>Autonomous run</h2>
              </div>
              <StatusPill state={preflight?.ready ? "ready" : "starting"} />
            </div>

            <div className="form-grid">
              <label>
                Budget mode
                <select
                  value={config.budget_mode}
                  disabled={isRunning}
                  onChange={(event) => updateConfig("budget_mode", event.target.value)}
                >
                  <option value="portfolio">Total portfolio budget</option>
                  <option value="fixed">Fixed amount per trade</option>
                </select>
              </label>
              <label>
                Amount
                <div className="input-prefix">
                  <span>USDT</span>
                  <input
                    aria-label="Amount"
                    inputMode="decimal"
                    value={config.amount}
                    disabled={isRunning}
                    onChange={(event) => updateConfig("amount", event.target.value)}
                  />
                </div>
              </label>
              <label>
                Maximum leverage
                <div className="input-suffix">
                  <input
                    inputMode="decimal"
                    value={config.max_leverage}
                    disabled={isRunning}
                    onChange={(event) => updateConfig("max_leverage", event.target.value)}
                  />
                  <span>x</span>
                </div>
              </label>
              <label>
                Daily loss stop
                <div className="input-suffix">
                  <input
                    inputMode="decimal"
                    value={config.daily_loss_pct}
                    disabled={isRunning}
                    onChange={(event) => updateConfig("daily_loss_pct", event.target.value)}
                  />
                  <span>%</span>
                </div>
              </label>
            </div>

            <div className="segmented-row">
              <div>
                <span>Engine weighting</span>
                <div className="segmented-control">
                  {["performance", "equal"].map((mode) => (
                    <button
                      key={mode}
                      type="button"
                      disabled={isRunning}
                      className={config.weighting === mode ? "active" : ""}
                      onClick={() => updateConfig("weighting", mode)}
                    >
                      {mode === "performance" ? "Performance weighted" : "Equal weight"}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <span>Market selection</span>
                <div className="segmented-control">
                  <button className="active" type="button" disabled>
                    Autonomous
                  </button>
                  <button type="button" disabled>
                    Manual
                  </button>
                </div>
              </div>
            </div>

            <div className="run-note">
              <ShieldCheck size={20} weight="duotone" />
              <div>
                <strong>15-minute execution / 4-hour regime confirmation</strong>
                <span>Central risk owns sizing, leverage, stops, targets, and emergency exits.</span>
              </div>
            </div>
          </section>

          <section className="panel engine-panel" id="engines">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">SELECTABLE WORKERS</span>
                <h2>Agent engines</h2>
              </div>
              <span className="count-badge">{enabledEngines.length} enabled</span>
            </div>
            <div className="engine-list">
              {DEFAULT_ENGINES.map((engineId) => (
                <EngineToggle
                  key={engineId}
                  engineId={engineId}
                  enabled={enabledEngines.includes(engineId)}
                  health={engineHealth[engineId]}
                  disabled={Boolean(busy)}
                  onToggle={isRunning ? toggleDuringRun : toggleBeforeStart}
                />
              ))}
            </div>
            <p className="panel-footnote">
              Changes during a run take effect on the next closed 15-minute cycle.
            </p>
          </section>
        </div>

        <section className="panel positions-panel">
          <div className="panel-heading">
            <div>
              <span className="eyebrow">CENTRAL PAPER PORTFOLIO</span>
              <h2>Open positions</h2>
            </div>
            <div className="panel-actions">
              <button
                className="secondary-button"
                type="button"
                disabled={!isRunning || busy}
                onClick={() =>
                  perform("cycle", async () => {
                    const result = await api.runOnce();
                    setLastCycle(result);
                  })
                }
              >
                <ArrowClockwise size={17} />
                {busy === "cycle" ? "Scanning" : "Run cycle now"}
              </button>
              <button
                className="danger-button"
                type="button"
                disabled={!isRunning || busy}
                onClick={() => perform("kill", api.emergencyStop)}
              >
                <Warning size={17} weight="fill" />
                Emergency stop
              </button>
            </div>
          </div>

          {positions.length ? (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Market</th>
                    <th>Side</th>
                    <th>Engine selection</th>
                    <th>Entry / Mark</th>
                    <th>Leverage</th>
                    <th>Unrealized PnL</th>
                    <th>Stop / Target</th>
                  </tr>
                </thead>
                <tbody>
                  {positions.map((position) => (
                    <tr key={position.id}>
                      <td>
                        <strong>{position.symbol}</strong>
                        <small>{position.category === "linear" ? "USDT Perpetual" : "Spot"} / Paper</small>
                      </td>
                      <td><span className={`side-chip side-${position.side}`}>{titleCase(position.side)}</span></td>
                      <td>{position.selected_engine_ids.map((id) => ENGINE_LABELS[id] || id).join(", ")}</td>
                      <td>{position.entry_price} / {position.mark_price}</td>
                      <td>{position.leverage}x</td>
                      <td className={Number(position.unrealized_pnl) >= 0 ? "positive-text" : "danger-text"}>
                        {formatMoney(position.unrealized_pnl)}
                      </td>
                      <td>{position.stop_price || "--"} / {position.target_price || "--"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty-state">
              <Pulse size={34} weight="duotone" />
              <strong>No open paper positions</strong>
              <span>Tarsky will populate this table after an approved engine consensus and risk decision.</span>
            </div>
          )}
        </section>

        <section className="bottom-grid">
          <article className="panel candidates-panel">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">PAIR INTELLIGENCE</span>
                <h2>Latest candidate set</h2>
              </div>
              <span className="count-badge">{lastCycle?.candidates.length || 0} / 25</span>
            </div>
            {lastCycle?.candidates.length ? (
              <div className="candidate-grid">
                {lastCycle.candidates.map((candidate, index) => (
                  <div className="candidate-row" key={`${candidate.category}-${candidate.symbol}`}>
                    <span className="rank">{String(index + 1).padStart(2, "0")}</span>
                    <strong>{candidate.symbol}</strong>
                    <span>{candidate.category === "linear" ? "Perpetual" : "Spot"}</span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="empty-compact">Run a cycle to display the ranked market set.</div>
            )}
          </article>

          <article className="panel risk-panel" id="risk">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">HARD GUARDRAILS</span>
                <h2>Risk posture</h2>
              </div>
              <ShieldCheck size={24} weight="duotone" />
            </div>
            <div className="risk-list">
              <div><span>Mainnet execution</span><strong>Unavailable</strong></div>
              <div><span>Demo execution</span><strong>Preview + confirmation</strong></div>
              <div><span>Daily loss stop</span><strong>{activeRun?.config?.daily_loss_pct || config.daily_loss_pct}%</strong></div>
              <div><span>Maximum leverage</span><strong>{activeRun?.config?.max_leverage || config.max_leverage}x adaptive</strong></div>
              <div><span>Position exits</span><strong>Continuous monitor</strong></div>
              <div><span>Data staleness</span><strong>Blocks new entries</strong></div>
            </div>
            <div className="safety-seal">
              <SlidersHorizontal size={20} />
              <span>
                Credentials stay browser-local. The only private order route is
                pinned to Bybit Demo Trading.
              </span>
            </div>
          </article>
        </section>
      </main>
    </div>
  );
}
