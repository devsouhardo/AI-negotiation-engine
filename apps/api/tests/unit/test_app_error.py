import pytest
from app.errors import AppError, NotFound, ProblemDetails
from pydantic import ValidationError


def test_subclass_defaults_and_override() -> None:
    not_found = NotFound("supplier")

    assert not_found.status == 404
    assert not_found.type == "not_found"
    assert not_found.detail == "supplier"

    overridden = AppError("x", status=418, type="teapot", title="Teapot")

    assert overridden.status == 418
    assert overridden.type == "teapot"
    assert overridden.title == "Teapot"
    assert overridden.detail == "x"


def test_problem_details_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ProblemDetails.model_validate(
            {"type": "x", "title": "X", "status": 400, "unexpected": "nope"}
        )
