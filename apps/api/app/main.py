from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, version

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.auth.jwt import JwksCache
from app.auth.principal import router as auth_router
from app.config import Settings, get_settings
from app.db.engine import create_engine
from app.handlers import UnhandledErrorMiddleware
from app.handlers import register_handlers as install_handlers
from app.logging import configure_logging
from app.middleware import BodySizeLimitMiddleware, RateLimitMiddleware, RequestIdMiddleware
from app.middleware.responses import RecentResponses, ResponseCountMiddleware
from app.observability.sentry import init_sentry
from app.routers.activity import router as activity_router
from app.routers.approvals import router as approvals_router
from app.routers.compare import router as compare_router
from app.routers.contracts import router as contracts_router
from app.routers.csp_report import router as csp_report_router
from app.routers.digest import router as digest_router
from app.routers.documents import router as documents_router
from app.routers.evidence import router as evidence_router
from app.routers.fx import router as fx_router
from app.routers.health import router as health_router
from app.routers.home import router as home_router
from app.routers.import_mappings import router as import_mappings_router
from app.routers.imports import router as imports_router
from app.routers.ingest import router as ingest_router
from app.routers.invoices import router as invoices_router
from app.routers.items import router as items_router
from app.routers.jobs import router as jobs_router
from app.routers.mailboxes import router as mailboxes_router
from app.routers.metrics import router as metrics_router
from app.routers.negotiations import router as negotiations_router
from app.routers.opportunities import router as opportunities_router
from app.routers.policy import router as policy_router
from app.routers.price_observations import router as price_observations_router
from app.routers.purchase_orders import router as purchase_orders_router
from app.routers.purchase_requests import router as purchase_requests_router
from app.routers.quotes import router as quotes_router
from app.routers.retention import router as retention_router
from app.routers.review import router as review_router
from app.routers.rfqs import purchase_request_router as rfq_from_purchase_request_router
from app.routers.rfqs import router as rfqs_router
from app.routers.savings import router as savings_router
from app.routers.search import router as search_router
from app.routers.settings import router as settings_router
from app.routers.sites import router as sites_router
from app.routers.suppliers import router as suppliers_router
from app.routers.tenant_admin import router as tenant_admin_router
from app.routers.tenant_provision import router as tenant_provision_router
from app.routers.testing import router as testing_router
from app.routers.uploads import router as uploads_router
from app.routers.version import router as version_router


def _cors_origins(settings: Settings) -> list[str]:
    """The browser origins allowed to call this API: the web app plus, when
    configured, its staging counterpart (issue 279). Never a wildcard."""

    origins = [settings.WEB_BASE_URL]
    if settings.WEB_STAGING_BASE_URL:
        origins.append(settings.WEB_STAGING_BASE_URL)
    return origins


def register_middleware(app: FastAPI, settings: Settings) -> None:
    # Added first, so innermost: a 500 still passes CORS and gets its request id.
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(RateLimitMiddleware, settings=settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(settings),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Request-Id"],
    )
    # Added last, so outermost: it sees every status, the limiter's 429s included.
    app.state.recent_responses = RecentResponses()
    app.add_middleware(ResponseCountMiddleware, recent=app.state.recent_responses)


def register_handlers(app: FastAPI) -> None:
    """Register application exception handlers in one place."""

    install_handlers(app)


def register_routers(app: FastAPI, settings: Settings) -> None:
    app.include_router(health_router)
    app.include_router(csp_report_router)
    app.include_router(auth_router)
    app.include_router(version_router)
    app.include_router(settings_router)
    app.include_router(policy_router)
    app.include_router(digest_router)
    app.include_router(activity_router)
    app.include_router(sites_router)
    app.include_router(documents_router)
    app.include_router(evidence_router)
    app.include_router(import_mappings_router)
    app.include_router(imports_router)
    app.include_router(ingest_router)
    app.include_router(items_router)
    app.include_router(invoices_router)
    app.include_router(fx_router)
    app.include_router(jobs_router)
    app.include_router(mailboxes_router)
    app.include_router(metrics_router)
    app.include_router(price_observations_router)
    app.include_router(purchase_requests_router)
    app.include_router(rfq_from_purchase_request_router)
    app.include_router(purchase_orders_router)
    app.include_router(suppliers_router)
    app.include_router(contracts_router)
    app.include_router(rfqs_router)
    app.include_router(savings_router)
    app.include_router(search_router)
    app.include_router(quotes_router)
    app.include_router(compare_router)
    app.include_router(retention_router)
    app.include_router(review_router)
    app.include_router(negotiations_router)
    app.include_router(opportunities_router)
    app.include_router(approvals_router)
    app.include_router(home_router)
    app.include_router(uploads_router)
    app.include_router(tenant_admin_router)
    app.include_router(tenant_provision_router)
    # Test-only router (issue 291): never mounted in production, so a 404 on
    # /testing/ping there is what e2e's guard treats as proof it is safe.
    if settings.ENV != "production":
        app.include_router(testing_router)


def _package_version() -> str:
    try:
        return version("apron-api")
    except PackageNotFoundError:
        return "0.1.0"


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings if settings is not None else get_settings()
    configure_logging(resolved_settings)
    init_sentry(resolved_settings)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await application.state.rate_limit_engine.dispose()

    application = FastAPI(
        title="APRON API",
        version=_package_version(),
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    application.state.jwks_cache = JwksCache(resolved_settings.AUTH_JWKS_URL)
    # Middleware runs outside request dependencies, so it owns an app-scoped
    # engine. This also keeps test apps isolated across pytest's per-test event
    # loops instead of reusing the process-wide cached request engine.
    application.state.rate_limit_engine = create_engine(resolved_settings)
    if settings is not None:
        application.dependency_overrides[get_settings] = lambda: resolved_settings
    register_middleware(application, resolved_settings)
    register_handlers(application)
    register_routers(application, resolved_settings)
    return application


app = create_app()
