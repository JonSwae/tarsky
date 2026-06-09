from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Mapping, Sequence

from tarsky.agents.contracts import WorkerRequest, WorkerResponse
from tarsky.domain.models import AgentRequest, AgentSignal


class EngineWorkerError(RuntimeError):
    pass


class JsonLineSubprocessEngine:
    def __init__(
        self,
        engine_id: str,
        command: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self.engine_id = engine_id
        self.command = tuple(command)
        self.cwd = cwd
        self.env = dict(env or {})
        self._process: asyncio.subprocess.Process | None = None
        self._lock = asyncio.Lock()

    async def evaluate(self, request: AgentRequest) -> AgentSignal:
        async with self._lock:
            try:
                process = await self._ensure_process()
                request_id = (
                    f"{request.cycle_id}:{request.instrument.symbol}:{self.engine_id}"
                )
                message = WorkerRequest(
                    id=request_id,
                    method="evaluate",
                    params={"request": request.model_dump(mode="json")},
                )
                assert process.stdin is not None
                assert process.stdout is not None
                process.stdin.write((message.model_dump_json() + "\n").encode())
                await process.stdin.drain()
                line = await process.stdout.readline()
                if not line:
                    raise EngineWorkerError("worker stopped before responding")
                response = WorkerResponse.model_validate_json(line)
                if response.id != request_id:
                    raise EngineWorkerError("worker response id mismatch")
                if not response.ok:
                    assert response.error is not None
                    raise EngineWorkerError(response.error.code)
                payload = dict(response.result or {})
                payload.setdefault("agent_id", self.engine_id)
                payload.setdefault("symbol", request.instrument.symbol)
                payload.setdefault("category", request.instrument.category.value)
                payload.setdefault("generated_at_ms", request.cycle_time_ms)
                return AgentSignal.model_validate(payload)
            except BaseException:
                await self._discard_process()
                raise

    async def close(self) -> None:
        await self._discard_process()

    async def _ensure_process(self) -> asyncio.subprocess.Process:
        if self._process is not None and self._process.returncode is None:
            return self._process
        environment = os.environ.copy()
        environment.update(self.env)
        self._process = await asyncio.create_subprocess_exec(
            *self.command,
            cwd=str(self.cwd) if self.cwd else None,
            env=environment,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        return self._process

    async def _discard_process(self) -> None:
        if self._process is None:
            return
        if self._process.returncode is None:
            self._process.terminate()
            try:
                await asyncio.wait_for(self._process.wait(), timeout=2)
            except TimeoutError:
                self._process.kill()
                await self._process.wait()
        self._process = None
