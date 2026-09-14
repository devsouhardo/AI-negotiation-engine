"""RFC 9457 problem-details response schemas."""

from pydantic import BaseModel, ConfigDict


class FieldError(BaseModel):
    """A safe, structured validation error for one request field."""

    model_config = ConfigDict(extra="forbid")

    loc: list[str | int]
    msg: str
    type: str


class ProblemDetails(BaseModel):
    """The stable API error envelope returned for every non-success response."""

    model_config = ConfigDict(extra="forbid")

    type: str
    title: str
    status: int
    detail: str | None = None
    instance: str | None = None
    errors: list[FieldError] | None = None
    extensions: dict[str, object] | None = None
