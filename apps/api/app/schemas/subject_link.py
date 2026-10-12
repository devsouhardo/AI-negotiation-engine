"""The typed web link for a review, approval or run subject (#589)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

SubjectRoute = Literal[
    "/compare",
    "/contracts/$id",
    "/documents",
    "/documents/$id/map",
    "/items",
    "/items/$id",
    "/negotiations/$id",
    "/opportunities",
    "/review",
    "/savings",
]


class SubjectLink(BaseModel):
    """A web route, its path params and search, plus the rendered href."""

    model_config = ConfigDict(extra="forbid")

    route: SubjectRoute
    params: dict[str, str]
    search: dict[str, str]
    href: str


__all__ = ["SubjectLink", "SubjectRoute"]
