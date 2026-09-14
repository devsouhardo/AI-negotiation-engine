# ADR 0006: Browser uploads use presigned object-storage URLs

## Context

Quote documents and other customer files can be large, while an API request body is the wrong place to proxy those bytes. The plan's large-upload control is explicit: upload from the browser to object storage, then create the Document record after a successful upload. Production uses Cloudflare R2 through its S3 API and local development uses MinIO.

## Decision

The API creates a short-lived, tenant-scoped presigned PUT URL. The browser sends file bytes directly to object storage and calls a finalize endpoint only after the PUT succeeds. The API verifies the object metadata and creates the Document row, then enqueues parsing. The API never proxies the file bytes, and a signed URL does not grant access to another tenant's ledger or objects.

## Consequences

API memory use and request latency are independent of document size, and storage can enforce its own upload path. The browser and object store need compatible CORS and content-type settings. The finalize operation must validate size, checksum, object key, and tenant ownership, and it must be idempotent. Failed uploads can leave orphaned objects, so cleanup and retention jobs are required. A document is not available to extraction until finalization succeeds.

## Alternatives considered

- Multipart upload through FastAPI was rejected because it consumes API bandwidth and memory and is vulnerable to request-size limits at the edge.
- Base64 file content in JSON was rejected because it increases payload size and makes retries and validation worse.
- Writing files into PostgreSQL was rejected because the ledger should store document metadata and evidence references, not large binary payloads.
- A permanent public object URL was rejected because tenant documents need short-lived, scoped access and explicit API authorization.
