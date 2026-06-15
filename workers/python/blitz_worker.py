from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from typing import Any

from common import flat_signal, serve


def load_module() -> Any:
    source = Path(os.environ["TARSKY_BLITZ_PATH"]).resolve()
    spec = importlib.util.spec_from_file_location("tarsky_external_blitz", source)
    if spec is None or spec.loader is None:
        raise RuntimeError("unable to load Blitz source")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


BLITZ = load_module()
PLUGINS = [
    BLITZ.MatthewRegimePlugin(),
    BLITZ.LolTrenchesTAPlugin(),
    BLITZ.VwapPlugin(),
    BLITZ.IFVGPlugin(),
    BLITZ.MonteCarloPlugin(),
]
CONFIG = BLITZ.BlitzConfig(
    allow_shorts=True,
    mode="read_only",
    min_confidence=0.52,
    min_agreement=0.50,
)


def evaluate(request: dict[str, Any]) -> dict[str, Any]:
    raw_candles = request.get("candles_15m") or []
    if len(raw_candles) < 40:
        return flat_signal(
            "blitz",
            request,
            "insufficient_history",
            candles=len(raw_candles),
        )
    candles = [
        BLITZ.Candle(
            timestamp_ms=int(candle["start_ms"]),
            open=float(candle["open"]),
            high=float(candle["high"]),
            low=float(candle["low"]),
            close=float(candle["close"]),
            volume=float(candle["volume"]),
        )
        for candle in raw_candles
    ]
    instrument = request["instrument"]
    symbol = instrument["symbol"]
    asset = BLITZ.Asset(
        name=symbol,
        kind="crypto",
        yahoo_symbol=symbol,
        binance_symbol=symbol,
        hyperliquid_coin=instrument["base_coin"],
        correlation_group="crypto",
    )
    idx = len(candles) - 1
    components = []
    component_errors: dict[str, str] = {}
    for plugin in PLUGINS:
        try:
            components.append(plugin.signal(asset, candles, idx, CONFIG))
        except Exception as error:
            component_errors[getattr(plugin, "name", type(plugin).__name__)] = type(
                error
            ).__name__
    record = BLITZ.combine_signals(asset, candles, idx, CONFIG, components)
    if not record.accepted or record.direction == "flat":
        return flat_signal(
            "blitz",
            request,
            record.reason,
            components=len(components),
            component_errors=component_errors,
            confidence=record.confidence,
            shadow_direction=record.direction,
            agreement=record.agreement,
            ensemble_score=record.ensemble_score,
            expected_return_pct=record.expected_return_pct,
        )
    stop_distance = max(record.atr_pct * CONFIG.stop_atr_multiple * 100, 0.15)
    return {
        "agent_id": "blitz",
        "symbol": symbol,
        "category": instrument["category"],
        "side": record.direction,
        "confidence": record.confidence,
        "generated_at_ms": request["cycle_time_ms"],
        "expected_return": record.expected_return_pct / 100,
        "stop_distance_pct": stop_distance,
        "target_distance_pct": stop_distance * CONFIG.reward_risk,
        "suggested_holding_bars": CONFIG.max_hold_bars,
        "diagnostics": {
            "reason": record.reason,
            "agreement": record.agreement,
            "ensemble_score": record.ensemble_score,
            "components": len(components),
            "component_errors": component_errors,
        },
    }


if __name__ == "__main__":
    serve(evaluate, "blitz_error")
