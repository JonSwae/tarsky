import { afterEach, describe, expect, it, vi } from "vitest";

import { api } from "./api";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Tarsky API client", () => {
  it("reads paper-only preflight state", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: true,
        json: async () => ({
          execution_mode: "paper",
          bybit_data_environment: "mainnet",
        }),
      })),
    );

    await expect(api.preflight()).resolves.toMatchObject({
      execution_mode: "paper",
    });
  });

  it("surfaces structured API errors", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: false,
        status: 409,
        json: async () => ({ detail: "another run is active" }),
      })),
    );

    await expect(api.start({})).rejects.toThrow("another run is active");
  });
});
