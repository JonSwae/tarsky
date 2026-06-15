export const DEMO_START_PROMPT = [
  "Start Tarsky on Bybit Demo Trading?",
  "",
  "This authorizes the selected agents to submit demo orders immediately",
  "and every 15 minutes when two independent agent families agree.",
  "The configured sleeve, leverage limit, daily loss stop, and guarded",
  "capital policy remain in force.",
].join("\n");

export async function startTarskyControl({
  client,
  demoMode,
  demoCredentials,
  config,
  enabledEngines,
  confirmDemo,
}) {
  if (!demoMode) {
    return client.start({ ...config, engine_ids: enabledEngines });
  }
  if (!demoCredentials?.api_key || !demoCredentials?.secret) {
    throw new Error(
      "Connect a Bybit Demo Trading key before starting Tarsky.",
    );
  }
  if (!confirmDemo(DEMO_START_PROMPT)) {
    return { cancelled: true };
  }
  return client.startDemoAutonomy(
    demoCredentials,
    {
      amount: String(config.amount || "10000"),
      max_positions: 5,
      max_leverage: String(config.max_leverage || "5"),
      default_stop_distance_pct: "2",
      reward_to_risk: "2",
      slippage_tolerance_pct: "1",
      daily_loss_pct: String(config.daily_loss_pct || "3"),
      engine_ids: enabledEngines,
      weighting: config.weighting || "performance",
    },
    true,
  );
}

export async function stopTarskyControl({
  client,
  demoAutonomous,
}) {
  if (demoAutonomous) {
    await client.stopDemoAutonomy();
  }
  return client.stop();
}
