"""FastAPI exception handlers for RFC 9457 problem details."""

from http import HTTPStatus
from typing import Any

import sentry_sdk
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse

from app.errors import AppError, ProblemDetails, Unauthenticated, problem_response
from app.logging import get_logger, request_id_var
from app.schemas.problem import FieldError


def _validation_errors(exc: RequestValidationError) -> list[FieldError]:
    errors: list[FieldError] = []
    for raw_error in exc.errors():
        location = raw_error.get("loc", ())
        loc = [value for value in location if isinstance(value, (str, int))]
        message = raw_error.get("msg", "Invalid value")
        error_type = raw_error.get("type", "value_error")
        errors.append(FieldError(loc=loc, msg=str(message), type=str(error_type)))
    return errors


def _problem_openapi(app: FastAPI) -> None:
    original_openapi = app.openapi

    def openapi() -> dict[str, Any]:
        schema = original_openapi()
        components = schema.setdefault("components", {})
        if not isinstance(components, dict):
            components = {}
            schema["components"] = components
        component_schemas = components.setdefault("schemas", {})
        if not isinstance(component_schemas, dict):
            component_schemas = {}
            components["schemas"] = component_schemas

        problem_schema = ProblemDetails.model_json_schema(
            ref_template="#/components/schemas/{model}"
        )
        definitions = problem_schema.pop("$defs", {})
        if isinstance(definitions, dict):
            component_schemas.update(definitions)
        component_schemas["ProblemDetails"] = problem_schema

        paths = schema.get("paths", {})
        if isinstance(paths, dict):
            for path_item in paths.values():
                if not isinstance(path_item, dict):
                    continue
                for operation in path_item.values():
                    if not isinstance(operation, dict) or "responses" not in operation:
                        continue
                    responses = operation["responses"]
                    if not isinstance(responses, dict):
                        continue
                    for status, description in (("4XX", "Client error"), ("5XX", "Server error")):
                        responses.setdefault(
                            status,
                            {
                                "description": description,
                                "content": {
                                    "application/problem+json": {
                                        "schema": {"$ref": "#/components/schemas/ProblemDetails"}
                                    }
                                },
                            },
                        )
        return schema

    app.__dict__["openapi"] = openapi


def register_handlers(app: FastAPI) -> None:
    """Install all application exception handlers and OpenAPI error responses."""

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        headers = (
            {"WWW-Authenticate": "Bearer"} if isinstance(exc, Unauthenticated) else exc.headers
        )
        return problem_response(
            exc.problem(instance=request_id_var.get()),
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        problem = ProblemDetails(
            type="validation_error",
            title="Validation error",
            status=422,
            instance=request_id_var.get(),
            errors=_validation_errors(exc),
        )
        return problem_response(problem)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        try:
            title = HTTPStatus(exc.status_code).phrase
        except ValueError:
            title = "HTTP error"
        detail = str(exc.detail) if exc.detail is not None else None
        problem = ProblemDetails(
            type="about:blank",
            title=title,
            status=exc.status_code,
            detail=detail,
            instance=request_id_var.get(),
        )
        return problem_response(problem, headers=exc.headers)

    @app.exception_handler(Exception)
    async def handle_unhandled_exception(_: Request, exc: Exception) -> JSONResponse:
        get_logger().error("unhandled exception", exc_info=True)
        sentry_sdk.capture_exception(exc)
        problem = ProblemDetails(
            type="internal_error",
            title="Internal server error",
            status=500,
            detail="Unexpected error",
            instance=request_id_var.get(),
        )
        return problem_response(problem)

    _problem_openapi(app)
