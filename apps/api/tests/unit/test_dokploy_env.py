"""The deploy pipeline must merge into a Dokploy compose env, never replace it."""

import importlib.util
from pathlib import Path

_SCRIPT = Path(__file__).parents[4] / "scripts" / "dokploy_env.py"
_spec = importlib.util.spec_from_file_location("dokploy_env", _SCRIPT)
assert _spec is not None and _spec.loader is not None
dokploy_env = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dokploy_env)


def test_merge_keeps_vault_references_and_reports_previous() -> None:
    env = "\n".join(
        ["ENV=${{vault.apron.ENV}}", "IMAGE_TAG=${{vault.apron.IMAGE_TAG}}", "# note", "WEB=x"]
    )

    merged, previous = dokploy_env.merge(env, {"IMAGE_TAG": "abc123", "GIT_SHA": "abc123"})

    assert merged.splitlines() == [
        "ENV=${{vault.apron.ENV}}",
        "IMAGE_TAG=abc123",
        "# note",
        "WEB=x",
        "GIT_SHA=abc123",
    ]
    assert previous == {"IMAGE_TAG": "${{vault.apron.IMAGE_TAG}}", "GIT_SHA": ""}
