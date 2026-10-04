"""Typed application errors and RFC 9457 response rendering."""

from collections.abc import Mapping

from fastapi.responses import JSONResponse

from app.schemas.problem import FieldError, ProblemDetails

__all__ = [
    "AppError",
    "Conflict",
    "FeatureDisabled",
    "FieldError",
    "Forbidden",
    "NotFound",
    "ProblemDetails",
    "Unauthenticated",
    "ValidationFailed",
    "problem_response",
]


class AppError(Exception):
    """An expected application failure with a stable problem type."""

    status: int = 500
    type: str = "internal_error"
    title: str = "Internal server error"

    def __init__(  # noqa: PLR0913 -- every keyword is a distinct problem-details field
        self,
        detail: str | None = None,
        *,
        status: int | None = None,
        type: str | None = None,
        title: str | None = None,
        errors: list[FieldError] | None = None,
        extensions: dict[str, object] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status = self.__class__.status if status is None else status
        self.type = self.__class__.type if type is None else type
        self.title = self.__class__.title if title is None else title
        self.detail = detail
        self.errors = errors
        self.extensions = extensions
        self.headers = headers

    def problem(self, *, instance: str | None = None) -> ProblemDetails:
        return ProblemDetails(
            type=self.type,
            title=self.title,
            status=self.status,
            detail=self.detail,
            instance=instance,
            errors=self.errors,
            extensions=self.extensions,
        )


class NotFound(AppError):  # noqa: N818
    status = 404
    type = "not_found"
    title = "Not found"


class FeatureDisabled(AppError):  # noqa: N818
    """An endpoint exists but its feature flag is off in this deployment."""

    status = 404
    type = "feature_disabled"
    title = "Feature disabled"


class Unauthenticated(AppError):  # noqa: N818
    status = 401
    type = "unauthenticated"
    title = "Authentication required"


class Forbidden(AppError):  # noqa: N818
    status = 403
    type = "forbidden"
    title = "Forbidden"


class Conflict(AppError):  # noqa: N818
    status = 409
    type = "conflict"
    title = "Conflict"


class ValidationFailed(AppError):  # noqa: N818
    status = 422
    type = "validation_error"
    title = "Validation error"


def problem_response(
    problem: ProblemDetails,
    *,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    """Render a problem-details document with its required media type."""

    return JSONResponse(
        status_code=problem.status,
        content=problem.model_dump(exclude_none=True),
        headers=dict(headers) if headers is not None else None,
        media_type="application/problem+json",
    )
