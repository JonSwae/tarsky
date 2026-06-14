import { describe, expect, it } from "vitest";

import {
  clearBrowserCredentials,
  clearDemoCredentials,
  loadBrowserCredentials,
  loadDemoCredentials,
  preferredExchangeMode,
  saveBrowserCredentials,
  saveDemoCredentials,
} from "./credentials";


function fakeStorage() {
  const values = new Map();
  return {
    getItem: (key) => values.get(key) ?? null,
    removeItem: (key) => values.delete(key),
    setItem: (key, value) => values.set(key, value),
  };
}


describe("browser-local exchange credentials", () => {
  it("round-trips credentials without involving the API", () => {
    const storage = fakeStorage();
    const credentials = {
      environment: "mainnet",
      account_type: "UNIFIED",
      api_key: "key",
      secret: "secret",
    };

    saveBrowserCredentials(credentials, storage);

    expect(loadBrowserCredentials(storage)).toEqual(credentials);
  });

  it("clears credentials from browser storage", () => {
    const storage = fakeStorage();
    saveBrowserCredentials({ api_key: "key", secret: "secret" }, storage);

    clearBrowserCredentials(storage);

    expect(loadBrowserCredentials(storage)).toBeNull();
  });

  it("stores demo credentials under a separate browser key", () => {
    const storage = fakeStorage();
    const demo = {
      api_key: "demo-key",
      secret: "demo-secret",
    };

    saveDemoCredentials(demo, storage);

    expect(loadDemoCredentials(storage)).toEqual(demo);
    expect(loadBrowserCredentials(storage)).toBeNull();
  });

  it("clears demo credentials without touching read-only credentials", () => {
    const storage = fakeStorage();
    saveBrowserCredentials(
      { api_key: "read-key", secret: "read-secret" },
      storage,
    );
    saveDemoCredentials(
      { api_key: "demo-key", secret: "demo-secret" },
      storage,
    );

    clearDemoCredentials(storage);

    expect(loadDemoCredentials(storage)).toBeNull();
    expect(loadBrowserCredentials(storage)).toMatchObject({
      api_key: "read-key",
    });
  });

  it("reopens in demo mode when a demo key is stored", () => {
    const storage = fakeStorage();
    saveBrowserCredentials(
      {
        environment: "mainnet",
        api_key: "read-key",
        secret: "read-secret",
      },
      storage,
    );
    saveDemoCredentials(
      { api_key: "demo-key", secret: "demo-secret" },
      storage,
    );

    expect(preferredExchangeMode(storage)).toBe("demo");
  });
});
