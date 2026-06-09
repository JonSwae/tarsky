from __future__ import annotations

import json
import sys
import traceback
from collections.abc import Callable
from typing import Any


def serve(
    evaluate: Callable[[dict[str, Any]], dict[str, Any]],
    error_code: str,
) -> None:
    for line in sys.stdin:
        request_id = "unknown"
        try:
            message = json.loads(line)
            request_id = str(message["id"])
            result = evaluate(message["params"]["request"])
            response = {"id": request_id, "ok": True, "result": result}
        except Exception as error:
            response = {
                "id": request_id,
                "ok": False,
                "error": {
                    "code": error_code,
                    "message": str(error)[:500],
                },
            }
            traceback.print_exc(file=sys.stderr)
        sys.stdout.write(json.dumps(response, separators=(",", ":")) + "\n")
        sys.stdout.flush()


def flat_signal(
    agent_id: str,
    request: dict[str, Any],
    reason: str,
    **diagnostics: Any,
) -> dict[str, Any]:
    return {
        "agent_id": agent_id,
        "symbol": request["instrument"]["symbol"],
        "category": request["instrument"]["category"],
        "side": "flat",
        "confidence": 0,
        "generated_at_ms": request["cycle_time_ms"],
        "abstain_reason": reason,
        "diagnostics": diagnostics,
    }
