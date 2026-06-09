import { createInterface } from "node:readline";
import { pathToFileURL } from "node:url";

import { normalizeMilk } from "./normalize.mjs";

let taPromise;

async function loadTA() {
  if (!taPromise) {
    const modulePath = process.env.TARSKY_MILK_TA_PATH;
    if (!modulePath) {
      throw new Error("TARSKY_MILK_TA_PATH is not configured");
    }
    taPromise = import(pathToFileURL(modulePath).href).then((module) => module.TA);
  }
  return taPromise;
}

async function evaluate(request) {
  const candles = request.candles_15m ?? [];
  if (candles.length < 30) {
    return {
      agent_id: "milk",
      symbol: request.instrument.symbol,
      category: request.instrument.category,
      side: "flat",
      confidence: 0,
      generated_at_ms: request.cycle_time_ms,
      abstain_reason: "insufficient_history",
      diagnostics: { candles: candles.length }
    };
  }
  const TA = await loadTA();
  const window = candles.slice(-512);
  const model = TA.trainedForecast(
    window.map((candle) => Number(candle.close)),
    window.map((candle) => Number(candle.high)),
    window.map((candle) => Number(candle.low)),
    window.map((candle) => Number(candle.volume)),
    16
  );
  return normalizeMilk(
    request.instrument.symbol,
    request.instrument.category,
    model,
    request.cycle_time_ms
  );
}

const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
for await (const line of lines) {
  let id = "unknown";
  try {
    const message = JSON.parse(line);
    id = message.id;
    const result = await evaluate(message.params.request);
    process.stdout.write(`${JSON.stringify({ id, ok: true, result })}\n`);
  } catch (error) {
    process.stdout.write(
      `${JSON.stringify({
        id,
        ok: false,
        error: {
          code: "milk_error",
          message: String(error?.message ?? error).slice(0, 500)
        }
      })}\n`
    );
  }
}
