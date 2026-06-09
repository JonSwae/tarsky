function clamp(value, low, high) {
  return Math.max(low, Math.min(high, value));
}

function number(value, fallback = 0) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

export function normalizeMilk(symbol, category, model, generatedAtMs) {
  const score = number(model?.score?.score);
  const rawConfidence = number(model?.score?.confidence);
  const confidence = clamp(rawConfidence > 1 ? rawConfidence / 100 : rawConfidence, 0, 1);
  const side = score > 0.2 ? "long" : score < -0.2 ? "short" : "flat";
  const expectedReturn = number(
    model?.projection?.intervalReturns?.p50 ??
      model?.projection?.p50 ??
      model?.score?.expectedReturn,
    0
  );
  const result = {
    agent_id: "milk",
    symbol,
    category,
    side,
    confidence,
    generated_at_ms: generatedAtMs,
    expected_return: expectedReturn,
    diagnostics: {
      score,
      probability: number(model?.score?.probability),
      model_name: model?.projection?.modelName ?? null,
      model_samples:
        number(model?.score?.modelSamples) ||
        number(model?.projection?.samples) ||
        number(model?.projection?.validation?.samples)
    }
  };
  if (side === "flat") {
    result.abstain_reason = "score_below_threshold";
  } else {
    result.stop_distance_pct = 2;
    result.target_distance_pct = 4;
  }
  return result;
}
