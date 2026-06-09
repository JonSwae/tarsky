import test from "node:test";
import assert from "node:assert/strict";

import { normalizeMilk } from "./normalize.mjs";

test("normalizes bullish Milk output", () => {
  const result = normalizeMilk(
    "BTCUSDT",
    "spot",
    {
      score: { score: 0.6, probability: 0.8, confidence: 63 },
      projection: { intervalReturns: { p50: 0.04 } }
    },
    1000
  );

  assert.equal(result.side, "long");
  assert.equal(result.confidence, 0.63);
  assert.equal(result.expected_return, 0.04);
});

test("normalizes low-conviction output to abstention", () => {
  const result = normalizeMilk(
    "ETHUSDT",
    "linear",
    { score: { score: 0.1, confidence: 0.4 } },
    1000
  );

  assert.equal(result.side, "flat");
  assert.equal(result.abstain_reason, "score_below_threshold");
});
