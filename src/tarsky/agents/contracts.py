from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class WorkerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    method: Literal["evaluate"]
    params: dict[str, Any]


class WorkerError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1)
    message: str = Field(min_length=1, max_length=500)


class WorkerResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    ok: bool
    result: dict[str, Any] | None = None
    error: WorkerError | None = None

    @model_validator(mode="after")
    def validate_payload(self) -> WorkerResponse:
        if self.ok and self.result is None:
            raise ValueError("successful worker responses require a result")
        if not self.ok and self.error is None:
            raise ValueError("failed worker responses require an error")
        return self
