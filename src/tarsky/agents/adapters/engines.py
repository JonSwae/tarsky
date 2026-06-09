from __future__ import annotations

from pathlib import Path
from typing import Mapping, Sequence

from tarsky.agents.worker import JsonLineSubprocessEngine


class ConfiguredSubprocessEngine(JsonLineSubprocessEngine):
    def __init__(
        self,
        engine_id: str,
        command: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
    ) -> None:
        super().__init__(engine_id, command, cwd=cwd, env=env)


class MilkEngine(ConfiguredSubprocessEngine):
    pass


class BlitzEngine(ConfiguredSubprocessEngine):
    pass


class KriegEngine(ConfiguredSubprocessEngine):
    pass


class TarsEngine(ConfiguredSubprocessEngine):
    pass
