# APRON

APRON is the Ledgercross AI Procurement Negotiator, a procurement execution system where AI proposes, deterministic code verifies, policy decides, and humans approve high-impact actions. Its durable asset is an evidence-backed Procurement Ledger for suppliers, items, quotes, contracts, orders, invoices, negotiations, and savings events. The local stack supports quote ingestion through controlled negotiation drafts while tenant isolation, auditability, and deterministic calculations remain system boundaries.

## Quickstart

Install Docker or OrbStack, `uv`, `pnpm`, and access to the local Doppler `dev` configuration.

```sh
make install
doppler run --project apron --config dev -- make dev
doppler run --project apron --config dev -- make seed TENANT=harbor-fresh
```

Compose can report a nonzero status when the one-shot `minio-init` container exits after completing successfully. Run `bash scripts/dev-local.sh status`; if the API, auth service, or web app is not listening, use the helper command at the end of this section.

Open [http://localhost:5173](http://localhost:5173). Sign in with `buyer@harborfresh.test` or `admin@harborfresh.test` and the matching `E2E_BUYER_PASSWORD` or `E2E_ADMIN_PASSWORD` value from the local Doppler `dev` configuration. If the app windows are not already running, use `doppler run --project apron --config dev -- scripts/dev-local.sh up` after `make dev` to launch the API, worker, auth service, and web app against the local infrastructure.

## Documentation

- [Engineering guide](docs/ENGINEERING.md)
- [Architecture overview](docs/ARCHITECTURE.md)
- [Solution plan](docs/solution-plan-v1.0.txt)
- [Visual explainer](https://ss.iosrank.lol/procurement-negotiator-plan)
- [Product mock](docs/product-mock.html)

## CI

[![lint](https://github.com/ledgercross-team/APRON/actions/workflows/ci.yml/badge.svg?branch=main&job=lint)](https://github.com/ledgercross-team/APRON/actions/workflows/ci.yml)
[![doppler-wiring](https://github.com/ledgercross-team/APRON/actions/workflows/ci.yml/badge.svg?branch=main&job=doppler-wiring)](https://github.com/ledgercross-team/APRON/actions/workflows/ci.yml)
[![api](https://github.com/ledgercross-team/APRON/actions/workflows/ci.yml/badge.svg?branch=main&job=api)](https://github.com/ledgercross-team/APRON/actions/workflows/ci.yml)
[![rls-pooled](https://github.com/ledgercross-team/APRON/actions/workflows/ci.yml/badge.svg?branch=main&job=rls-pooled)](https://github.com/ledgercross-team/APRON/actions/workflows/ci.yml)
[![web](https://github.com/ledgercross-team/APRON/actions/workflows/ci.yml/badge.svg?branch=main&job=web)](https://github.com/ledgercross-team/APRON/actions/workflows/ci.yml)
[![web-image](https://github.com/ledgercross-team/APRON/actions/workflows/ci.yml/badge.svg?branch=main&job=web-image)](https://github.com/ledgercross-team/APRON/actions/workflows/ci.yml)
