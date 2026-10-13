"""Document and document chunk persistence, API, and RLS tests."""

import os
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from app.config import Settings
from app.db.tenant import with_tenant
from app.integrations.storage import Storage, get_storage
from app.models.audit import AuditLog
from app.models.document import (
    Document,
    DocumentChunk,
    DocumentKind,
    DocumentSource,
    DocumentStatus,
    set_status,
    set_status_and_audit,
)
from app.models.import_mapping import ImportMapping
from app.models.import_run import ImportRun
from app.models.job import Job
from app.models.review import ReviewItem, ReviewKind
from app.models.tenant import Tenant
from app.services.review import route_to_review
from fastapi import FastAPI
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from tests.rls.probe import create_probe_role, drop_probe_role, probe_url


async def _tenant(db: AsyncSession, label: str) -> Tenant:
    suffix = uuid4().hex[:8]
    tenant = Tenant.new(
        name=f"Documents {label} {suffix}",
        auth_org_id=f"documents-{label}-{suffix}",
        slug=f"documents-{label}-{suffix}",
    )
    db.add(tenant)
    await db.flush()
    await db.commit()
    return tenant


def _document(
    tenant_id: UUID,
    *,
    sha256: str = "a" * 64,
    source: DocumentSource = DocumentSource.UPLOAD,
    kind: DocumentKind = DocumentKind.UNKNOWN,
    status: DocumentStatus = DocumentStatus.RECEIVED,
) -> Document:
    return Document(
        tenant_id=tenant_id,
        storage_key=f"documents/{uuid4()}",
        filename="quote.pdf",
        mime="application/pdf",
        size=128,
        sha256=sha256,
        source=source,
        kind=kind,
        status=status,
    )


@pytest_asyncio.fixture(scope="module")
async def probe_engine(settings: Settings, engine: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    """Use a real NOSUPERUSER/NOBYPASSRLS role for the isolation proof."""

    database_url = settings.DATABASE_URL_TEST
    if database_url is None:
        pytest.skip("DATABASE_URL_TEST is required for document RLS tests")
    admin_url = str(settings.DATABASE_URL_TEST_MIGRATE or database_url)
    await create_probe_role(admin_url)
    probe = create_async_engine(probe_url(str(database_url)), poolclass=NullPool)
    try:
        yield probe
    finally:
        await probe.dispose()
        await drop_probe_role(admin_url)


@pytest.mark.asyncio
async def test_create_row_and_unique_sha_per_tenant(db: AsyncSession) -> None:
    tenant_a = await _tenant(db, "unique-a")
    tenant_b = await _tenant(db, "unique-b")

    async with with_tenant(db, tenant_a.id):
        db.add(_document(tenant_a.id))
        await db.flush()
    async with with_tenant(db, tenant_b.id):
        db.add(_document(tenant_b.id))
        await db.flush()

    with pytest.raises(IntegrityError):
        async with with_tenant(db, tenant_a.id):
            db.add(_document(tenant_a.id))
            await db.flush()


async def test_status_audit_after_an_update_flush(db: AsyncSession) -> None:
    """The email pipeline flushes a meta change, then quarantines: the audit snapshot must not
    lazy-load the expired updated_at (MissingGreenlet under asyncio)."""

    tenant = await _tenant(db, "audit-after-update")
    async with with_tenant(db, tenant.id):
        document = _document(tenant.id, source=DocumentSource.EMAIL)
        db.add(document)
        await db.flush()
        document.meta = {"header_from": "billing@lookalike.example"}
        await db.flush()

        await set_status_and_audit(db, document, DocumentStatus.QUARANTINED, "sender_mismatch")

        assert document.status == DocumentStatus.QUARANTINED


def test_status_helper_rejects_backwards_transition() -> None:
    document = _document(uuid4(), status=DocumentStatus.EXTRACTED)

    with pytest.raises(ValueError, match="backwards"):
        set_status(document, DocumentStatus.PARSED)


def test_status_helper_allows_review_from_any_state() -> None:
    for state in DocumentStatus:
        document = _document(uuid4(), status=state)
        set_status(document, DocumentStatus.REVIEW)
        assert document.status == DocumentStatus.REVIEW


@pytest.mark.asyncio
async def test_chunk_cascade_on_document_delete(db: AsyncSession) -> None:
    tenant = await _tenant(db, "cascade")
    async with with_tenant(db, tenant.id):
        document = _document(tenant.id)
        db.add(document)
        await db.flush()
        chunk = DocumentChunk(
            tenant_id=tenant.id,
            document_id=document.id,
            page=1,
            ordinal=0,
            char_start=0,
            char_end=5,
            text="hello",
        )
        db.add(chunk)
        await db.flush()
        await db.delete(document)
        await db.flush()
        assert await db.scalar(select(DocumentChunk.id).where(DocumentChunk.id == chunk.id)) is None


@pytest.mark.asyncio
async def test_list_filters_and_pagination(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "list")
    async with with_tenant(db, tenant.id):
        db.add_all(
            [
                _document(tenant.id, sha256="1" * 64, kind=DocumentKind.QUOTE),
                _document(tenant.id, sha256="2" * 64, kind=DocumentKind.INVOICE),
                _document(
                    tenant.id,
                    sha256="3" * 64,
                    source=DocumentSource.EMAIL,
                    kind=DocumentKind.QUOTE,
                ),
            ]
        )
        await db.flush()

    response = await client.get(
        "/documents",
        params={"kind": DocumentKind.QUOTE.value, "limit": 1, "offset": 1},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert body["limit"] == 1
    assert body["offset"] == 1
    assert len(body["items"]) == 1


@pytest.mark.asyncio
async def test_delete_only_quarantined_or_failed_by_admin(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "delete")
    async with with_tenant(db, tenant.id):
        received = _document(tenant.id, sha256="4" * 64)
        failed = _document(tenant.id, sha256="5" * 64, status=DocumentStatus.FAILED)
        db.add_all([received, failed])
        await db.flush()

    admin = auth_headers(tenant.id, "admin", org_id=tenant.auth_org_id)
    buyer = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    failed_id = failed.id

    conflict = await client.delete(f"/documents/{received.id}", headers=admin)
    assert conflict.status_code == 409
    forbidden = await client.delete(f"/documents/{failed_id}", headers=buyer)
    assert forbidden.status_code == 403
    deleted = await client.delete(f"/documents/{failed_id}", headers=admin)
    assert deleted.status_code == 204


@pytest.mark.asyncio
async def test_rls_hides_other_tenant_documents_and_chunks(
    engine: AsyncEngine, probe_engine: AsyncEngine
) -> None:
    async with AsyncSession(bind=engine, expire_on_commit=False) as owner:
        tenant_a = await _tenant(owner, "rls-a")
        tenant_b = await _tenant(owner, "rls-b")
        async with with_tenant(owner, tenant_a.id):
            document_a = _document(tenant_a.id, sha256="6" * 64)
            owner.add(document_a)
            await owner.flush()
            owner.add(
                DocumentChunk(
                    tenant_id=tenant_a.id,
                    document_id=document_a.id,
                    ordinal=0,
                    char_start=0,
                    char_end=5,
                    text="alpha",
                )
            )
        async with with_tenant(owner, tenant_b.id):
            document_b = _document(tenant_b.id, sha256="7" * 64)
            owner.add(document_b)
            await owner.flush()
        await owner.commit()

    async with AsyncSession(bind=probe_engine, expire_on_commit=False) as probe:
        async with with_tenant(probe, tenant_a.id):
            documents = (await probe.scalars(select(Document))).all()
            chunks = (await probe.scalars(select(DocumentChunk))).all()
        assert [row.id for row in documents] == [document_a.id]
        assert [row.document_id for row in chunks] == [document_a.id]


@pytest.mark.asyncio
async def test_vector_column_accepts_1024_dims_and_rejects_others(db: AsyncSession) -> None:
    tenant = await _tenant(db, "vector")
    async with with_tenant(db, tenant.id):
        document = _document(tenant.id, sha256="8" * 64)
        db.add(document)
        await db.flush()
        db.add(
            DocumentChunk(
                tenant_id=tenant.id,
                document_id=document.id,
                ordinal=0,
                char_start=0,
                char_end=5,
                text="vector",
                embedding=[0.0] * 1024,
            )
        )
        await db.flush()

        db.add(
            DocumentChunk(
                tenant_id=tenant.id,
                document_id=document.id,
                ordinal=1,
                char_start=5,
                char_end=6,
                text="bad",
                embedding=[0.0] * 3,
            )
        )
        with pytest.raises(StatementError, match="1024"):
            await db.flush()


COVERS = [
    "DELETE /documents/{document_id}",
    "GET /documents",
    "GET /documents/counts",
    "GET /documents/{document_id}",
    "GET /documents/{document_id}/original",
    "PATCH /documents/{document_id}",
    "POST /documents/{document_id}/retry",
]


@pytest.mark.asyncio
async def test_email_document_is_named_by_its_subject(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """The list and the review queue read an email by its subject, not its Message-ID (#605)."""

    tenant = await _tenant(db, "display-name")
    email = _document(tenant.id, source=DocumentSource.EMAIL, kind=DocumentKind.EMAIL)
    email.filename = "<fwd-1@harborfresh.example.com>.eml"
    email.meta = {"subject": "Fwd: RE:  Quote for gloves"}
    async with with_tenant(db, tenant.id):
        db.add(email)
        await db.flush()
        await route_to_review(
            db,
            kind=ReviewKind.SENDER_MISMATCH.value,
            subject_type="document",
            subject_id=email.id,
            reason="sender_mismatch",
        )
        await db.flush()
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    [listed] = (await client.get("/documents", headers=headers)).json()["items"]
    [review] = (await client.get("/review?status=open", headers=headers)).json()

    assert (listed["display_name"], listed["filename"]) == (
        "Quote for gloves",
        "<fwd-1@harborfresh.example.com>.eml",
    )
    assert review["subject_summary"] == "Quote for gloves"


@pytest.mark.asyncio
async def test_groups_partition_documents_and_counts_match(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """Every document is in exactly one group; counts and the group filter agree (#772)."""

    tenant = await _tenant(db, "groups")
    added: dict[str, list[Document]] = {
        g: [] for g in ("working", "needs_you", "held", "failed", "done")
    }

    def add(group: str, status: DocumentStatus, **values: object) -> None:
        document = _document(tenant.id, sha256=uuid4().hex.ljust(64, "0"), status=status)
        for name, value in values.items():
            setattr(document, name, value)
        db.add(document)
        added[group].append(document)

    async with with_tenant(db, tenant.id):
        add("working", DocumentStatus.RECEIVED)
        add("working", DocumentStatus.CLASSIFIED)
        add("needs_you", DocumentStatus.REVIEW)
        add("needs_you", DocumentStatus.CLASSIFIED, mime="text/csv", filename="po.csv")
        add("held", DocumentStatus.QUARANTINED)
        add("failed", DocumentStatus.FAILED)
        add("failed", DocumentStatus.PARSED, meta={"pipeline": {"classify": {"status": "dead"}}})
        add("done", DocumentStatus.EXTRACTED)
        add("done", DocumentStatus.CLASSIFIED, kind=DocumentKind.EMAIL)
        await db.flush()
        expected = {group: [str(d.id) for d in docs] for group, docs in added.items()}
        await db.commit()
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    counts = (await client.get("/documents/counts", headers=headers)).json()
    assert counts == {"total": 9, "working": 2, "needs_you": 2, "held": 1, "failed": 2, "done": 2}

    for group, ids in expected.items():
        listed = (await client.get(f"/documents?group={group}", headers=headers)).json()
        assert sorted(item["id"] for item in listed["items"]) == sorted(ids)

    attention = (
        await client.get("/documents?group=needs_you&group=held&group=failed", headers=headers)
    ).json()
    assert attention["total"] == 5


@pytest.mark.asyncio
async def test_a_spreadsheet_moves_through_groups_with_its_import(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """Running import is working, a finished one done, a run that only failed is failed (#773)."""

    tenant = await _tenant(db, "import-groups")
    async with with_tenant(db, tenant.id):
        mapping = ImportMapping(
            tenant_id=tenant.id, name="PO", template="po", column_map={}, tax_convention="exclusive"
        )
        db.add(mapping)
        sheets = {}
        for label in ("running", "done", "failed", "retried"):
            sheet = _document(
                tenant.id, sha256=uuid4().hex.ljust(64, "0"), status=DocumentStatus.CLASSIFIED
            )
            sheet.mime, sheet.filename = "text/csv", f"{label}.csv"
            db.add(sheet)
            sheets[label] = sheet
        await db.flush()

        def run(sheet: Document, status: str) -> ImportRun:
            return ImportRun(
                tenant_id=tenant.id, document_id=sheet.id, mapping_id=mapping.id, status=status
            )

        db.add_all(
            [
                run(sheets["running"], "running"),
                run(sheets["done"], "done"),
                run(sheets["failed"], "failed"),
                run(sheets["retried"], "failed"),
                run(sheets["retried"], "done"),
            ]
        )
        await db.flush()
        await db.commit()
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    counts = (await client.get("/documents/counts", headers=headers)).json()

    assert counts == {"total": 4, "working": 1, "needs_you": 0, "held": 0, "failed": 1, "done": 2}


async def _stopped_document(
    db: AsyncSession, tenant: Tenant, status: DocumentStatus, meta: dict[str, object]
) -> Document:
    async with with_tenant(db, tenant.id):
        document = _document(tenant.id, sha256=uuid4().hex.ljust(64, "0"), status=status)
        document.meta = meta
        db.add(document)
        await db.flush()
        await db.commit()
    return document


@pytest.mark.asyncio
async def test_retry_restarts_a_failed_document(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "retry-failed")
    document = await _stopped_document(
        db, tenant, DocumentStatus.FAILED, {"pipeline": {"parse": {"status": "failed"}}}
    )

    response = await client.post(
        f"/documents/{document.id}/retry",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "received"
    assert body["meta"]["pipeline"]["parse"]["status"] == "queued"
    async with with_tenant(db, tenant.id):
        job = await db.scalar(
            select(Job).where(
                Job.name == "parse_document", Job.payload["document_id"].astext == str(document.id)
            )
        )
    assert job is not None


@pytest.mark.asyncio
async def test_retry_dismisses_the_dead_stage_review(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "retry-dead")
    document = await _stopped_document(
        db, tenant, DocumentStatus.REVIEW, {"pipeline": {"extract": {"status": "dead"}}}
    )
    async with with_tenant(db, tenant.id):
        await route_to_review(
            db,
            kind=ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
            subject_type="document",
            subject_id=document.id,
            reason="stage_dead:extract",
        )
        await db.commit()

    response = await client.post(
        f"/documents/{document.id}/retry",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    async with with_tenant(db, tenant.id):
        review = await db.scalar(select(ReviewItem).where(ReviewItem.subject_id == document.id))
    assert review is not None
    assert review.status != "open"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [DocumentStatus.QUARANTINED, DocumentStatus.EXTRACTED])
async def test_retry_refuses_a_held_or_finished_document(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    status: DocumentStatus,
) -> None:
    tenant = await _tenant(db, f"retry-no-{status.value[:4]}")
    document = await _stopped_document(
        db, tenant, status, {"pipeline": {"extract": {"status": "dead"}}}
    )

    response = await client.post(
        f"/documents/{document.id}/retry",
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 409
    assert response.json()["type"] == "document_not_retryable"


_DONE = {"status": "completed"}


@pytest.mark.asyncio
async def test_change_kind_reads_the_document_again_from_classify(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """A buyer's new kind sticks, and the pipeline reruns from classify keeping parse and embed."""

    tenant = await _tenant(db, "kind-change")
    stages = {"parse": _DONE, "classify": _DONE, "embed": _DONE, "extract": _DONE}
    document = await _stopped_document(db, tenant, DocumentStatus.REVIEW, {"pipeline": stages})
    async with with_tenant(db, tenant.id):
        await route_to_review(
            db,
            kind=ReviewKind.LOW_CONFIDENCE_EXTRACTION.value,
            subject_type="document",
            subject_id=document.id,
            reason="classification_confidence",
        )
        await db.commit()

    response = await client.patch(
        f"/documents/{document.id}",
        json={"kind": "quote"},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    body = response.json()
    assert (body["kind"], body["status"], body["meta"]["kind_source"]) == (
        "quote",
        "parsed",
        "user",
    )
    pipeline = body["meta"]["pipeline"]
    assert {stage: entry["status"] for stage, entry in pipeline.items()} == {
        "parse": "completed",
        "embed": "completed",
        "classify": "queued",
    }
    async with with_tenant(db, tenant.id):
        job = await db.scalar(
            select(Job).where(
                Job.name == "classify_document",
                Job.payload["document_id"].astext == str(document.id),
            )
        )
        review = await db.scalar(select(ReviewItem).where(ReviewItem.subject_id == document.id))
        audit_row = await db.scalar(
            select(AuditLog).where(
                AuditLog.entity_id == document.id, AuditLog.action == "document.kind"
            )
        )
    assert job is not None
    assert review is not None
    assert review.status == "dismissed"
    assert audit_row is not None
    assert audit_row.actor_id is not None
    assert audit_row.before is not None
    assert audit_row.before["kind"] == "unknown"


@pytest.mark.asyncio
async def test_change_kind_before_classify_only_records_the_choice(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    tenant = await _tenant(db, "kind-early")
    document = await _stopped_document(db, tenant, DocumentStatus.RECEIVED, {})

    response = await client.patch(
        f"/documents/{document.id}",
        json={"kind": "contract"},
        headers=auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id),
    )

    assert response.status_code == 200
    body = response.json()
    assert (body["kind"], body["status"], body["meta"]) == (
        "contract",
        "received",
        {"kind_source": "user"},
    )


@pytest.mark.asyncio
async def test_change_kind_refusals(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """Held, read or imported files keep their kind; a busy one waits; the kind fits the file."""

    tenant = await _tenant(db, "kind-refused")
    held = await _stopped_document(db, tenant, DocumentStatus.QUARANTINED, {})
    read = await _stopped_document(db, tenant, DocumentStatus.EXTRACTED, {})
    busy = await _stopped_document(db, tenant, DocumentStatus.CLASSIFIED, {})
    sheet = await _stopped_document(db, tenant, DocumentStatus.CLASSIFIED, {})
    async with with_tenant(db, tenant.id):
        sheet.mime = "text/csv"
        mapping = ImportMapping(
            tenant_id=tenant.id, name="PO", template="po", column_map={}, tax_convention="exclusive"
        )
        db.add(mapping)
        await db.flush()
        db.add(
            ImportRun(
                tenant_id=tenant.id, document_id=sheet.id, mapping_id=mapping.id, status="done"
            )
        )
        db.add(
            Job.new(
                name="embed_document",
                payload={"document_id": str(busy.id)},
                idempotency_key=f"embed:{busy.id}",
                tenant_id=tenant.id,
            )
        )
        await db.flush()
        await db.execute(
            update(Job).where(Job.idempotency_key == f"embed:{busy.id}").values(status="running")
        )
        await db.commit()
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    # Read before the first refusal: its rollback expires every loaded row.
    held_id, read_id, busy_id, sheet_id = held.id, read.id, busy.id, sheet.id

    async def patch(document_id: UUID, kind: str) -> tuple[int, str]:
        response = await client.patch(
            f"/documents/{document_id}", json={"kind": kind}, headers=headers
        )
        return response.status_code, str(response.json().get("type", ""))

    assert await patch(held_id, "quote") == (409, "document_kind_locked")
    assert await patch(read_id, "invoice") == (409, "document_kind_locked")
    assert await patch(sheet_id, "item_list") == (409, "document_kind_locked")
    assert await patch(busy_id, "invoice") == (409, "document_busy")
    assert await patch(busy_id, "po") == (422, "kind_mime_mismatch")
    assert (await patch(busy_id, "email"))[0] == 422


@pytest.fixture
def storage(app: FastAPI) -> Storage:
    client = Storage(
        endpoint=os.environ.get("STORAGE_ENDPOINT", "http://localhost:9000"),
        bucket=os.environ.get("STORAGE_BUCKET", "apron-test"),
        access_key=os.environ.get("STORAGE_ACCESS_KEY", "apron"),
        secret_key=os.environ.get("STORAGE_SECRET_KEY", "apronapron"),
    )
    app.dependency_overrides[get_storage] = lambda: client
    return client


@pytest.mark.asyncio
async def test_open_original_returns_a_short_lived_presigned_link(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    storage: Storage,
) -> None:
    tenant = await _tenant(db, "original")
    data = b"%PDF-1.4 original"
    stored = await _stopped_document(db, tenant, DocumentStatus.EXTRACTED, {})
    removed = await _stopped_document(db, tenant, DocumentStatus.EXTRACTED, {})
    missing = await _stopped_document(db, tenant, DocumentStatus.EXTRACTED, {})
    foreign = await _stopped_document(db, tenant, DocumentStatus.EXTRACTED, {})
    async with with_tenant(db, tenant.id):
        for document in (stored, removed, missing):
            document.storage_key = f"t/{tenant.id}/doc/{uuid4()}/quote.pdf"
        foreign.storage_key = f"t/{uuid4()}/doc/{uuid4()}/quote.pdf"
        removed.raw_deleted_at = datetime.now(UTC)
        await db.commit()
    storage.put_bytes(stored.storage_key, data, "application/pdf")
    storage.put_bytes(foreign.storage_key, data, "application/pdf")
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)
    refusals = ((removed.id, 410), (missing.id, 404), (foreign.id, 404))

    response = await client.get(f"/documents/{stored.id}/original", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert datetime.fromisoformat(body["expires_at"]) <= datetime.now(UTC) + timedelta(minutes=5)
    async with httpx.AsyncClient() as plain:
        fetched = await plain.get(body["url"])
    assert fetched.status_code == 200
    assert fetched.content == data
    assert fetched.headers["content-disposition"].startswith("inline")

    for document_id, status in refusals:
        refused = await client.get(f"/documents/{document_id}/original", headers=headers)
        assert refused.status_code == status, document_id


@pytest.mark.asyncio
async def test_a_waiting_spreadsheet_says_how_many_columns_to_map(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """Required fields its headers do not fill by name, as the mapping screen first shows them."""

    tenant = await _tenant(db, "columns-to-map")
    columns = ["PO Number", "Order Date", "Supplier", "Description", "Qty", "Unit Price"]
    chosen = await _stopped_document(
        db, tenant, DocumentStatus.CLASSIFIED, {"kind_source": "user", "columns": columns}
    )
    detected = await _stopped_document(db, tenant, DocumentStatus.CLASSIFIED, {"columns": columns})
    async with with_tenant(db, tenant.id):
        for document in (chosen, detected):
            document.mime, document.kind = "text/csv", DocumentKind.PO.value
        await db.commit()
    headers = auth_headers(tenant.id, "buyer", org_id=tenant.auth_org_id)

    body = (await client.get(f"/documents/{chosen.id}", headers=headers)).json()
    other = (await client.get(f"/documents/{detected.id}", headers=headers)).json()

    # supplier_name ("Supplier"), quantity ("Qty") and currency (no column, no default).
    assert body["columns_to_map"] == 3
    assert other["columns_to_map"] is None
