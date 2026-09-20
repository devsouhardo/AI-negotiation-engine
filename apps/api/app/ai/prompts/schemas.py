"""Structured-output schemas used by registry-owned prompts."""

from pydantic import BaseModel


class PingResponse(BaseModel):
    """Response from the provider connectivity prompt."""

    reply: str


__all__ = ["PingResponse"]
