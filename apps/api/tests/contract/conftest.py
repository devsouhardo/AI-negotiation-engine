"""Pytest options scoped to the OpenAPI contract fuzz suite."""

import pytest
from hypothesis import settings


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--hypothesis-max-examples",
        action="store",
        type=int,
        default=None,
        help="set Hypothesis max_examples for contract operations",
    )


def pytest_configure(config: pytest.Config) -> None:
    max_examples = config.getoption("--hypothesis-max-examples")
    if max_examples is None:
        return
    if max_examples < 1:
        raise pytest.UsageError("--hypothesis-max-examples must be greater than zero")
    profile = f"apron_contract_{max_examples}"
    settings.register_profile(profile, max_examples=max_examples)
    settings.load_profile(profile)
