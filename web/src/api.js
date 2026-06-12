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
