from __future__ import annotations

import sys
from pathlib import Path

from tarsky.agents.adapters import BlitzEngine, KriegEngine, MilkEngine, TarsEngine
from tarsky.agents.registry import EngineRegistry
from tarsky.domain.models import AgentRequest, AgentSignal, Side


ALL_ENGINE_IDS = (
    "milk",
    "krieg",
    "blitz",
    "original_tars",
    "learning_tars",
)


class UnavailableEngine:
    def __init__(self, engine_id: str, reason: str) -> None:
        self.engine_id = engine_id
        self.reason = reason

    async def evaluate(self, request: AgentRequest) -> AgentSignal:
        return AgentSignal(
            agent_id=self.engine_id,
            symbol=request.instrument.symbol,
            category=request.instrument.category,
            side=Side.FLAT,
            confidence=0,
            generated_at_ms=request.cycle_time_ms,
            abstain_reason="engine_unavailable",
            diagnostics={"reason": self.reason},
        )


def discover_agent_workspace(start: Path | None = None) -> Path:
    origin = (start or Path.cwd()).resolve()
    for candidate in (origin, *origin.parents):
        if (candidate / "Blitz" / "blitz_trader.py").exists() and (
            candidate / "Krieg" / "krieg_trader.py"
        ).exists():
            return candidate
    raise FileNotFoundError("could not locate the existing agent workspace")


def build_engine_registry(
    engine_ids: list[str],
    *,
    workspace: Path | None = None,
    state_dir: Path | None = None,
    timeout_seconds: float = 90,
) -> EngineRegistry:
    registry = EngineRegistry(timeout_seconds=timeout_seconds)
    repo_root = Path(__file__).resolve().parents[3]
    worker_root = repo_root / "workers"
    resolved_state = (state_dir or repo_root / "data" / "agent-runtime").resolve()
    resolved_state.mkdir(parents=True, exist_ok=True)
    try:
        agent_workspace = discover_agent_workspace(workspace)
    except FileNotFoundError:
        agent_workspace = None

    for engine_id in engine_ids:
        engine = _build_engine(
            engine_id,
            agent_workspace,
            worker_root,
            resolved_state,
        )
        registry.register(engine)
    return registry


def _build_engine(
    engine_id: str,
    workspace: Path | None,
    worker_root: Path,
    state_dir: Path,
):
    if workspace is None:
        return UnavailableEngine(engine_id, "agent workspace not found")
    python_worker_dir = worker_root / "python"
    if engine_id == "milk":
        ta_path = Path.home() / "Desktop" / "vicds" / "Milk" / "client" / "src" / "ta.js"
        if not ta_path.exists():
            return UnavailableEngine(engine_id, f"Milk module not found at {ta_path}")
        return MilkEngine(
            engine_id,
            ["node", str(worker_root / "milk" / "worker.mjs")],
            cwd=worker_root / "milk",
            env={"TARSKY_MILK_TA_PATH": str(ta_path)},
        )
    if engine_id == "blitz":
        source = workspace / "Blitz" / "blitz_trader.py"
        return BlitzEngine(
            engine_id,
            [sys.executable, str(python_worker_dir / "blitz_worker.py")],
            cwd=python_worker_dir,
            env={"TARSKY_BLITZ_PATH": str(source), "PYTHONUNBUFFERED": "1"},
        )
    if engine_id == "krieg":
        source = workspace / "Krieg" / "krieg_trader.py"
        venv_python = (
            workspace / "Krieg" / ".venv-kronos" / "Scripts" / "python.exe"
        )
        executable = venv_python if venv_python.exists() else Path(sys.executable)
        return KriegEngine(
            engine_id,
            [str(executable), str(python_worker_dir / "krieg_worker.py")],
            cwd=python_worker_dir,
            env={
                "TARSKY_KRIEG_PATH": str(source),
                "TARSKY_KRONOS_ROOT": str(workspace / "Krieg" / "external"),
                "TARSKY_KRIEG_DEVICE": "cpu",
                "PYTHONUNBUFFERED": "1",
            },
        )
    if engine_id in {"original_tars", "learning_tars"}:
        source = workspace / "TARS" / "tars_backtest.py"
        mode = "original" if engine_id == "original_tars" else "learning"
        return TarsEngine(
            engine_id,
            [sys.executable, str(python_worker_dir / "tars_worker.py")],
            cwd=python_worker_dir,
            env={
                "TARSKY_TARS_BACKTEST_PATH": str(source),
                "TARSKY_TARS_MODE": mode,
                "TARSKY_AGENT_STATE_DIR": str(state_dir / engine_id),
                "PYTHONUNBUFFERED": "1",
            },
        )
    return UnavailableEngine(engine_id, "unsupported engine id")
