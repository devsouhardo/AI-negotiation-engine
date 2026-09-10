from pathlib import Path
from typing import cast

import yaml  # type: ignore[import-untyped]

REPO_ROOT = Path(__file__).resolve().parents[4]
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "ci.yml"


def load_workflow() -> dict[str, object]:
    return cast("dict[str, object]", yaml.safe_load(WORKFLOW_PATH.read_text()))


def load_new_jobs() -> dict[str, object]:
    workflow = load_workflow()
    jobs = workflow["jobs"]
    assert isinstance(jobs, dict)
    return {name: jobs[name] for name in ("api", "web")}


def test_workflow_has_api_and_web_jobs() -> None:
    workflow = load_workflow()

    jobs = workflow["jobs"]
    assert isinstance(jobs, dict)
    assert {"api", "web"}.issubset(jobs)


def test_pgbouncer_service_is_transaction_mode() -> None:
    workflow = load_workflow()

    jobs = workflow["jobs"]
    assert isinstance(jobs, dict)
    api = jobs["api"]
    assert isinstance(api, dict)
    services = api["services"]
    assert isinstance(services, dict)
    pgbouncer = services["pgbouncer"]
    assert isinstance(pgbouncer, dict)
    environment = pgbouncer["env"]
    assert isinstance(environment, dict)
    assert environment["POOL_MODE"] == "transaction"


def test_no_continue_on_error() -> None:
    assert "continue-on-error" not in WORKFLOW_PATH.read_text()


def test_api_job_runs_make_targets() -> None:
    workflow = load_workflow()

    jobs = workflow["jobs"]
    assert isinstance(jobs, dict)
    api = jobs["api"]
    assert isinstance(api, dict)
    steps = api["steps"]
    assert isinstance(steps, list)
    run_values = [step["run"] for step in steps if isinstance(step, dict) and "run" in step]
    assert "make check-api" in run_values
    assert "make test-api" in run_values
    assert "uv run alembic upgrade head" in run_values


def test_workflow_declares_no_secrets() -> None:
    assert "secrets." not in yaml.safe_dump(load_new_jobs())
