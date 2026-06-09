from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from tarsky.agents.factory import discover_agent_workspace


SOURCE_SUFFIXES = {
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".json",
    ".toml",
}


def load_manifest(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    workspace = discover_agent_workspace()
    replacements = {
        "${HOME}": str(Path.home()),
        "${WORKSPACE}": str(workspace),
    }
    agents: list[dict[str, Any]] = []
    for raw in payload["agents"]:
        root = str(raw["root"])
        for token, value in replacements.items():
            root = root.replace(token, value)
        agents.append({**raw, "root": str(Path(root).resolve())})
    return agents


def capture(agents: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "version": 1,
        "agents": {
            agent["id"]: {
                "root": agent["root"],
                "entrypoint": agent["entrypoint"],
                "runtime": agent["runtime"],
                "files": hash_agent(agent),
            }
            for agent in agents
        },
    }


def hash_agent(agent: dict[str, Any]) -> dict[str, str]:
    root = Path(agent["root"])
    excluded = set(agent.get("exclude") or [])
    hashes: dict[str, str] = {}
    paths: list[Path] = []
    for directory, directories, filenames in os.walk(root):
        directories[:] = sorted(
            name for name in directories if name not in excluded
        )
        for filename in filenames:
            path = Path(directory) / filename
            if path.suffix.lower() in SOURCE_SUFFIXES:
                paths.append(path)
    for path in sorted(paths):
        relative = path.relative_to(root)
        hashes[relative.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def verify(
    expected: dict[str, Any],
    agents: list[dict[str, Any]],
) -> list[str]:
    actual = capture(agents)
    errors: list[str] = []
    expected_agents = expected.get("agents") or {}
    for agent_id, current in actual["agents"].items():
        baseline = expected_agents.get(agent_id)
        if baseline is None:
            errors.append(f"{agent_id}: missing baseline")
            continue
        expected_files = baseline.get("files") or {}
        actual_files = current["files"]
        for path in sorted(set(expected_files) | set(actual_files)):
            if path not in expected_files:
                errors.append(f"{agent_id}: added {path}")
            elif path not in actual_files:
                errors.append(f"{agent_id}: removed {path}")
            elif expected_files[path] != actual_files[path]:
                errors.append(f"{agent_id}: changed {path}")
    return errors
