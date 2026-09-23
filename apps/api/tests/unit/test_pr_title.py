"""Tests for the conventional pull-request title validator."""

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT))

from scripts.check_pr_title import validate  # type: ignore[import-not-found]  # noqa: E402


@pytest.mark.parametrize(
    "title",
    [
        "feat(api): with_tenant() explicit transaction for RLS",
        "chore(infra): docker compose dev stack",
        "docs: customer intake checklist",
        "ops: start google oauth verification",
        "test(security): rls isolation through pgbouncer",
        "fix(web)!: drop legacy route",
        "feat(web): Better Auth client, sign-in and sign-up screens",
        "chore(infra): Cloudflare R2 buckets and CORS for presigned browser PUT",
        "feat(api): Harbor Fresh Foods seed dataset and make seed",
        "feat(integrations): CSV and XLSX parser with encoding, delimiter and header detection",
        "feat(integrations): FX service: ECB daily rates job, tenant override, pure convert()",
        "chore(infra): Dockerfile, GHCR image and Dokploy compose stack for api and worker",
        "feat(integrations): PDF text extraction with page and bbox spans",
        "test(api): OpenAPI contract fuzz (schemathesis) asserting no 5xx and problem"
        " details on every 4xx",
    ],
)
def test_valid_titles(title: str) -> None:
    assert validate(title) == []


def test_missing_scope_for_feat_rejected() -> None:
    problems = validate("feat: thing")

    assert any("scope" in problem.lower() for problem in problems)


def test_unknown_scope_rejected() -> None:
    problems = validate("feat(backend): x")

    assert any("api" in problem and "web" in problem for problem in problems)


def test_uppercase_subject_rejected() -> None:
    problems = validate("feat(api): Add thing")

    assert any("lowercase" in problem.lower() for problem in problems)


def test_trailing_period_rejected() -> None:
    problems = validate("feat(api): add thing.")

    assert any("period" in problem.lower() for problem in problems)


def test_em_dash_rejected() -> None:
    problems = validate("feat(api): add thing " + chr(0x2014) + " now")

    assert any("em dash" in problem.lower() for problem in problems)


def test_attribution_words_rejected() -> None:
    problems = validate("feat(api): add thing Co-Authored")

    assert any(
        "attribution" in problem.lower() or "co-authored" in problem.lower() for problem in problems
    )


def test_too_short_rejected() -> None:
    problems = validate("feat(api): x")

    assert problems


def test_long_descriptive_title_accepted() -> None:
    # This repo's issue titles are intentionally long and descriptive; a PR titled
    # exactly like its issue must not be rejected for length alone.
    title = (
        "test(security): tool permission matrix: agent code cannot reach create_po, "
        "change_policy, modify_contract, send without control plane"
    )

    assert validate(title) == []
