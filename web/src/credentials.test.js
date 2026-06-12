import { describe, expect, it } from "vitest";

import {
  clearBrowserCredentials,
  loadBrowserCredentials,
  saveBrowserCredentials,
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
});
