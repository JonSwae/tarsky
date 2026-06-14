async function request(path, options) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(payload.detail || `Request failed with ${response.status}`);
  }
  return response.json();
}

export const api = {
  preflight: () => request("/api/preflight"),
  dashboard: () => request("/api/dashboard"),
  engines: () => request("/api/engines"),
  verifyBybit: (credentials) =>
    request("/api/exchanges/bybit/verify", {
      method: "POST",
      body: JSON.stringify(credentials),
    }),
  verifyBybitDemo: (credentials) =>
    request("/api/exchanges/bybit-demo/verify", {
      method: "POST",
      body: JSON.stringify(credentials),
    }),
  activateDemo: (credentials) =>
    request("/api/demo/activate", {
      method: "POST",
      body: JSON.stringify({
        ...credentials,
        initial_sleeve: "10000",
        reserve_floor: "90000",
        target_equity: "180000",
      }),
    }),
  previewDemo: (credentials, config = {}) =>
    request("/api/demo/cycles/preview", {
      method: "POST",
      body: JSON.stringify({ ...credentials, ...config }),
    }),
  executeDemo: (credentials, previewId, confirmed) =>
    request("/api/demo/cycles/execute", {
      method: "POST",
      body: JSON.stringify({
        ...credentials,
        preview_id: previewId,
        confirmed,
      }),
    }),
  monitorDemo: (credentials) =>
    request("/api/demo/monitor", {
      method: "POST",
      body: JSON.stringify(credentials),
    }),
  emergencyStopDemo: (credentials) =>
    request("/api/demo/emergency-stop", {
      method: "POST",
      body: JSON.stringify(credentials),
    }),
  startDemoAutonomy: (credentials, config = {}, confirmed = false) =>
    request("/api/demo/autonomy/start", {
      method: "POST",
      body: JSON.stringify({
        ...credentials,
        ...config,
        confirmed,
      }),
    }),
  stopDemoAutonomy: () =>
    request("/api/demo/autonomy/stop", { method: "POST" }),
  emergencyStopDemoAutonomy: () =>
    request("/api/demo/autonomy/emergency-stop", { method: "POST" }),
  demoStatus: () => request("/api/demo/status"),
  start: (config) =>
    request("/api/runs/start", {
      method: "POST",
      body: JSON.stringify(config),
    }),
  stop: () => request("/api/runs/stop", { method: "POST" }),
  emergencyStop: () =>
    request("/api/runs/emergency-stop", { method: "POST" }),
  runOnce: () => request("/api/cycles/run-once", { method: "POST" }),
  toggleEngine: (engineId, enabled) =>
    request(`/api/engines/${engineId}`, {
      method: "PATCH",
      body: JSON.stringify({ enabled }),
    }),
};
