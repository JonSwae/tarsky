from __future__ import annotations

import importlib.util
import os
import sys
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any

from common import flat_signal, serve


KRIEG: Any | None = None
PREDICTOR: Any | None = None


def load_krieg() -> tuple[Any, Any]:
    global KRIEG, PREDICTOR
    if KRIEG is not None and PREDICTOR is not None:
        return KRIEG, PREDICTOR
    source = Path(os.environ["TARSKY_KRIEG_PATH"]).resolve()
    spec = importlib.util.spec_from_file_location("tarsky_external_krieg", source)
    if spec is None or spec.loader is None:
        raise RuntimeError("unable to load Krieg source")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    with redirect_stdout(sys.stderr):
        spec.loader.exec_module(module)
        kronos_root = module.resolve_kronos_root(
            os.environ.get("TARSKY_KRONOS_ROOT")
        )
        predictor, _ = module.load_kronos(
            kronos_root,
            os.environ.get("TARSKY_KRIEG_MODEL", module.DEFAULT_MODEL_ID),
            os.environ.get(
                "TARSKY_KRIEG_TOKENIZER",
                module.DEFAULT_TOKENIZER_ID,
            ),
            os.environ.get("TARSKY_KRIEG_DEVICE", "cpu"),
            int(os.environ.get("TARSKY_KRIEG_CONTEXT", "192")),
        )
    KRIEG = module
    PREDICTOR = predictor
    return module, predictor


def settings(module: Any) -> Any:
    return module.KriegSettings(
        initial_equity=10_000,
        exposure_cap=0.65,
        max_trade_fraction=0.12,
        pred_len=6,
        reward_risk=1.8,
        stop_atr_multiple=0.95,
        max_hold_bars=10,
        min_edge_pct=0.0012,
        edge_atr_fraction=0.28,
        min_confidence=0.58,
        min_path_agreement=0.62,
        max_opposite_probe_atr=1.25,
        max_tail_atr=1.75,
        min_atr_pct=0.0004,
        max_atr_pct=0.065,
        cooldown_bars=4,
        crypto_fee=0.0006,
        crypto_slippage=0.0003,
        market_slippage=0.0001,
    )


def evaluate(request: dict[str, Any]) -> dict[str, Any]:
    raw_candles = request.get("candles_15m") or []
    if len(raw_candles) < 64:
        return flat_signal(
            "krieg",
            request,
            "insufficient_history",
            candles=len(raw_candles),
        )
    module, predictor = load_krieg()
    candles = [
        module.Candle(
            timestamp_ms=int(candle["start_ms"]),
            open=float(candle["open"]),
            high=float(candle["high"]),
            low=float(candle["low"]),
            close=float(candle["close"]),
            volume=float(candle["volume"]),
        )
        for candle in raw_candles
    ]
    pred_len = 6
    interval_ms = 15 * 60_000
    last = candles[-1]
    for step in range(1, pred_len + 1):
        candles.append(
            module.Candle(
                timestamp_ms=last.timestamp_ms + step * interval_ms,
                open=last.close,
                high=last.close,
                low=last.close,
                close=last.close,
                volume=0,
            )
        )
    idx = len(raw_candles) - 1
    context = min(192, len(raw_candles))
    start = max(0, idx - context + 1)
    with redirect_stdout(sys.stderr):
        pred_df = predictor.predict(
            df=module.candle_frame(candles, start, idx),
            x_timestamp=module.timestamp_series(candles, start, idx),
            y_timestamp=module.timestamp_series(candles, idx + 1, idx + pred_len),
            pred_len=pred_len,
            T=0.82,
            top_k=0,
            top_p=0.88,
            sample_count=4,
            verbose=False,
        )
    config = settings(module)
    record, meta = module.forecast_decision(
        request["instrument"]["symbol"],
        candles,
        idx,
        pred_df,
        config,
    )
    if meta is None:
        return flat_signal(
            "krieg",
            request,
            record.reason,
            confidence=record.confidence,
            expected_return_pct=record.expected_return_pct,
        )
    stop_distance = max(meta["atr_pct"] * config.stop_atr_multiple * 100, 0.15)
    return {
        "agent_id": "krieg",
        "symbol": request["instrument"]["symbol"],
        "category": request["instrument"]["category"],
        "side": record.direction,
        "confidence": record.confidence,
        "generated_at_ms": request["cycle_time_ms"],
        "expected_return": record.expected_return_pct / 100,
        "stop_distance_pct": stop_distance,
        "target_distance_pct": stop_distance * config.reward_risk,
        "suggested_holding_bars": config.max_hold_bars,
        "diagnostics": {
            "reason": record.reason,
            "path_agreement": record.path_agreement,
            "forecast_high_pct": record.forecast_high_pct,
            "forecast_low_pct": record.forecast_low_pct,
        },
    }


if __name__ == "__main__":
    serve(evaluate, "krieg_error")
