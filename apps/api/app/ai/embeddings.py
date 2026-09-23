"""Vertex AI embeddings behind the shared provider client."""

import asyncio
import hashlib
from collections.abc import Sequence
from typing import Literal, Protocol
from uuid import UUID

from app.ai.provider import Provider
from app.config import Settings, get_settings

EmbeddingTask = Literal["RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"]
_RETRY_ATTEMPTS = 3
_RETRY_BASE_SECONDS = 0.5
MAX_CONCURRENT_EMBED_REQUESTS = 8
_VECTOR_WIDTH = 1024
_MIN_BATCH_SIZE = 2


class Embedder(Protocol):
    """The narrow interface used by embedding jobs and retrieval callers."""

    async def embed(self, texts: list[str], task: EmbeddingTask) -> list[list[float]]: ...


def _estimated_tokens(texts: Sequence[str]) -> int:
    return sum((len(text) + 3) // 4 for text in texts)


def _single_input_limit(error: Exception) -> bool:
    message = str(error).lower()
    return "input" in message and any(
        phrase in message for phrase in ("single", "one input", "too many inputs")
    )


class VertexEmbedder:
    """Batch Vertex embeddings, retry transient errors, and expose request usage."""

    def __init__(
        self,
        *,
        provider: Provider | None = None,
        settings: Settings | None = None,
        subject: tuple[str, UUID] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.provider = provider or Provider(settings=self.settings)
        self.subject = subject
        self._input_tokens = 0

    @property
    def input_tokens(self) -> int:
        return self._input_tokens

    async def _request(self, texts: list[str], task: EmbeddingTask) -> object:
        model = self.settings.AI_EMBED_MODEL
        dimensions = self.settings.AI_EMBED_DIMS
        if not model:
            raise RuntimeError("AI_EMBED_MODEL must be configured to embed documents")
        if dimensions is None:
            raise RuntimeError("AI_EMBED_DIMS must be configured to embed documents")

        for attempt in range(_RETRY_ATTEMPTS):
            try:
                return await self.provider.embed_content(
                    model=model,
                    texts=texts,
                    task=task,
                    output_dimensionality=dimensions,
                )
            except Exception as error:
                if not self.provider.is_retryable(error) or attempt == _RETRY_ATTEMPTS - 1:
                    raise
                await asyncio.sleep(_RETRY_BASE_SECONDS * 2**attempt)
        raise RuntimeError("embedding service unavailable")

    async def _single_requests(self, texts: list[str], task: EmbeddingTask) -> list[object]:
        semaphore = asyncio.Semaphore(MAX_CONCURRENT_EMBED_REQUESTS)

        async def embed_one(text: str) -> object:
            async with semaphore:
                return await self._request([text], task)

        return list(await asyncio.gather(*(embed_one(text) for text in texts)))

    @staticmethod
    def _vectors(response: object) -> list[list[float]]:
        raw_embeddings = getattr(response, "embeddings", None)
        if not isinstance(raw_embeddings, Sequence) or isinstance(raw_embeddings, (str, bytes)):
            raise RuntimeError("embedding response did not contain vectors")
        vectors: list[list[float]] = []
        for raw_embedding in raw_embeddings:
            raw_values = getattr(raw_embedding, "values", None)
            if not isinstance(raw_values, Sequence) or isinstance(raw_values, (str, bytes)):
                raise RuntimeError("embedding response contained an invalid vector")
            vector = [float(value) for value in raw_values]
            if len(vector) != _VECTOR_WIDTH:
                raise RuntimeError(
                    f"embedding response has {len(vector)} dimensions; expected {_VECTOR_WIDTH}"
                )
            vectors.append(vector)
        return vectors

    @staticmethod
    def _response_tokens(response: object, texts: list[str]) -> int:
        metadata = getattr(response, "usage_metadata", None)
        raw_count = getattr(metadata, "prompt_token_count", None)
        if isinstance(raw_count, int) and raw_count > 0:
            return raw_count
        return _estimated_tokens(texts)

    async def embed(self, texts: list[str], task: EmbeddingTask) -> list[list[float]]:
        """Embed one bounded batch and retain its usage count for accounting."""

        if not texts:
            self._input_tokens = 0
            return []
        batch_size = self.settings.AI_EMBED_BATCH
        if batch_size <= 0:
            raise RuntimeError("AI_EMBED_BATCH must be a positive integer")

        self._input_tokens = 0
        vectors: list[list[float]] = []
        if batch_size == 1 and len(texts) > 1:
            responses = await self._single_requests(texts, task)
            self._input_tokens = sum(
                self._response_tokens(response, [text])
                for response, text in zip(responses, texts, strict=True)
            )
            vectors = [vector for response in responses for vector in self._vectors(response)]
        else:
            for start in range(0, len(texts), batch_size):
                batch = texts[start : start + batch_size]
                batch_vectors, input_tokens = await self._embed_batch(batch, task)
                vectors.extend(batch_vectors)
                self._input_tokens += input_tokens

        if len(vectors) != len(texts):
            raise RuntimeError("embedding response vector count did not match input count")
        return vectors

    async def _embed_batch(
        self, texts: list[str], task: EmbeddingTask
    ) -> tuple[list[list[float]], int]:
        if len(texts) == 1:
            response = await self._request(texts, task)
            return self._vectors(response), self._response_tokens(response, texts)

        try:
            response = await self._request(texts, task)
        except Exception as error:
            if not _single_input_limit(error):
                raise
            responses = await self._single_requests(texts, task)
            tokens = sum(
                self._response_tokens(item, [text])
                for item, text in zip(responses, texts, strict=True)
            )
            vectors = [vector for item in responses for vector in self._vectors(item)]
            return vectors, tokens
        return self._vectors(response), self._response_tokens(response, texts)


class FakeEmbedder:
    """Deterministic hash-based vectors for tests and offline development."""

    def __init__(self, dimensions: int | None = None) -> None:
        settings = get_settings()
        self.dimensions = dimensions or settings.AI_EMBED_DIMS or _VECTOR_WIDTH
        self._input_tokens = 0

    @property
    def input_tokens(self) -> int:
        return self._input_tokens

    async def embed(self, texts: list[str], task: EmbeddingTask) -> list[list[float]]:
        del task
        self._input_tokens = _estimated_tokens(texts)
        vectors: list[list[float]] = []
        for text in texts:
            digest = hashlib.sha256(text.encode("utf-8")).digest()
            vectors.append(
                [(digest[index % len(digest)] - 127.5) / 127.5 for index in range(self.dimensions)]
            )
        return vectors


__all__ = [
    "MAX_CONCURRENT_EMBED_REQUESTS",
    "Embedder",
    "EmbeddingTask",
    "FakeEmbedder",
    "VertexEmbedder",
]
