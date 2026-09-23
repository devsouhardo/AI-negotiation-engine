---
kind: signal
category: observation
frequency: 1
sources: [issue-291]
domain: [documents-and-mapping, quote-comparison, savings-analytics]
status: resolved
---

`DocumentStatus.CLASSIFIED` and `DocumentStatus.EXTRACTED` are defined in
`apps/api/app/models/document.py` but nothing in the codebase ever sets
either one. `grep -rn "@job(" apps/api/app` lists every registered job
(`classify_reply`, `job_cleanup`, `supplier_score`, `verify_sender`, `noop`,
`realize_savings`, `fx_refresh`, `parse_document`, `retention_sweep`,
`tenant_export`, `tenant_delete`, `normalize_observations`,
`scan_opportunities`, `import_tabular`) and there is no `classify_document`
or `extract_quote` (or `extract_invoice`) job anywhere. `parse_document.py`
only ever lands a PDF at `parsed` (has a text layer), `review` (encrypted, no
text layer, or too many pages), or `failed`. A quote or invoice PDF's line
items never become `QuoteLine` or `PriceObservation` rows automatically --
`POST /quotes` and `POST /invoices` (`apps/api/app/routers/quotes.py`,
`invoices.py`) are structured, caller-supplied-lines APIs, not extraction
endpoints; the only place a PDF's *text* actually turns into a
`PriceObservation` is the deterministic tabular importer
(`import_tabular.py`), which never runs on a PDF, only on a CSV/XLSX mapped
through `/documents/{id}/map`.

A second, smaller gap in the same area: a plain UI upload
(`POST /documents` finalize in `apps/api/app/routers/uploads.py`) never
enqueued `parse_document` at all -- every other document-creation path
(`imports.py`, `email_inbound.py`, `email_parse.py`, `services/review.py`)
does. Fixed as part of #291 (one `enqueue` call, matching the existing
shape), so an uploaded PDF now at least reaches `parsed`/`review`/`failed`.
The classify/extract gap above is unrelated and unfixed by that.

Concretely, this means: issue #291's own Do step "upload the Meridian quote
and see it extracted" cannot reach `Extracted` -- the journey spec asserts
`Parsed` instead (the real status `quote_meridian.pdf`'s text layer reaches).
And "the realizing invoice by uploading a fixture PDF" (#291's Context
section) cannot produce a `PriceObservation` at all through a PDF path; the
journey spec instead imports a one-line invoice CSV through the same
mapping screen the first CSV-import step already exercises, to reach a real
`normalize_observations` -> `realize_savings` transition and an actually
`Realized` savings event.

Whoever picks up document classification/extraction (#207/#225/#226/#210 per
the epic map, though none of those currently describe this specific gap)
should treat this as the concrete missing piece: a `classify_document` job
that moves `parsed` -> `classified` (kind detection beyond the upload's
best-guess), and an `extract_quote`/`extract_invoice` job that turns
extracted PDF text into `QuoteLine`/`PriceObservation` rows the same way
`import_tabular.py` does for CSV rows, landing on `extracted` (or routing to
review on low confidence, the same pattern `_route_pdf_review` already uses).

## Timeline
2026-09-22 | #291's journey e2e spec hit this building "upload quote -> extracted" and "upload invoice -> realized"; fixed the plain-upload enqueue gap in scope, adjusted both spec assertions to the real reachable behavior, left this signal for the extraction stage itself.
2026-09-23 | resolved: classification landed in #483 and the pipeline chain in #494; #225 replaces the extract stub with `extract_document` dispatching to `extract_quote` / `extract_invoice` (app/jobs/extract_document.py), so a classified quote or invoice PDF now lands on `extracted` with quote_line / invoice_line rows and evidence spans, or in review with the failing check codes. The journey spec still asserts `parsed` for the uploaded Meridian PDF because e2e replays cassettes and none matches that PDF's text.
