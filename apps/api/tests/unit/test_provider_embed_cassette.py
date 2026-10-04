"""Embed cassettes stay free of model ids and replay across configured models."""

import asyncio
import json
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from app.ai.provider import Provider
from app.config import Settings

if TYPE_CHECKING:
    from google import genai

RECORD_MODEL = "placeholder-embed-model-a"
REPLAY_MODEL = "placeholder-embed-model-b"
TEXTS = ["Annual price adjustments are capped at 3 percent."]


class FakeModels:
    def __init__(self, responses: list[object]) -> None:
        self.responses = responses

    async def embed_content(self, **_kwargs: object) -> object:
        return self.responses.pop(0)


class FakeClient:
    def __init__(self, responses: list[object]) -> None:
        self.aio = SimpleNamespace(models=FakeModels(responses))


def provider(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    *,
    client: FakeClient,
    cassette_dir: Path,
    cassette_mode: str,
) -> Provider:
    monkeypatch.setenv("AI_CASSETTES", cassette_mode)
    return Provider(
        settings=settings,
        client=cast("genai.Client", client),
        cassette_dir=cassette_dir,
        tenant_id=uuid.uuid4(),
        request_id="request-under-test",
    )


async def record(settings: Settings, monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    embed_response = SimpleNamespace(
        embeddings=[SimpleNamespace(values=[0.1, 0.2, 0.3])],
        usage_metadata=None,
    )
    recorder = provider(
        settings,
        monkeypatch,
        client=FakeClient([embed_response]),
        cassette_dir=root,
        cassette_mode="record",
    )
    await recorder.embed_content(
        model=RECORD_MODEL,
        texts=TEXTS,
        task="RETRIEVAL_DOCUMENT",
        output_dimensionality=3,
    )


async def test_embed_cassette_excludes_model_id(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rule 11: a recorded embed cassette never carries the configured model id."""

    await record(settings, monkeypatch, tmp_path)

    files = await asyncio.to_thread(lambda: list((tmp_path / "embed_content").glob("*.json")))
    assert len(files) == 1
    raw = await asyncio.to_thread(files[0].read_text, encoding="utf-8")
    assert RECORD_MODEL not in raw
    request = json.loads(raw)["request"]
    assert "model" not in request


async def test_embed_replay_matches_across_model_ids(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A cassette recorded under one embed model replays under another."""

    await record(settings, monkeypatch, tmp_path)

    replay = provider(
        settings,
        monkeypatch,
        client=FakeClient([]),
        cassette_dir=tmp_path,
        cassette_mode="replay",
    )
    replayed = await replay.embed_content(
        model=REPLAY_MODEL,
        texts=TEXTS,
        task="RETRIEVAL_DOCUMENT",
        output_dimensionality=3,
    )
    assert [list(e.values or []) for e in replayed.embeddings or []] == [[0.1, 0.2, 0.3]]
