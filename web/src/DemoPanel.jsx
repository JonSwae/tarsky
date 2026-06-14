import { useCallback, useEffect, useState } from "react";
import {
  ArrowClockwise,
  CheckCircle,
  Lightning,
  Play,
  ShieldCheck,
  Stop,
  Warning,
} from "@phosphor-icons/react";

import { api } from "./api";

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

export function demoAutonomyStartError({
  credentials,
  confirmed,
  engineIds,
}) {
  if (!credentials?.api_key || !credentials?.secret) {
    return "Paste a Bybit Demo API key and secret before starting autonomy.";
  }
  if (!confirmed) {
    return "Check the demo autonomy authorization box before starting.";
  }
  if (!engineIds?.length) {
    return "Select at least one agent before starting autonomy.";
  }
  return "";
}

function DemoMetric({ label, value, note, tone = "" }) {
  return (
    <div className={`demo-metric ${tone}`}>
      <span>{label}</span>
      <strong>{value}</strong>
      <small>{note}</small>
    </div>
  );
}

export function DemoPanel({
  credentials,
  connected,
  isRunning,
  maxLeverage,
  dailyLossPct,
  engineIds,
  weighting,
  exchangeMode,
  onError,
  onSelectDemo,
  onStarted,
}) {
  const [status, setStatus] = useState(null);
  const [monitor, setMonitor] = useState(null);
  const [preview, setPreview] = useState(null);
  const [execution, setExecution] = useState(null);
  const [busy, setBusy] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [controlMessage, setControlMessage] = useState("");

  const refreshStatus = useCallback(async () => {
    const next = await api.demoStatus();
    setStatus(next);
    if (next.automation?.last_monitor) {
      setMonitor(next.automation.last_monitor);
    }
    return next;
  }, []);

  useEffect(() => {
    refreshStatus().catch(() => {});
    const timer = window.setInterval(
      () => refreshStatus().catch(() => {}),
      5_000,
    );
    return () => window.clearInterval(timer);
  }, [refreshStatus]);

  async function previewCycle() {
    if (!connected) return;
    setBusy("preview");
    onError("");
    try {
      const nextMonitor = await api.monitorDemo(credentials);
      setMonitor(nextMonitor);
      if (nextMonitor.emergency_close) {
        await refreshStatus();
        return;
      }
      const nextPreview = await api.previewDemo(credentials, {
        max_positions: 5,
        max_leverage: String(maxLeverage || 5),
        default_stop_distance_pct: "2",
        reward_to_risk: "2",
        slippage_tolerance_pct: "1",
      });
      setPreview(nextPreview);
      setExecution(null);
      await refreshStatus();
    } catch (nextError) {
      onError(nextError.message);
    } finally {
      setBusy("");
    }
  }

  async function activate() {
    setBusy("activate");
    onError("");
    try {
      await api.activateDemo(credentials);
      await refreshStatus();
      const nextMonitor = await api.monitorDemo(credentials);
      setMonitor(nextMonitor);
    } catch (nextError) {
      onError(nextError.message);
    } finally {
      setBusy("");
    }
  }

  async function executePreview() {
    if (!preview || !confirmed) return;
    setBusy("execute");
    onError("");
    try {
      const result = await api.executeDemo(
        credentials,
        preview.id,
        true,
      );
      setExecution(result);
      setConfirmed(false);
      const nextMonitor = await api.monitorDemo(credentials);
      setMonitor(nextMonitor);
      await refreshStatus();
    } catch (nextError) {
      onError(nextError.message);
    } finally {
      setBusy("");
    }
  }

  async function emergencyStop() {
    setBusy("emergency");
    onError("");
    try {
      const result = autonomous
        ? await api.emergencyStopDemoAutonomy()
        : await api.emergencyStopDemo(credentials);
      setMonitor(result);
      setPreview(null);
      setConfirmed(false);
      await refreshStatus();
    } catch (nextError) {
      onError(nextError.message);
    } finally {
      setBusy("");
    }
  }

  async function startAutonomy() {
    const blocker = demoAutonomyStartError({
      credentials,
      confirmed,
      engineIds,
    });
    if (blocker) {
      setControlMessage(
        !credentials?.api_key || !credentials?.secret
          ? "No Bybit Demo key is loaded. The exchange form has been switched to Bybit Demo Trading; connect it there, then return and start."
          : blocker,
      );
      onError(blocker);
      if (!credentials?.api_key || !credentials?.secret) {
        onSelectDemo?.();
      }
      return;
    }
    setBusy("start-autonomy");
    setControlMessage(
      "Verifying Bybit Demo and transferring autonomy to the Tarsky server...",
    );
    onError("");
    try {
      await api.startDemoAutonomy(
        credentials,
        {
          max_positions: 5,
          max_leverage: String(maxLeverage || 5),
          default_stop_distance_pct: "2",
          reward_to_risk: "2",
          slippage_tolerance_pct: "1",
          daily_loss_pct: String(dailyLossPct || 3),
          engine_ids: engineIds,
          weighting,
        },
        true,
      );
      setConfirmed(false);
      await refreshStatus();
      await onStarted?.();
      setControlMessage(
        "Tarsky autonomy is running on the server. You may close this interface.",
      );
    } catch (nextError) {
      setControlMessage(nextError.message);
      onError(nextError.message);
    } finally {
      setBusy("");
    }
  }

  async function pauseAutonomy() {
    setBusy("pause-autonomy");
    setControlMessage("Pausing server autonomy...");
    onError("");
    try {
      await api.stopDemoAutonomy();
      await refreshStatus();
      setControlMessage("Tarsky autonomy is paused.");
    } catch (nextError) {
      setControlMessage(nextError.message);
      onError(nextError.message);
    } finally {
      setBusy("");
    }
  }

  const policy = status?.policy;
  const automation = status?.automation;
  const autonomous = Boolean(automation?.active);
  const hasCredentials = Boolean(
    credentials?.api_key && credentials?.secret,
  );
  const capital = monitor?.capital;
  const policyActive = policy?.status === "active";
  const targetProgress = Math.max(
    0,
    Math.min(100, Number(capital?.target_progress || 0) * 100),
  );
  const canOperate = connected && policyActive && isRunning;

  return (
    <section className="panel demo-panel" id="demo-trading">
      <div className="panel-heading demo-heading">
        <div>
          <span className="eyebrow">BYBIT DEMO EXECUTION</span>
          <h2>Guarded autonomous trading</h2>
          <p>
            Tarsky uses the selected agent families on USDT perpetuals,
            previews every batch, then manages only its own demo order lineage.
          </p>
        </div>
        <div className="demo-heading-actions">
          <span
            className={`status-pill ${
              autonomous
                ? "status-running"
                : policyActive
                  ? "status-ready"
                  : "status-idle"
            }`}
          >
            {autonomous
              ? "Autonomous"
              : policyActive
                ? "Policy active"
                : "Not activated"}
          </span>
          <button
            className="danger-button"
            type="button"
            disabled={(!connected && !autonomous) || Boolean(busy)}
            onClick={emergencyStop}
          >
            <Warning size={17} weight="fill" />
            {busy === "emergency" ? "Stopping" : "Demo emergency stop"}
          </button>
        </div>
      </div>

      {!connected ? (
        <div className="demo-gate">
          <ShieldCheck size={27} weight="duotone" />
          <div>
            <strong>
              {hasCredentials
                ? "Stored demo key is ready for authorization"
                : "Connect a Bybit Demo Trading key above"}
            </strong>
            <span>
              {hasCredentials
                ? "Start Tarsky autonomy will verify it directly with Bybit Demo Trading."
                : "Create the key while your Bybit account is switched into Demo Trading. Mainnet and testnet keys cannot authorize this panel."}
            </span>
          </div>
        </div>
      ) : null}

      <div className="demo-metrics-grid">
        <DemoMetric
          label="Total demo equity"
          value={formatMoney(capital?.total_equity || 100000)}
          note="live unified account"
          tone="accent"
        />
        <DemoMetric
          label="Protected reserve"
          value={formatMoney(capital?.protected_reserve || 90000)}
          note="$90,000 requested floor"
        />
        <DemoMetric
          label="Trading sleeve"
          value={formatMoney(capital?.gross_sleeve || 10000)}
          note="realized managed profit may expand it"
        />
        <DemoMetric
          label="Deployable now"
          value={formatMoney(capital?.deployable_capital || 0)}
          note={`${formatMoney(capital?.committed_margin || 0)} margin committed`}
        />
        <DemoMetric
          label="Emergency distance"
          value={formatMoney(capital?.distance_to_emergency || 8000)}
          note="managed close trigger at $92,000"
          tone={Number(capital?.distance_to_emergency || 1) <= 0 ? "danger" : ""}
        />
        <DemoMetric
          label="Target progress"
          value={`${targetProgress.toFixed(1)}%`}
          note="$180,000 goal / stop condition"
          tone="positive"
        />
      </div>

      <div className="target-track" aria-label="Target progress">
        <span style={{ width: `${targetProgress}%` }} />
      </div>

      <div className="demo-control-grid">
        <div className="demo-policy-card">
          <span className="eyebrow">CAPITAL POLICY</span>
          <dl>
            <div><dt>Initial sleeve</dt><dd>$10,000</dd></div>
            <div><dt>New-entry stop</dt><dd>$95,000</dd></div>
            <div><dt>Emergency close</dt><dd>$92,000</dd></div>
            <div><dt>Requested reserve</dt><dd>$90,000</dd></div>
            <div><dt>Target stop</dt><dd>$180,000</dd></div>
            <div><dt>Private domain</dt><dd>api-demo.bybit.com</dd></div>
          </dl>
          <button
            className="primary-button"
            type="button"
            disabled={!connected || Boolean(busy) || policyActive}
            onClick={activate}
          >
            <ShieldCheck size={18} weight="fill" />
            {busy === "activate"
              ? "Activating"
              : policyActive
                ? "Policy activated"
                : "Activate guarded demo"}
          </button>
        </div>

        <div className="demo-cycle-card">
          <span className="eyebrow">AUTONOMOUS CYCLE</span>
          <div className="cycle-summary">
            <Lightning size={24} weight="duotone" />
            <div>
              <strong>15-minute entries / 4-hour regime</strong>
              <span>
                Requires two agreeing independent agent families. Long and
                short use the same admission rule.
              </span>
            </div>
          </div>
          <label className="confirmation-row">
            <input
              type="checkbox"
              checked={confirmed}
              disabled={!hasCredentials || autonomous || Boolean(busy)}
              onChange={(event) => setConfirmed(event.target.checked)}
            />
            <span>
              I authorize the $10,000 initial sleeve, $92,000 emergency
              trigger, $90,000 requested reserve, and demo-only execution on
              api-demo.bybit.com.
            </span>
          </label>
          <div className="demo-action-row">
            <button
              className="secondary-button"
              type="button"
              disabled={!canOperate || Boolean(busy)}
              onClick={previewCycle}
            >
              <ArrowClockwise size={17} />
              {busy === "preview" ? "Scanning" : "Preview next batch"}
            </button>
            <button
              className={autonomous ? "secondary-button" : "primary-button"}
              type="button"
              disabled={Boolean(busy)}
              onClick={autonomous ? pauseAutonomy : startAutonomy}
            >
              {autonomous ? <Stop size={17} /> : <Play size={17} weight="fill" />}
              {busy === "pause-autonomy"
                ? "Pausing"
                : busy === "start-autonomy"
                  ? "Starting"
                  : autonomous
                    ? "Pause autonomy"
                    : "Start Tarsky autonomy"}
            </button>
          </div>
          {controlMessage ? (
            <div
              className={`demo-control-message ${
                autonomous ? "success" : ""
              }`}
              role="status"
            >
              {controlMessage}
            </div>
          ) : null}
          {!hasCredentials || exchangeMode !== "demo" ? (
            <button
              className="demo-inline-link"
              type="button"
              onClick={onSelectDemo}
            >
              Use Bybit Demo Trading connection
            </button>
          ) : null}
          <small className="tab-requirement">
            The Tarsky server keeps trading every 15 minutes after this tab
            closes. Reopen this interface anytime to inspect, pause, or
            emergency-stop it.
          </small>
          {automation?.last_cycle_status ? (
            <small className="tab-requirement">
              Last cycle: {titleCase(automation.last_cycle_status)}
              {automation.last_cycle_at_ms
                ? ` at ${new Date(automation.last_cycle_at_ms).toLocaleTimeString()}`
                : ""}
              {automation.last_error ? ` - ${automation.last_error}` : ""}
            </small>
          ) : null}
        </div>
      </div>

      <div className="demo-preview">
        <div className="panel-heading">
          <div>
            <span className="eyebrow">IMMUTABLE ORDER PREVIEW</span>
            <h3>{preview ? preview.id : "No batch prepared"}</h3>
          </div>
          {execution ? (
            <span className={`status-pill status-${execution.status === "executed" ? "ready" : "idle"}`}>
              {titleCase(execution.status)}
            </span>
          ) : null}
        </div>

        {preview?.orders?.length ? (
          <>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Market</th>
                    <th>Side</th>
                    <th>Families</th>
                    <th>Quantity</th>
                    <th>Leverage</th>
                    <th>Margin / Notional</th>
                    <th>Stop / Target</th>
                    <th>Worst-case equity</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.orders.map((order) => (
                    <tr key={order.order_link_id}>
                      <td><strong>{order.symbol}</strong><small>{order.order_link_id}</small></td>
                      <td><span className={`side-chip side-${order.side}`}>{titleCase(order.side)}</span></td>
                      <td>{order.selected_families.join(", ")}</td>
                      <td>{order.quantity}</td>
                      <td>{order.leverage}x</td>
                      <td>{formatMoney(order.margin)} / {formatMoney(order.notional)}</td>
                      <td>{order.stop_price} / {order.target_price}</td>
                      <td>{formatMoney(order.worst_case_equity)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="preview-footer">
              <span>
                Expires at {new Date(preview.expires_at_ms).toLocaleTimeString()}
              </span>
              <button
                className="primary-button"
                type="button"
                disabled={!confirmed || autonomous || Boolean(busy)}
                onClick={executePreview}
              >
                <CheckCircle size={18} weight="fill" />
                {busy === "execute" ? "Executing" : "Execute this preview"}
              </button>
            </div>
          </>
        ) : (
          <div className="empty-state demo-empty">
            <ArrowClockwise size={32} weight="duotone" />
            <strong>
              {preview ? "No independent-family trade qualified" : "Preview before execution"}
            </strong>
            <span>
              Tarsky will show every quantity, leverage, stop, target, and
              worst-case equity here before an order can be submitted.
            </span>
          </div>
        )}
      </div>
    </section>
  );
}
