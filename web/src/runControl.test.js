import { describe, expect, it, vi } from "vitest";

import {
  DEMO_START_PROMPT,
  startTarskyControl,
  stopTarskyControl,
} from "./runControl";

const config = {
  budget_mode: "portfolio",
  amount: "20000",
  max_leverage: "4",
  daily_loss_pct: "2",
  weighting: "performance",
  engine_selection: "adaptive",
  market_selection: "autonomous",
};

describe("top-level Tarsky run control", () => {
  it("keeps read-only and mainnet runs on the paper endpoint", async () => {
    const client = {
      start: vi.fn(async () => ({ execution_mode: "paper" })),
      startDemoAutonomy: vi.fn(),
    };

    await startTarskyControl({
      client,
      demoMode: false,
      demoCredentials: null,
      config,
      enabledEngines: ["milk", "krieg"],
      confirmDemo: vi.fn(),
    });

    expect(client.start).toHaveBeenCalledWith({
      ...config,
      engine_ids: ["milk", "krieg"],
    });
    expect(client.startDemoAutonomy).not.toHaveBeenCalled();
  });

  it("requires a browser-local demo key", async () => {
    await expect(
      startTarskyControl({
        client: {},
        demoMode: true,
        demoCredentials: { api_key: "", secret: "" },
        config,
        enabledEngines: ["milk"],
        confirmDemo: vi.fn(),
      }),
    ).rejects.toThrow(/connect a bybit demo/i);
  });

  it("starts server demo autonomy after explicit authorization", async () => {
    const client = {
      start: vi.fn(),
      startDemoAutonomy: vi.fn(async () => ({ active: true })),
    };
    const confirmDemo = vi.fn(() => true);

    await startTarskyControl({
      client,
      demoMode: true,
      demoCredentials: {
        api_key: "browser-demo-key",
        secret: "browser-demo-secret",
      },
      config,
      enabledEngines: ["milk", "original_tars"],
      confirmDemo,
    });

    expect(confirmDemo).toHaveBeenCalledWith(DEMO_START_PROMPT);
    expect(client.start).not.toHaveBeenCalled();
    expect(client.startDemoAutonomy).toHaveBeenCalledWith(
      {
        api_key: "browser-demo-key",
        secret: "browser-demo-secret",
      },
      {
        amount: "20000",
        max_positions: 5,
        max_leverage: "4",
        default_stop_distance_pct: "2",
        reward_to_risk: "2",
        slippage_tolerance_pct: "1",
        daily_loss_pct: "2",
        engine_ids: ["milk", "original_tars"],
        weighting: "performance",
      },
      true,
    );
  });

  it("does not start anything when demo authorization is declined", async () => {
    const client = {
      start: vi.fn(),
      startDemoAutonomy: vi.fn(),
    };

    await expect(
      startTarskyControl({
        client,
        demoMode: true,
        demoCredentials: {
          api_key: "browser-demo-key",
          secret: "browser-demo-secret",
        },
        config,
        enabledEngines: ["milk"],
        confirmDemo: () => false,
      }),
    ).resolves.toEqual({ cancelled: true });
    expect(client.start).not.toHaveBeenCalled();
    expect(client.startDemoAutonomy).not.toHaveBeenCalled();
  });

  it("stops demo autonomy before stopping its analysis runtime", async () => {
    const calls = [];
    const client = {
      stopDemoAutonomy: vi.fn(async () => calls.push("demo")),
      stop: vi.fn(async () => calls.push("runtime")),
    };

    await stopTarskyControl({ client, demoAutonomous: true });

    expect(calls).toEqual(["demo", "runtime"]);
  });
});
