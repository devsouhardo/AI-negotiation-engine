"""Weekly buyer digest (#268): build, render, job idempotency, skips, Resend."""

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from app.config import get_settings
from app.db.guard import current_tenant_id
from app.db.tenant import with_tenant
from app.integrations import resend
from app.jobs.weekly_digest import weekly_digest
from app.models.approval import Approval, ApprovalStatus
from app.models.digest import DigestSend, UserSettings
from app.models.evidence import EvidenceRole, EvidenceSourceType, EvidenceSubjectType
from app.models.item import CanonicalItem
from app.models.negotiation import Negotiation, NegotiationMessage, NegotiationState, RiskTier
from app.models.opportunity import Opportunity
from app.models.price_observation import PriceObservation, SourceType
from app.models.savings import SavingsEvent, SavingsStage
from app.models.supplier import Supplier
from app.models.tenant import AppUser, Membership, Tenant
from app.models.tenant_settings import TenantSettings
from app.routers import digest as digest_router
from app.services import digest as digest_service
from app.services import evidence as evidence_service
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from syrupy.assertion import SnapshotAssertion

# Fixed ids so the rendered text is stable enough to snapshot.
_TENANT_ID = UUID("00000000-0000-7000-8000-000000000001")
_USER_ID = UUID("00000000-0000-7000-8000-000000000002")
_NEGOTIATION_ID = UUID("00000000-0000-7000-8000-000000000003")
_OPPORTUNITY_IDS = [UUID(f"00000000-0000-7000-8000-0000000000{n:02d}") for n in range(10, 16)]

# (confidence, identified_savings): the unverified one is the biggest and must
# never be listed; the rest come out in descending savings order.
_OPPORTUNITIES: list[tuple[str, str]] = [
    ("unverified", "99000"),
    ("verified", "18500"),
    ("probable", "12000"),
    ("verified", "9000"),
    ("probable", "4200"),
    ("verified", "1500"),
]


class _Fixture:
    def __init__(self, tenant: Tenant, user: AppUser) -> None:
        self.tenant = tenant
        self.user = user


async def _fixture(  # noqa: PLR0913 -- one flat builder for every digest input
    db: AsyncSession,
    label: str,
    *,
    digest_enabled: bool = True,
    opt_out: bool = False,
    with_content: bool = True,
    with_waiting: bool = True,
    fixed_ids: bool = False,
    role: Literal["admin", "buyer"] = "buyer",
) -> _Fixture:
    suffix = uuid4().hex[:10]
    tenant = Tenant.new(name=f"Harbor Fresh {label}", auth_org_id=f"digest-{label}-{suffix}")
    user = AppUser(
        auth_user_id=f"digest-user-{label}-{suffix}",
        email=f"priya.nair+{suffix}@harborfresh.example",
        name="Priya Nair",
    )
    if fixed_ids:
        tenant.id = _TENANT_ID
        user.id = _USER_ID
    db.add_all([tenant, user])
    await db.flush()
    await db.commit()

    async with with_tenant(db, tenant.id):
        settings = TenantSettings.new(tenant.id)
        settings.digest_enabled = digest_enabled
        db.add(settings)
        db.add(Membership(tenant_id=tenant.id, user_id=user.id, role=role))
        if opt_out:
            db.add(UserSettings(tenant_id=tenant.id, user_id=user.id, digest_opt_out=True))
        supplier = Supplier.new(
            tenant_id=tenant.id, name="Meridian Supplies", normalized_name=f"meridian-{suffix}"
        )
        item = CanonicalItem.new(
            tenant_id=tenant.id, name="Nitrile gloves, medium", base_unit="each"
        )
        db.add_all([supplier, item])
        await db.flush()
        observation = PriceObservation.new(
            tenant_id=tenant.id,
            canonical_item_id=item.id,
            supplier_id=supplier.id,
            source_type=SourceType.INVOICE,
            source_id=uuid4(),
            observed_at=datetime.now(UTC),
            quoted_price=Decimal("0.52"),
            quoted_unit="each",
            currency="USD",
        )
        db.add(observation)
        await db.flush()

        if with_content:
            for index, (confidence, savings) in enumerate(_OPPORTUNITIES):
                opportunity = Opportunity.new(
                    tenant_id=tenant.id,
                    kind="cheaper_quote",
                    supplier_id=supplier.id,
                    canonical_item_id=item.id,
                    baseline_observation_id=observation.id,
                    alternative_type="price_observation",
                    alternative_id=observation.id,
                    confidence=confidence,
                    # The ledger forbids a savings figure on an unverified row.
                    identified_savings=None if confidence == "unverified" else Decimal(savings),
                    currency="USD",
                    annual_volume=Decimal("120000"),
                    dedupe_key=f"opp-{label}-{index}",
                    last_scanned_at=datetime.now(UTC),
                )
                if fixed_ids:
                    opportunity.id = _OPPORTUNITY_IDS[index]
                db.add(opportunity)
                await db.flush()
                calc = await evidence_service.create(
                    session=db,
                    source_type=EvidenceSourceType.PRICE_OBSERVATION,
                    source_id=observation.id,
                    quoted_text=f"(0.52 - 0.45) x 120,000 = {savings} USD/yr",
                )
                await evidence_service.link(
                    session=db,
                    subject_type=EvidenceSubjectType.OPPORTUNITY,
                    subject_id=opportunity.id,
                    evidence_id=calc.id,
                    role=EvidenceRole.CALC,
                )
            month_start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0)
            db.add(
                SavingsEvent.new(
                    tenant_id=tenant.id,
                    canonical_item_id=item.id,
                    supplier_id=supplier.id,
                    baseline_price=Decimal("0.52"),
                    baseline_source="invoice",
                    baseline_observation_id=observation.id,
                    baseline_date=month_start.date(),
                    quantity=Decimal("120000"),
                    currency="USD",
                    identified_savings=Decimal("8400"),
                    agreed_savings=Decimal("8400"),
                    realized_savings=Decimal("2100"),
                    identified_at=month_start,
                    agreed_at=month_start,
                    realized_at=month_start + timedelta(hours=1),
                    status=SavingsStage.REALIZED,
                )
            )
            # Still at the agreed stage: this is what "agreed but not yet invoiced" sums.
            db.add(
                SavingsEvent.new(
                    tenant_id=tenant.id,
                    canonical_item_id=item.id,
                    supplier_id=supplier.id,
                    baseline_price=Decimal("0.52"),
                    baseline_source="invoice",
                    baseline_observation_id=observation.id,
                    baseline_date=month_start.date(),
                    quantity=Decimal("90000"),
                    currency="USD",
                    identified_savings=Decimal("6300"),
                    agreed_savings=Decimal("6300"),
                    identified_at=month_start - timedelta(days=40),
                    agreed_at=month_start - timedelta(days=30),
                    status=SavingsStage.AGREED,
                )
            )

        if with_waiting:
            negotiation = Negotiation.new(
                tenant_id=tenant.id,
                supplier_id=supplier.id,
                canonical_item_id=item.id,
                owner_user_id=user.id,
                currency="USD",
                state=NegotiationState.COUNTER,
                round=1,
                target_price=Decimal("0.455"),
                walk_away_price=Decimal("0.475"),
                reference_price=Decimal("0.488"),
            )
            if fixed_ids:
                negotiation.id = _NEGOTIATION_ID
            db.add(negotiation)
            await db.flush()
            db.add(
                NegotiationMessage.new(
                    tenant_id=tenant.id,
                    negotiation_id=negotiation.id,
                    round=1,
                    direction="in",
                    status="received",
                    body="We can do 0.468 DAP, Net 30.",
                    classification={"kind": "counter", "counter_price": "0.468"},
                )
            )
            db.add(
                Approval.new(
                    tenant_id=tenant.id,
                    subject_type="negotiation_message",
                    subject_id=uuid4(),
                    risk_tier=RiskTier.HIGH,
                    requested_by=user.id,
                    reason="Strategic supplier price-rollback request",
                    status=ApprovalStatus.PENDING,
                )
            )
        await db.flush()
    return _Fixture(tenant, user)


def _headers(
    fixture: _Fixture,
    auth_headers: Callable[..., dict[str, str]],
    role: Literal["admin", "buyer"] = "buyer",
) -> dict[str, str]:
    return auth_headers(
        fixture.tenant.id,
        role,
        user_id=fixture.user.auth_user_id,
        org_id=fixture.tenant.auth_org_id,
    )


class _FakeResend:
    def __init__(self) -> None:
        self.calls: list[dict[str, str]] = []

    async def __call__(
        self, *, to: str, subject: str, html: str, text: str, idempotency_key: str
    ) -> str:
        self.calls.append(
            {
                "to": to,
                "subject": subject,
                "html": html,
                "text": text,
                "idempotency_key": idempotency_key,
            }
        )
        return f"msg_{len(self.calls)}"


@pytest.fixture
def fake_resend(monkeypatch: pytest.MonkeyPatch) -> _FakeResend:
    fake = _FakeResend()
    monkeypatch.setattr(resend, "send", fake)
    monkeypatch.setattr(resend, "configured", lambda: True)
    return fake


async def _run_job(db: AsyncSession, tenant_id: UUID) -> None:
    async with with_tenant(db, tenant_id):
        await weekly_digest(db, {})


async def _sends(db: AsyncSession, tenant_id: UUID) -> list[DigestSend]:
    async with with_tenant(db, tenant_id):
        return list((await db.scalars(select(DigestSend))).all())


async def test_build_top_five_excludes_unverified(db: AsyncSession) -> None:
    fixture = await _fixture(db, "top5")
    async with with_tenant(db, fixture.tenant.id):
        digest = await digest_service.build(db, fixture.user)
    assert [row.confidence for row in digest.opportunities] == [
        "verified",
        "probable",
        "verified",
        "probable",
        "verified",
    ]
    assert [row.identified_savings for row in digest.opportunities] == [
        Decimal(value) for value in ("18500", "12000", "9000", "4200", "1500")
    ]
    assert digest.opportunities[0].evidence == "(0.52 - 0.45) x 120,000 = 18500 USD/yr"
    assert digest.opportunities[0].title == "Switch Nitrile gloves, medium to Meridian Supplies"
    assert digest.opportunities[0].url.endswith(f"/opportunities?id={digest.opportunities[0].id}")
    assert digest.subject == "5 savings worth 45,200.00 USD a year · 1 approval waiting"


_ROUTE_TREE = Path(__file__).parents[4] / "apps" / "web" / "src" / "routeTree.gen.ts"


async def test_opportunity_url_matches_web_route(db: AsyncSession) -> None:
    """Every digest opportunity link opens a real web route, not a not-found page (#609)."""

    fixture = await _fixture(db, "routes")
    async with with_tenant(db, fixture.tenant.id):
        digest = await digest_service.build(db, fixture.user)

    routes = set(re.findall(r"^  '(/[^']*)'", _ROUTE_TREE.read_text(), re.MULTILINE))
    assert digest.opportunities
    for row in digest.opportunities:
        url = urlsplit(row.url)
        assert url.path in routes
        assert parse_qs(url.query) == {"id": [str(row.id)]}


async def test_waiting_block_lists_pending_approval_and_counter(db: AsyncSession) -> None:
    fixture = await _fixture(db, "waiting")
    async with with_tenant(db, fixture.tenant.id):
        digest = await digest_service.build(db, fixture.user)
    kinds = [(row.kind, row.text) for row in digest.waiting]
    assert kinds == [
        (
            "approval",
            "High-risk approval requested by Priya Nair: Strategic supplier price-rollback request",
        ),
        ("counter", "Meridian Supplies countered at 0.468 USD on Nitrile gloves, medium"),
    ]
    assert digest.waiting[0].url.endswith("/approvals")
    assert digest.waiting[1].url.endswith(f"/negotiations/{_NEGOTIATION_ID}") or digest.waiting[
        1
    ].url.startswith("http")
    assert digest.realized_this_month == Decimal("2100")
    assert digest.agreed_not_invoiced == Decimal("6300")


async def test_render_text_snapshot_matches_mock_structure(
    db: AsyncSession, snapshot: SnapshotAssertion
) -> None:
    fixture = await _fixture(db, "snapshot", fixed_ids=True)
    async with with_tenant(db, fixture.tenant.id):
        digest = await digest_service.build(db, fixture.user)
    # CI and local runs configure different WEB_BASE_URLs; the links are
    # asserted structurally elsewhere, so the snapshot holds a placeholder.
    text = digest_service.render_text(digest).replace(digest.base_url, "<web>")
    assert text == snapshot
    html = digest_service.render_html(digest)
    assert "<img" not in html
    assert digest.opportunities[0].title in html
    # The HTML part says what the text part says, as the approved preview reads (#797).
    assert "About 18,500.00 USD a year" in html
    assert "Review in APRON" in html
    assert "Realized this month" in html


def test_week_is_the_monday_to_sunday_before_now_in_the_tenant_timezone() -> None:
    """The Monday job and a preview later that week both name the week just ended (#797)."""

    monday = datetime(2026, 10, 12, 7, 0, tzinfo=UTC)
    assert digest_service.week_label(monday) == "Oct 5 to Oct 11, 2026"
    assert digest_service.week_label(monday + timedelta(days=3)) == "Oct 5 to Oct 11, 2026"
    # Sunday night in UTC is already Monday in Dhaka.
    sunday_night = datetime(2026, 10, 11, 23, 0, tzinfo=UTC)
    assert digest_service.week_label(sunday_night) == "Sep 28 to Oct 4, 2026"
    assert digest_service.week_label(sunday_night, "Asia/Dhaka") == "Oct 5 to Oct 11, 2026"
    assert (
        digest_service.week_label(datetime(2027, 1, 4, tzinfo=UTC)) == "Dec 28, 2026 to Jan 3, 2027"
    )


async def test_idempotent_per_week_no_resend(db: AsyncSession, fake_resend: _FakeResend) -> None:
    fixture = await _fixture(db, "idempotent")
    await _run_job(db, fixture.tenant.id)
    await _run_job(db, fixture.tenant.id)
    assert len(fake_resend.calls) == 1
    sends = await _sends(db, fixture.tenant.id)
    assert len(sends) == 1
    assert sends[0].message_id == "msg_1"
    assert sends[0].user_id == fixture.user.id


async def test_opt_out_and_tenant_disabled_skip(db: AsyncSession, fake_resend: _FakeResend) -> None:
    opted_out = await _fixture(db, "optout", opt_out=True)
    await _run_job(db, opted_out.tenant.id)
    disabled = await _fixture(db, "disabled", digest_enabled=False)
    await _run_job(db, disabled.tenant.id)
    assert fake_resend.calls == []
    assert await _sends(db, opted_out.tenant.id) == []
    assert await _sends(db, disabled.tenant.id) == []


async def test_nothing_to_report_skips(db: AsyncSession, fake_resend: _FakeResend) -> None:
    fixture = await _fixture(db, "empty", with_content=False, with_waiting=False)
    await _run_job(db, fixture.tenant.id)
    assert fake_resend.calls == []
    assert await _sends(db, fixture.tenant.id) == []


async def test_resend_called_with_idempotency_key(
    db: AsyncSession, fake_resend: _FakeResend
) -> None:
    fixture = await _fixture(db, "resend")
    await _run_job(db, fixture.tenant.id)
    assert len(fake_resend.calls) == 1
    call = fake_resend.calls[0]
    week = datetime.now(UTC).date().isocalendar()
    assert call["idempotency_key"] == (
        f"digest:{fixture.tenant.id}:{fixture.user.id}:{week.year}-W{week.week:02d}"
    )
    assert call["to"] == fixture.user.email
    assert call["subject"].startswith("5 savings worth")
    assert "Waiting on you" in call["text"]
    assert current_tenant_id.get() is None


async def test_preview_and_opt_out_endpoints(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    fixture = await _fixture(db, "preview")
    headers = _headers(fixture, auth_headers)

    preview = await client.get("/digest/preview", headers=headers)
    assert preview.status_code == 200, preview.text
    assert preview.headers["content-type"].startswith("text/html")
    assert preview.text.startswith("<!doctype html>")
    assert "Weekly digest" in preview.text

    me = (await client.get("/me/digest", headers=headers)).json()
    next_send = datetime.fromisoformat(me.pop("next_send_at"))
    assert me == {
        "digest_opt_out": False,
        "tenant_digest_enabled": True,
        "send_test_available": False,
        "to": fixture.user.email,
    }
    # The tenant's timezone is UTC: the next Monday 07:00 slot, within a week.
    assert (next_send.weekday(), next_send.hour, next_send.minute) == (0, 7, 0)
    assert timedelta(0) < next_send - datetime.now(UTC) <= timedelta(days=7)

    changed = await client.put("/me/digest", headers=headers, json={"digest_opt_out": True})
    assert changed.status_code == 200, changed.text
    assert changed.json()["digest_opt_out"] is True
    # Nothing is scheduled for a person who opted out.
    assert changed.json()["next_send_at"] is None
    again = await client.put("/me/digest", headers=headers, json={"digest_opt_out": False})
    assert again.json()["digest_opt_out"] is False
    assert again.json()["next_send_at"] is not None


async def test_next_send_is_monday_seven_in_the_tenant_timezone(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    """The screen's "Next: Monday ..." is the cron slot the worker fires, in tenant time (#794)."""

    fixture = await _fixture(db, "next-send", with_content=False, with_waiting=False)
    headers = _headers(fixture, auth_headers)

    async def set_tenant(**values: object) -> dict[str, object]:
        async with with_tenant(db, fixture.tenant.id):
            settings = await db.scalar(
                select(TenantSettings).where(TenantSettings.tenant_id == fixture.tenant.id)
            )
            assert settings is not None
            for key, value in values.items():
                setattr(settings, key, value)
            await db.flush()
        response = await client.get("/me/digest", headers=headers)
        assert response.status_code == 200, response.text
        body: dict[str, object] = response.json()
        return body

    me = await set_tenant(timezone="Asia/Dhaka")
    local = datetime.fromisoformat(str(me["next_send_at"])).astimezone(ZoneInfo("Asia/Dhaka"))
    assert (local.weekday(), local.hour, local.minute) == (0, 7, 0)

    off = await set_tenant(digest_enabled=False)
    assert (off["tenant_digest_enabled"], off["next_send_at"]) == (False, None)


async def test_preview_says_when_there_is_nothing_to_report(
    client: httpx.AsyncClient, db: AsyncSession, auth_headers: Callable[..., dict[str, str]]
) -> None:
    """The job skips an empty digest, so the screen shows "nothing to report" instead (#794)."""

    fixture = await _fixture(db, "empty", with_content=False, with_waiting=False)
    preview = await client.get("/digest/preview/json", headers=_headers(fixture, auth_headers))
    assert preview.status_code == 200, preview.text
    assert preview.json()["has_content"] is False


async def test_preview_from_is_null_until_a_sender_is_set_up(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The screen says "sender not set up" instead of showing an env var name (#794)."""

    fixture = await _fixture(db, "from", with_content=False, with_waiting=False)
    headers = _headers(fixture, auth_headers)
    for configured in (None, "APRON digest <digest@example.com>"):
        settings = get_settings().model_copy(update={"DIGEST_FROM": configured})
        monkeypatch.setattr(digest_router, "get_settings", lambda settings=settings: settings)
        body = (await client.get("/digest/preview/json", headers=headers)).json()
        assert body["from_address"] == configured


async def test_preview_json_and_send_test(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    fake_resend: _FakeResend,
) -> None:
    """#271: the screen reads the header fields as JSON; an admin can send one test per hour."""

    fixture = await _fixture(db, "sendtest", role="admin")
    admin = _headers(fixture, auth_headers, "admin")
    buyer = auth_headers(
        fixture.tenant.id, "buyer", user_id="sendtest-buyer", org_id=fixture.tenant.auth_org_id
    )

    preview = await client.get("/digest/preview/json", headers=admin)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert set(body) == {"from_address", "to", "subject", "week", "html", "text", "has_content"}
    assert body["has_content"] is True
    assert body["to"] == fixture.user.email
    assert body["subject"].startswith("5 savings worth")
    assert re.fullmatch(
        r"[A-Z][a-z]{2} \d{1,2}(, \d{4})? to [A-Z][a-z]{2} \d{1,2}, \d{4}", body["week"]
    )
    assert body["html"].startswith("<!doctype html>")

    forbidden = await client.post("/digest/send-test", headers=buyer)
    assert forbidden.status_code == 403, forbidden.text

    sent = await client.post("/digest/send-test", headers=admin)
    assert sent.status_code == 200, sent.text
    assert sent.json() == {"message_id": "msg_1", "to": fixture.user.email}
    assert fake_resend.calls[0]["idempotency_key"].startswith(
        f"digest-test:{fixture.tenant.id}:{fixture.user.id}:"
    )

    again = await client.post("/digest/send-test", headers=admin)
    assert again.status_code == 429, again.text
    assert again.json()["type"] == "rate_limited"
    assert len(fake_resend.calls) == 1


def _resend_replies(monkeypatch: pytest.MonkeyPatch, response: httpx.Response) -> None:
    """Configure Resend and answer every call with ``response`` instead of the network."""

    settings = get_settings().model_copy(
        update={"RESEND_API_KEY": SecretStr("invalid"), "DIGEST_FROM": "buyer@example.com"}
    )
    monkeypatch.setattr(resend, "get_settings", lambda: settings)
    transport = httpx.MockTransport(lambda _request: response)
    monkeypatch.setattr(httpx, "AsyncClient", partial(httpx.AsyncClient, transport=transport))


async def test_send_test_resend_401_is_problem_details_not_500(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#564: a revoked or invalid key is a deployment state, like an unset one."""

    fixture = await _fixture(db, "resend401", role="admin")
    tenant_id = fixture.tenant.id  # a failed send rolls back and expires the instance
    _resend_replies(monkeypatch, httpx.Response(401, json={"message": "API key is invalid"}))

    response = await client.post(
        "/digest/send-test", headers=_headers(fixture, auth_headers, "admin")
    )

    assert response.status_code == 409, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["type"] == "resend_rejected"
    assert await _sends(db, tenant_id) == []


async def test_send_test_resend_5xx_is_502_and_no_send_row(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await _fixture(db, "resend5xx", role="admin")
    tenant_id = fixture.tenant.id
    _resend_replies(monkeypatch, httpx.Response(503))

    response = await client.post(
        "/digest/send-test", headers=_headers(fixture, auth_headers, "admin")
    )

    assert response.status_code == 502, response.text
    assert response.json()["type"] == "resend_failed"
    assert await _sends(db, tenant_id) == []


async def test_send_test_resend_429_passes_retry_after(
    client: httpx.AsyncClient,
    db: AsyncSession,
    auth_headers: Callable[..., dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await _fixture(db, "resend429", role="admin")
    tenant_id = fixture.tenant.id
    _resend_replies(monkeypatch, httpx.Response(429, headers={"Retry-After": "7"}))

    response = await client.post(
        "/digest/send-test", headers=_headers(fixture, auth_headers, "admin")
    )

    assert response.status_code == 429, response.text
    assert response.headers["retry-after"] == "7"
    assert response.json()["type"] == "resend_rate_limited"
    assert await _sends(db, tenant_id) == []


async def test_job_resend_401_is_permanent_5xx_retryable(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#564: the worker dead-letters a bad key at once and retries an outage."""

    fixture = await _fixture(db, "jobresend")
    tenant_id = fixture.tenant.id
    _resend_replies(monkeypatch, httpx.Response(401))
    with pytest.raises(resend.ResendError) as rejected:
        await _run_job(db, tenant_id)
    assert rejected.value.retryable is False

    _resend_replies(monkeypatch, httpx.Response(500))
    with pytest.raises(resend.ResendError) as outage:
        await _run_job(db, tenant_id)
    assert outage.value.retryable is True
    assert await _sends(db, tenant_id) == []


COVERS = [
    "GET /digest/preview",
    "GET /digest/preview/json",
    "GET /me/digest",
    "POST /digest/send-test",
    "PUT /me/digest",
]
