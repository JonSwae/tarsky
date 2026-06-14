import { describe, expect, it } from "vitest";

import { demoAutonomyStartError } from "./DemoPanel";


describe("demo autonomy controls", () => {
  it("allows a stored demo key to start after the page is reopened", () => {
    expect(
      demoAutonomyStartError({
        credentials: {
          api_key: "stored-demo-key",
          secret: "stored-demo-secret",
        },
        confirmed: true,
        engineIds: ["milk", "krieg"],
      }),
    ).toBe("");
  });

  it("explains incomplete authorization instead of silently ignoring clicks", () => {
    expect(
      demoAutonomyStartError({
        credentials: {
          api_key: "stored-demo-key",
          secret: "stored-demo-secret",
        },
        confirmed: false,
        engineIds: ["milk", "krieg"],
      }),
    ).toMatch(/authorization/i);
  });
});
