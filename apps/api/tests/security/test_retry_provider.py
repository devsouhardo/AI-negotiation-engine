"""Fault-injection proofs for the LLM provider: retries are safe and idempotent."""

from collections.abc import Iterator
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast
from uuid import uuid4

import pytest
from app.ai.embeddings import VertexEmbedder
from app.ai.errors import ModelUnavailable
from app.ai.provider import Prompt, Provider
from app.config import Settings
from app.db.tenant import with_tenant
from app.jobs.queue import dequeue, enqueue
from app.jobs.registry import _handlers, job
from app.jobs.worker import Worker
from app.models.agent import AgentRun
from app.models.audit import AuditLog
from app.models.tenant import Tenant
from google.genai import errors as genai_errors
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tests.security.faults import count, freeze_backoff

if TYPE_CHECKING:
    from google import genai


class Answer(BaseModel):
    answer: str


class FakeModels:
    """A fake google-genai SDK surface that records real provider invocations."""

    def __init__(self, responses: list[object]) -> None:
        self.responses = responses
        self.calls: list[dict[str, object]] = []

    async def generate_content(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response

    async def embed_content(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


class FakeClient:
    def __init__(self, responses: list[object]) -> None:
        self.models = FakeModels(responses)
        self.aio = SimpleNamespace(models=self.models)


def _response(parsed: object, *, finish_reason: str = "STOP") -> SimpleNamespace:
    return SimpleNamespace(
        parsed=parsed,
        candidates=[SimpleNamespace(finish_reason=finish_reason)],
        usage_metadata=SimpleNamespace(
            prompt_token_count=100, candidates_token_count=20, thoughts_token_count=0
        ),
    )


def _embedding_response() -> SimpleNamespace:
    return SimpleNamespace(
        embeddings=[SimpleNamespace(values=[0.0] * 1024)],
        usage_metadata=SimpleNamespace(prompt_token_count=8),
    )


def _prompt() -> Prompt:
    return Prompt(name="extract_quote", version="v1", system_text="Return the answer.")


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Retry Provider {label} {suffix}",
        auth_org_id=f"retry-provider-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


@pytest.fixture(autouse=True)
def _isolated_registry() -> Iterator[None]:
    saved = dict(_handlers)
    _handlers.clear()
    try:
        yield
    finally:
        _handlers.clear()
        _handlers.update(saved)


@pytest.mark.gate
async def test_529_500_200_one_agent_run(
    db: AsyncSession, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    backoff = freeze_backoff(monkeypatch)
    monkeypatch.setenv("AI_CASSETTES", "off")
    tenant = await _tenant(db, "retries")
    client = FakeClient(
        [
            genai_errors.APIError(529, {"error": {"message": "overloaded"}}),
            genai_errors.APIError(500, {"error": {"message": "internal"}}),
            _response({"answer": "ok"}),
        ]
    )

    async with with_tenant(db, tenant.id) as scoped:
        gateway = Provider(
            settings=settings,
            client=cast("genai.Client", client),
            session=scoped,
            tenant_id=tenant.id,
            request_id="req-529",
        )
        result = await gateway.complete_structured(
            prompt=_prompt(), schema=Answer, user_blocks=[], subject=("document", uuid4())
        )
        agent_runs = list(
            (await scoped.scalars(select(AgentRun).where(AgentRun.tenant_id == tenant.id))).all()
        )
        assert await count(scoped, AuditLog, tenant_id=tenant.id, action="external_call") == len(
            client.models.calls
        )

    assert result.value.answer == "ok"
    assert len(client.models.calls) == 3
    assert backoff.delays == [1.0, 2.0]
    assert len(agent_runs) == 1
    assert agent_runs[0].status == "ok"
    assert agent_runs[0].meta == {"attempts": 3}


@pytest.mark.gate
async def test_embedding_retry_is_audited_and_recorded(
    db: AsyncSession, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    backoff = freeze_backoff(monkeypatch)
    monkeypatch.setenv("AI_CASSETTES", "off")
    embed_settings = settings.model_copy(update={"AI_EMBED_MODEL": settings.AI_MODEL})
    tenant = await _tenant(db, "embedding")
    subject = ("document", uuid4())
    client = FakeClient(
        [
            genai_errors.APIError(529, {"error": {"message": "overloaded"}}),
            _embedding_response(),
        ]
    )

    async with with_tenant(db, tenant.id) as scoped:
        provider = Provider(
            settings=embed_settings,
            client=cast("genai.Client", client),
            session=scoped,
            tenant_id=tenant.id,
        )
        embedder = VertexEmbedder(
            provider=provider,
            settings=embed_settings,
            subject=subject,
        )
        vectors = await embedder.embed(["supplier quote text"], "RETRIEVAL_DOCUMENT")
        await provider.record_embedding_usage(
            model=embed_settings.AI_EMBED_MODEL or embed_settings.AI_MODEL,
            subject=subject,
            input_tokens=embedder.input_tokens,
            duration_ms=0,
            attempts=embedder.attempts,
        )
        agent_runs = list(
            (
                await scoped.scalars(
                    select(AgentRun).where(
                        AgentRun.tenant_id == tenant.id,
                        AgentRun.kind == "embed",
                    )
                )
            ).all()
        )
        assert await count(scoped, AuditLog, tenant_id=tenant.id, action="external_call") == len(
            client.models.calls
        )

    assert len(client.models.calls) == 2
    assert backoff.delays == [1.0]
    assert len(vectors) == 1
    assert len(vectors[0]) == 1024
    assert embedder.attempts == 2
    assert len(agent_runs) == 1
    assert agent_runs[0].meta == {"attempts": 2}


@pytest.mark.gate
async def test_400_not_retried(
    db: AsyncSession, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    backoff = freeze_backoff(monkeypatch)
    monkeypatch.setenv("AI_CASSETTES", "off")
    tenant = await _tenant(db, "bad-request")
    client = FakeClient([genai_errors.APIError(400, {"error": {"message": "bad request"}})])

    async with with_tenant(db, tenant.id) as scoped:
        gateway = Provider(
            settings=settings,
            client=cast("genai.Client", client),
            session=scoped,
            tenant_id=tenant.id,
            request_id="req-400",
        )
        with pytest.raises(ModelUnavailable):
            await gateway.complete_structured(
                prompt=_prompt(), schema=Answer, user_blocks=[], subject=("document", uuid4())
            )
        agent_runs = list(
            (await scoped.scalars(select(AgentRun).where(AgentRun.tenant_id == tenant.id))).all()
        )
        assert await count(scoped, AuditLog, tenant_id=tenant.id, action="external_call") == len(
            client.models.calls
        )

    assert len(client.models.calls) == 1
    assert backoff.delays == []
    assert len(agent_runs) == 1
    assert agent_runs[0].status == "error"
    assert agent_runs[0].meta == {"attempts": 1}


@pytest.mark.gate
async def test_same_idempotency_key_one_run(
    db: AsyncSession, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AI_CASSETTES", "off")
    tenant = await _tenant(db, "idempotency")
    name = f"test.ai_call.{uuid4()}"
    calls: list[dict[str, object]] = []

    @job(name)
    async def _handler(session: AsyncSession, payload: dict[str, object]) -> None:
        del payload
        client = FakeClient([_response({"answer": "ok"})])
        gateway = Provider(
            settings=settings,
            client=cast("genai.Client", client),
            session=session,
            request_id=f"req-{uuid4()}",
        )
        await gateway.complete_structured(
            prompt=_prompt(), schema=Answer, user_blocks=[], subject=("document", uuid4())
        )
        calls.extend(client.models.calls)

    key = f"ai-call:{uuid4()}"
    first = await enqueue(db, name, {}, key, tenant_id=tenant.id)
    second = await enqueue(db, name, {}, key, tenant_id=tenant.id)
    await db.commit()

    assert first is not None
    assert second is None

    claimed = await dequeue(db, "worker-retry-provider", [name])
    assert claimed is not None
    await db.commit()
    await Worker().process_job(db, claimed)

    assert claimed.status == "done"
    async with with_tenant(db, tenant.id) as scoped:
        assert await count(scoped, AgentRun, tenant_id=tenant.id) == 1
        assert await count(scoped, AuditLog, tenant_id=tenant.id, action="external_call") == 1
    assert len(calls) == 1
