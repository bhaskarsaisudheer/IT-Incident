from typing import Literal

from pydantic import BaseModel, Field


class IncidentIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=3, max_length=8000)
    service: str = Field(min_length=1, max_length=80)
    environment: str = Field(default="production", max_length=40)
    logs: str = Field(default="", max_length=50000)
    engine: str | None = Field(default=None, max_length=20)


class ApprovalIn(BaseModel):
    decision: Literal["approve", "reject"]
    approver: str = Field(min_length=2, max_length=80)
    note: str = Field(default="", max_length=2000)
