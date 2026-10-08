from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: Literal["ok"]


class ReadyResponse(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["ok", "unreachable"]
    # Only in GET /readyz?deep=1 (#658).
    storage: Literal["ok", "unreachable"] | None = None
    auth: Literal["ok", "unreachable"] | None = None
