"""Версионированная внешняя граница; identity не задаётся payload команды."""

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Envelope(StrictModel):
    protocol_version: Literal[1]
    type: str = Field(min_length=1, max_length=40)
    request_id: str
    match_id: str | None = None
    expected_version: int | None = Field(default=None, ge=0)
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("protocol_version", mode="before")
    @classmethod
    def integer_protocol_version(cls, value: object) -> int:
        if type(value) is not int:
            raise ValueError("protocol_version must be a JSON integer")
        return value

    def valid_ids(self) -> bool:
        try:
            UUID(self.request_id)
            if self.match_id is not None:
                UUID(self.match_id)
        except ValueError:
            return False
        return True


class Authenticate(StrictModel):
    ticket: str = Field(min_length=1, max_length=8192)


class Empty(StrictModel):
    pass


class Square(StrictModel):
    row: int = Field(ge=0, le=7)
    column: int = Field(ge=0, le=7)


def message(
    kind: str,
    payload: dict[str, Any],
    *,
    request_id: str | None = None,
    match_id: str | None = None,
    state_version: int | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {"protocol_version": 1, "type": kind, "payload": payload}
    if request_id is not None:
        result["request_id"] = request_id
    if match_id is not None:
        result["match_id"] = match_id
    if state_version is not None:
        result["state_version"] = state_version
    return result
