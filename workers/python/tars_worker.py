from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

from common import flat_signal, serve


def load_module() -> Any:
    source = Path(os.environ["TARSKY_TARS_BACKTEST_PATH"]).resolve()
    spec = importlib.util.spec_from_file_location("tarsky_external_tars", source)
    if spec is None or spec.loader is None:
        raise RuntimeError("unable to load TARS source")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


TARS = load_module()
MODE = os.environ.get("TARSKY_TARS_MODE", "original")
AGENT_ID = "original_tars" if MODE == "original" else "learning_tars"
STATE_DIR = Path(os.environ.get("TARSKY_AGENT_STATE_DIR", ".")).resolve()


def learning_outcomes(symbol: str) -> list[dict[str, Any]]:
    path = STATE_DIR / "tars-learning-outcomes.json"
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    return list(payload.get(symbol, []))


def evaluate(request: dict[str, Any]) -> dict[str, Any]:
    candles = request.get("candles_15m") or []
    if len(candles) < 15:
        return flat_signal(
            AGENT_ID,
            request,
            "insufficient_history",
            candles=len(candles),
            mode=MODE,
        )
    closes = [float(candle["close"]) for candle in candles]
    decision = TARS.base_tars_decision(closes, len(closes))
    multiplier = 1.0
    gate: dict[str, Any] = {"status": "disabled", "multiplier": 1.0}
    if MODE == "learning":
        gate = TARS.learning_multiplier(
            learning_outcomes(request["instrument"]["symbol"])
        )
        multiplier = float(gate["multiplier"])
    position = float(decision["position"]) * multiplier
    side = "long" if position > 0 else "flat"
    confidence_map = {
        "Low": 0.30,
        "Medium": 0.55,
        "Medium-High": 0.70,
        "High": 0.82,
    }
    confidence = confidence_map.get(str(decision["confidence"]), 0.5)
    if side == "flat":
        return flat_signal(
            AGENT_ID,
            request,
            "tars_hold" if multiplier else "learning_gate",
            mode=MODE,
            decision=decision,
            gate=gate,
        )
    return {
        "agent_id": AGENT_ID,
        "symbol": request["instrument"]["symbol"],
        "category": request["instrument"]["category"],
        "side": side,
        "confidence": confidence * min(1.0, max(0.25, position)),
        "generated_at_ms": request["cycle_time_ms"],
        "stop_distance_pct": 2,
        "target_distance_pct": 4,
        "suggested_holding_bars": 16,
        "diagnostics": {
            "mode": MODE,
            "position": position,
            "decision": decision,
            "gate": gate,
        },
    }


if __name__ == "__main__":
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    serve(evaluate, "tars_error")
