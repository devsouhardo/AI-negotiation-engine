"""ECB historical reference-rate client.

The integration only fetches and parses the ECB document.  Persistence belongs
to the ``fx_refresh`` job, keeping network access out of every request path.
"""

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Final

import httpx
from defusedxml import ElementTree  # type: ignore[import-untyped]

from app.models.fx import FxRate

ECB_HISTORICAL_URL: Final = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
_ATTEMPTS = 3
_CURRENCY_CODE_LENGTH = 3
_TIMEOUT = httpx.Timeout(30, connect=10)


class EcbError(RuntimeError):
    """The ECB document could not be fetched or parsed."""


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _parse_rates(document: bytes) -> list[FxRate]:
    try:
        root = ElementTree.fromstring(document)
    except ElementTree.ParseError as exc:
        raise EcbError("ECB returned malformed XML") from exc

    parsed: dict[tuple[date, str], Decimal] = {}
    current_date: date | None = None
    for element in root.iter():
        if _local_name(element.tag) != "Cube":
            continue
        raw_date = element.attrib.get("time")
        if raw_date is not None:
            try:
                current_date = date.fromisoformat(raw_date)
            except ValueError as exc:
                raise EcbError(f"ECB returned an invalid rate date: {raw_date!r}") from exc
            continue
        currency = element.attrib.get("currency")
        raw_rate = element.attrib.get("rate")
        if current_date is None or currency is None or raw_rate is None:
            continue
        if (
            len(currency) != _CURRENCY_CODE_LENGTH
            or not currency.isalpha()
            or currency != currency.upper()
        ):
            raise EcbError(f"ECB returned an invalid currency code: {currency!r}")
        try:
            rate = Decimal(raw_rate)
        except InvalidOperation as exc:
            raise EcbError(f"ECB returned an invalid rate for {currency}") from exc
        if not rate.is_finite() or rate <= 0:
            raise EcbError(f"ECB returned a non-positive rate for {currency}")
        parsed[(current_date, currency)] = rate

    if not parsed:
        raise EcbError("ECB response contained no reference rates")
    return [
        FxRate(rate_date=rate_date, quote=currency, rate=rate)
        for (rate_date, currency), rate in sorted(parsed.items())
    ]


async def fetch_rates(
    *,
    client: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[FxRate]:
    """Fetch and parse 90 days of ECB EUR-based rates.

    ``client`` or ``transport`` can be supplied by tests and other callers to
    avoid a real network request.  A supplied client remains owned by its
    caller; when only a transport is supplied, this function owns the client.
    """

    if client is not None and transport is not None:
        raise ValueError("pass either client or transport, not both")

    if client is not None:
        for attempt in range(_ATTEMPTS):
            try:
                response = await client.get(ECB_HISTORICAL_URL)
                response.raise_for_status()
                return _parse_rates(response.content)
            except httpx.HTTPError as exc:
                if attempt == _ATTEMPTS - 1:
                    raise EcbError("ECB request failed after three attempts") from exc
        raise AssertionError("ECB retry loop exhausted")

    async with httpx.AsyncClient(timeout=_TIMEOUT, transport=transport) as owned_client:
        return await fetch_rates(client=owned_client)


__all__ = ["ECB_HISTORICAL_URL", "EcbError", "fetch_rates"]
