"""Check every external service the current Doppler config points at.

    doppler run --project apron --config <dev|prd> -- make check-integrations

Prints one line per check, PASS, FAIL or SKIP (SKIP when the check's keys are blank), and
exits 1 on any FAIL. Run it before and after swapping keys at delivery
(docs/runbooks/handover.md). Reads the environment only; every detail it prints is redacted
of secret values and URL query strings.

Side effects, all self-cleaning or rejected by design: one small object written and deleted
under _check-integrations/ in the bucket; one tiny model call per tier and one embedding
(billed, through app.ai.provider like every model call); one SMTP probe to an unknown ingest
key, which the email worker must reject. The probe is mail to our own ingest MX, never to a
supplier, so it is not a send path (golden rule 3).
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import smtplib
import ssl
import sys
import time
from collections.abc import Callable, Mapping
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr
from typing import Literal
from uuid import uuid4

import httpx
import structlog
from app.ai.embeddings import VertexEmbedder
from app.ai.provider import Prompt, Provider, Tier, TrustedText
from app.config import get_settings
from app.integrations.storage import Storage
from pydantic import BaseModel

type Env = Mapping[str, str]
type Status = Literal["PASS", "FAIL", "SKIP"]
type Check = tuple[str, tuple[str, ...], Callable[[Env], str]]

_TIMEOUT = 20.0
_HTTP_OK = 200
_FORBIDDEN = 403
_UNAUTHORIZED = 401
_DNS_MX = 15
# docs/runbooks/alerts.md "Worker silent": heartbeat every 30 s, alert after 2 min.
_WORKER_SILENT_SECONDS = 120
_SECRET_NAME = re.compile(r"KEY|SECRET|TOKEN|PASSWORD|DSN|JSON|DATABASE_URL")
_URL_QUERY = re.compile(r"(https?://[^\s?\"']+)\?[^\s\"']+")
_MIN_SECRET_LENGTH = 8


class Fail(Exception):  # noqa: N818 -- reads as the outcome it reports
    """The check reached the service and found it wrong; the message is the report detail."""


class Skip(Exception):  # noqa: N818 -- reads as the outcome it reports
    """The check does not apply to this config."""


class _Pong(BaseModel):
    ok: bool


_PING = Prompt(name="check_integrations", version="1", system_text="Set ok to true.")


def redact(text: str, env: Env) -> str:
    """Replace secret-named env values and URL query strings (presigned signatures)."""

    for name, value in env.items():
        if len(value) >= _MIN_SECRET_LENGTH and _SECRET_NAME.search(name):
            text = text.replace(value, "***")
    return _URL_QUERY.sub(r"\1?***", text)


def _text(value: bytes | str) -> str:
    return value.decode(errors="replace") if isinstance(value, bytes) else value


def database(env: Env) -> str:
    response = httpx.get(f"{env['APP_BASE_URL'].rstrip('/')}/readyz", timeout=_TIMEOUT)
    reported = response.json().get("database")
    if response.status_code != _HTTP_OK or reported != "ok":
        raise Fail(f"/readyz answered {response.status_code}, database {reported}")
    return "the API reaches its database (/readyz)"


def jwks(env: Env) -> str:
    response = httpx.get(env["AUTH_JWKS_URL"], timeout=_TIMEOUT)
    response.raise_for_status()
    keys = response.json().get("keys") or []
    if not keys:
        raise Fail("JWKS answered with no keys")
    return f"{len(keys)} signing key(s)"


def storage(env: Env) -> str:
    store = Storage(
        env["STORAGE_ENDPOINT"],
        env["STORAGE_BUCKET"],
        env["STORAGE_ACCESS_KEY"],
        env["STORAGE_SECRET_KEY"],
    )
    key = f"_check-integrations/{uuid4().hex}"
    body = b"apron check-integrations\n"
    put_url = store.presign_put(key, "text/plain", len(body))
    origin = env.get("WEB_BASE_URL", "").rstrip("/")
    cors = ""
    if origin:
        # What the browser asks before every upload; works even when the key cannot read CORS.
        preflight = httpx.options(
            put_url,
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "PUT",
                "Access-Control-Request-Headers": "content-type",
            },
            timeout=_TIMEOUT,
        )
        if preflight.headers.get("access-control-allow-origin") not in {origin, "*"}:
            raise Fail(f"bucket CORS does not allow {origin} (infra/r2-cors.json)")
        cors = f", CORS allows {origin}"
    try:
        put = httpx.put(
            put_url, content=body, headers={"content-type": "text/plain"}, timeout=_TIMEOUT
        )
        put.raise_for_status()
        info = store.head(key)
        if info is None or info.size != len(body):
            raise Fail("HEAD after the presigned PUT did not find the object")
        got = httpx.get(store.presign_get(key, 60), timeout=_TIMEOUT)
        got.raise_for_status()
        if got.content != body:
            raise Fail("the presigned GET returned different bytes")
    finally:
        store.delete(key)
    return f"bucket {store.bucket}: presigned PUT, HEAD, GET, DELETE{cors}"


async def _pings(provider: Provider, tiers: list[Tier]) -> list[str]:
    timings: list[str] = []
    for tier in tiers:
        started = time.monotonic()
        result = await provider.complete_structured(
            prompt=_PING,
            schema=_Pong,
            user_blocks=[TrustedText(text="ping")],
            subject=None,
            tier=tier,
        )
        if not result.value.ok:
            raise Fail(f"{tier} model answered ok=false")
        timings.append(f"{tier} {time.monotonic() - started:.1f} s")
    return timings


def vertex(env: Env) -> str:
    tiers: list[Tier] = ["pro", "fast"] if env.get("AI_MODEL_FAST") else ["pro"]
    provider = Provider(get_settings(), cassette_mode="off")
    return "structured call ok: " + ", ".join(asyncio.run(_pings(provider, tiers)))


def embedding(_env: Env) -> str:
    settings = get_settings()
    embedder = VertexEmbedder(settings=settings, provider=Provider(settings, cassette_mode="off"))
    vectors = asyncio.run(embedder.embed(["apron integration check"], "RETRIEVAL_QUERY"))
    if len(vectors[0]) != settings.AI_EMBED_DIMS:
        raise Fail(f"{len(vectors[0])} dims, AI_EMBED_DIMS is {settings.AI_EMBED_DIMS}")
    return f"{len(vectors[0])} dims"


def resend(env: Env) -> str:
    response = httpx.get(
        "https://api.resend.com/domains",
        headers={"Authorization": f"Bearer {env['RESEND_API_KEY']}"},
        timeout=_TIMEOUT,
    )
    if response.status_code in {_UNAUTHORIZED, _FORBIDDEN}:
        raise Fail(
            f"{response.status_code} {response.json().get('name')}: "
            "the check needs a key that can read domains"
        )
    response.raise_for_status()
    status = {domain["name"]: domain["status"] for domain in response.json()["data"]}
    senders = {
        name: parseaddr(env[name])[1].rpartition("@")[2]
        for name in ("AUTH_FROM", "DIGEST_FROM")
        if env.get(name)
    }
    if not senders:
        raise Fail("AUTH_FROM and DIGEST_FROM are blank: nothing can send")
    wrong = [
        f"{name} domain {domain} is {status.get(domain, 'not in this Resend account')}"
        for name, domain in senders.items()
        if status.get(domain) != "verified"
    ]
    if wrong:
        raise Fail("; ".join(wrong))
    return ", ".join(f"{name} {domain} verified" for name, domain in senders.items())


def nylas(env: Env) -> str:
    settings = get_settings()
    response = httpx.get(
        f"{settings.NYLAS_API_URI.rstrip('/')}/v3/applications",
        headers={"Authorization": f"Bearer {env['NYLAS_API_KEY']}", "Accept": "application/json"},
        timeout=_TIMEOUT,
    )
    response.raise_for_status()
    application = response.json()["data"]
    environment = application.get("environment")
    # Sandbox is intended until delivery, while NYLAS_ENABLED is false (#342, #659).
    if environment == "sandbox" and settings.NYLAS_ENABLED and settings.ENV == "production":
        raise Fail("NYLAS_ENABLED is true in production on a sandbox application")
    return (
        f"application {environment}, region {application.get('region')}, "
        f"NYLAS_ENABLED {str(settings.NYLAS_ENABLED).lower()}"
    )


def _mx_hosts(domain: str) -> list[str]:
    """MX hosts by priority, over DNS-over-HTTPS so no resolver library is needed."""

    response = httpx.get(
        "https://cloudflare-dns.com/dns-query",
        params={"name": domain, "type": "MX"},
        headers={"accept": "application/dns-json"},
        timeout=_TIMEOUT,
    )
    response.raise_for_status()
    records = [
        answer["data"].split()
        for answer in response.json().get("Answer", [])
        if answer.get("type") == _DNS_MX
    ]
    return [host.rstrip(".") for _, host in sorted(records, key=lambda record: int(record[0]))]


def mx(env: Env) -> str:
    if env.get("ENV") == "local":
        raise Skip("ENV local: a local ingest domain has no MX")
    domain = env["INBOUND_EMAIL_DOMAIN"]
    hosts = _mx_hosts(domain)
    if not hosts:
        raise Fail(f"no MX record for {domain}")
    message = EmailMessage()
    message["From"] = f"check-integrations@{domain}"
    message["To"] = f"in+check{uuid4().hex[:16]}@{domain}"
    message["Subject"] = "APRON integration check"
    message["Message-ID"] = make_msgid(domain=domain)
    message.set_content("Probe to an unknown ingest key. The email worker must reject it.")
    try:
        with smtplib.SMTP(hosts[0], 25, timeout=60) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.send_message(message)
    except smtplib.SMTPResponseException as error:
        reply = f"{error.smtp_code} {_text(error.smtp_error)}"
    except smtplib.SMTPRecipientsRefused as error:
        code, text = next(iter(error.recipients.values()))
        reply = f"{code} {_text(text)}"
    else:
        raise Fail(f"{hosts[0]} accepted mail to an unknown ingest key: nothing rejected it")
    if "Unknown ingest key" not in reply:
        raise Fail(f"{hosts[0]} answered {reply}, expected Unknown ingest key")
    return f"{hosts[0]} over STARTTLS rejected an unknown key: {reply}"


def metrics(env: Env) -> str:
    token = env.get("METRICS_TOKEN")
    response = httpx.get(
        f"{env['APP_BASE_URL'].rstrip('/')}/metrics-lite",
        headers={"X-Metrics-Token": token} if token else None,
        timeout=_TIMEOUT,
    )
    if response.status_code == _FORBIDDEN:
        raise Fail("403: METRICS_TOKEN does not match the API's")
    response.raise_for_status()
    counters = response.json()
    detail = (
        f"dead {counters['dead_jobs']}, queued {counters['queued_jobs']}, "
        f"oldest {counters['oldest_queued_seconds']} s, "
        f"worker seen {counters['worker_last_seen_seconds']} s ago"
    )
    if counters["worker_last_seen_seconds"] > _WORKER_SILENT_SECONDS:
        raise Fail(f"worker silent: {detail}")
    return detail


CHECKS: tuple[Check, ...] = (
    ("database", ("APP_BASE_URL",), database),
    ("jwks", ("AUTH_JWKS_URL",), jwks),
    (
        "storage",
        ("STORAGE_ENDPOINT", "STORAGE_BUCKET", "STORAGE_ACCESS_KEY", "STORAGE_SECRET_KEY"),
        storage,
    ),
    ("vertex", ("GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION", "AI_MODEL"), vertex),
    ("embedding", ("GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION", "AI_EMBED_MODEL"), embedding),
    ("resend", ("RESEND_API_KEY",), resend),
    ("nylas", ("NYLAS_API_KEY",), nylas),
    ("mx", ("INBOUND_EMAIL_DOMAIN",), mx),
    ("metrics", ("APP_BASE_URL",), metrics),
)


def run(checks: tuple[Check, ...], env: Env) -> int:
    """Print one line per check and return the exit code: 1 when any check failed."""

    failed = False
    for name, needs, check in checks:
        status: Status
        blank = [need for need in needs if not env.get(need)]
        if blank:
            status, detail = "SKIP", f"{', '.join(blank)} blank"
        else:
            try:
                status, detail = "PASS", check(env)
            except Skip as skip:
                status, detail = "SKIP", str(skip)
            except Fail as failure:
                status, detail = "FAIL", str(failure)
            except Exception as error:  # any other error is this check's FAIL line
                status, detail = "FAIL", f"{type(error).__name__}: {error}"
        print(f"{status}  {name:<9}  {redact(detail, env)}", flush=True)
        failed |= status == "FAIL"
    return 1 if failed else 0


if __name__ == "__main__":
    # The model SDK and the provider log every call and warn that no tenant is billed;
    # only the report lines matter here.
    logging.disable(logging.WARNING)
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.ERROR))
    sys.exit(run(CHECKS, os.environ))
