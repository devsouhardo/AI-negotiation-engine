"""OpenAPI response declarations shared by the API contract checks."""

from __future__ import annotations

from copy import deepcopy
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fastapi import FastAPI

_PROBLEM_DETAILS_RESPONSE: dict[str, Any] = {
    "description": "RFC 9457 problem details",
    "content": {
        "application/problem+json": {"schema": {"$ref": "#/components/schemas/ProblemDetails"}}
    },
}
_NON_JSON_SUCCESS_RESPONSES: dict[tuple[str, str], dict[str, Any]] = {
    ("GET", "/savings/events.csv"): {
        "description": "Savings events as CSV",
        "content": {"text/csv": {"schema": {"type": "string"}}},
    },
    ("GET", "/imports/{import_run_id}/rejected.csv"): {
        "description": "The import run's rejected rows as CSV",
        "content": {"text/csv": {"schema": {"type": "string"}}},
    },
}


def _is_client_error(status: str) -> bool:
    return status == "4XX" or (
        status.isdigit()
        and HTTPStatus.BAD_REQUEST.value <= int(status) < HTTPStatus.INTERNAL_SERVER_ERROR.value
    )


def declare_problem_details_responses(app: FastAPI) -> None:
    """Document problem details for every operation's possible 4xx response.

    FastAPI generates a JSON ``422`` response for request validation and route
    handlers may declare additional concrete client-error responses. They all
    use the same problem-details schema at runtime, so replace those response
    declarations and retain the ``4XX`` range as the operation-wide fallback.
    """

    original_openapi = app.openapi

    def openapi() -> dict[str, Any]:
        document = original_openapi()
        paths = document.get("paths", {})
        if not isinstance(paths, dict):
            return document
        for path, path_item in paths.items():
            if not isinstance(path_item, dict):
                continue
            for method, operation in path_item.items():
                if not isinstance(operation, dict):
                    continue
                responses = operation.get("responses")
                if not isinstance(responses, dict):
                    continue
                success_response = _NON_JSON_SUCCESS_RESPONSES.get((method.upper(), path))
                if success_response is not None:
                    responses["200"] = deepcopy(success_response)
                for status in tuple(responses):
                    if isinstance(status, str) and _is_client_error(status):
                        responses[status] = deepcopy(_PROBLEM_DETAILS_RESPONSE)
                responses["4XX"] = deepcopy(_PROBLEM_DETAILS_RESPONSE)
        return document

    app.openapi_schema = None
    app.openapi = openapi  # type: ignore[method-assign]
