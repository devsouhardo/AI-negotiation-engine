# Restore runbook (Postgres and document objects)

How to get a tenant's data back: the backup mechanism, a restore into a throwaway database, the
check that proves it, and the document-object restore that has to go with it. Issue #280.

## What is backed up

| What | How | Where | Retention |
|---|---|---|---|
| The whole `apron` database (both `public` and `auth` schemas, owners and grants included) | `pg_dump -Fc` as the superuser `apron`, by the `apron-backup` service in `infra/dokploy/web.compose.yml` (`infra/backup/pg-backup.sh`) | R2 bucket `apron-db-backups`, key `postgres/apron-<UTC stamp>.dump` | 30 days, immutable |
| Document objects (`apron-production`) | `aws s3 sync` in the same run. Keys are unique and never rewritten, so each run adds only new objects | `apron-db-backups`, key `objects/<original key>` | at least 30 days after the copy was made. A live object whose copy expires is copied again on the next run |

The job runs when the container starts, which means after every web deploy, and then every day
at 03:15 UTC. The container reports `unhealthy` in Dokploy when its last success is older than 26
hours. Nothing pages anyone yet (see `alerts.md`), so check it after deploys.

`apron-db-backups` has a bucket lock (no delete or overwrite for 30 days) and a lifecycle rule
(delete after 31 days). R2 has no object versioning (Cloudflare's S3 compatibility table lists
`PutBucketVersioning` as unsupported), so the lock plus timestamped keys stand in for it. Its
token `apron-db-backups-rw` can write only this bucket and read only `apron-production`, so a
leaked backup token cannot change documents. Doppler `prd`: `BACKUP_BUCKET`,
`BACKUP_ACCESS_KEY`, `BACKUP_SECRET_KEY`. The endpoint is `STORAGE_ENDPOINT` (same account).

Why not Dokploy's built-in database backup: it runs `pg_dump --no-owner --no-acl`. A restore
from that loses every `GRANT` to `apron_app` from roughly twenty migrations and leaves the tables
owned by the superuser, so the restored database would not run the app.

Why the superuser: `apron_migrate` and `apron_app` are `NOBYPASSRLS`, and with `FORCE ROW LEVEL
SECURITY` they dump zero tenant rows without an error (`database.md` section 9).

## Recovery objectives

- **RPO: 24 hours.** One nightly dump, plus one on every web deploy. There is no WAL archiving,
  so there is no point-in-time recovery: a failure loses everything written since the last dump.
  Do not state a tighter RPO.
- **RTO: under 2 minutes of restore work at today's size (12 MB).** Measured in the drill below.
  Restore time grows with the dump size. Nobody is paged, so response starts when someone sees
  the failure. Customer commitment: restore within one business day.

## Drill record

Run 2026-09-27 on the Dokploy host. No staging stack exists, and production has no tenants, so
the source was a throwaway database seeded with Harbor Fresh (56 tables, 2 documents). It was
bootstrapped with `init-prod.sh` and migrated as `apron_migrate`, the same way production is.
One document row pointed at a real object under `drill/` in `apron-production`, which was then
deleted to simulate loss.

| Step | Measured |
|---|---|
| Backup: dump, upload, object sync (`pg-backup drill`) | 6.7 s |
| Start and bootstrap the throwaway Postgres | 2.1 s |
| Download the dump and `pg_restore` | 5.1 s |
| Restore the deleted document object from `objects/` | 4.5 s |
| `verify_restore.py` from a laptop over an SSH tunnel (latency bound, about 1 s on the host) | 61.3 s |
| Throwaway API on the restored copy as `apron_app` until `/readyz` is ok | 9.6 s |

Result: `all 56 tables match, document round trip ok`. After deleting one `price_observation`
row in the restored copy, the verifier exited 1 with
`public.price_observation tenant 395bc034-...: a=57 b=56`. On the restored copy, every `public`
table was still owned by `apron_migrate` and `apron_app` kept its grants.

## Restore into a throwaway database

Run it on the Dokploy host (`ssh tuiber`). Never on a laptop: the dump holds every tenant's data.
Use a directory only you can read, with the Doppler `prd` values in env files (`chmod 600`):
`backup.env` holds `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` (the `BACKUP_*` pair),
`AWS_ENDPOINT_URL`, `AWS_DEFAULT_REGION=auto` and `BACKUP_BUCKET`. `storage.env` is the same,
with the `STORAGE_*` pair and `STORAGE_BUCKET`. Pick throwaway passwords `PW`, `PWM`, `PWA`.

```sh
# The backup image, built from a checkout (the running apron-backup container works too).
docker build -q -f infra/backup.Dockerfile -t apron-backup:restore .
docker network create apron-restore

# 1. A fresh Postgres with the production roles (init-prod.sh runs on the empty volume).
docker run -d --name apron-restore-db --network apron-restore -p 127.0.0.1:55442:5432 \
  -e POSTGRES_USER=apron -e POSTGRES_PASSWORD=$PW -e POSTGRES_DB=apron \
  -e POSTGRES_MIGRATE_PASSWORD=$PWM -e POSTGRES_APP_PASSWORD=$PWA \
  -v $PWD/infra/postgres/init-prod.sh:/docker-entrypoint-initdb.d/init-prod.sh:ro \
  pgvector/pgvector:pg18
until docker logs apron-restore-db 2>&1 | grep -q "init process complete"; do sleep 1; done

# 2. Pick a dump, then restore it. --clean replaces the empty auth schema init-prod.sh created.
docker run --rm --env-file backup.env --entrypoint sh apron-backup:restore \
  -c 'aws s3 ls s3://$BACKUP_BUCKET/postgres/ | tail -5'
docker run --rm --network apron-restore --env-file backup.env -e PGPASSWORD=$PW \
  --entrypoint sh apron-backup:restore -c \
  'aws s3 cp s3://$BACKUP_BUCKET/postgres/apron-<stamp>.dump /tmp/r.dump --only-show-errors &&
   pg_restore -h apron-restore-db -U apron -d apron --clean --if-exists --exit-on-error /tmp/r.dump'
```

## Verify

Run from a checkout, with the restored copy published on `127.0.0.1:55442` and the source
reachable as the superuser. For production the source is `apron-postgres-f6ghfl` on
`dokploy-network`: tunnel to its container IP. Storage values come from Doppler `prd`:

```sh
ssh -N -L 55441:<source ip>:5432 -L 55442:127.0.0.1:55442 tuiber &
cd apps/api && doppler run -p apron -c prd -- uv run python scripts/verify_restore.py \
  --a "postgresql://apron:<source pw>@127.0.0.1:55441/apron" \
  --b "postgresql://apron:$PW@127.0.0.1:55442/apron"
# expected: "all N tables match, document round trip ok", exit 0
```

It compares row counts for every table in `public` and `auth`, per tenant where the table has a
`tenant_id`. It then checks the newest document is in both copies with the same key and sha256,
and that the object behind that key hashes to it. A role subject to RLS exits 2, because it
would see empty tables that falsely match. `--no-documents` skips the document check for a
database that has none. Rows written to the source after the dump show up as differences.
Compare against the dump's time, or stop writes first.

Then point a throwaway API at it as `apron_app`, which proves the grants survived:

```sh
docker run -d --name apron-restore-api --network apron-restore \
  -e ENV=staging -e DATABASE_URL=postgresql+asyncpg://apron_app:$PWA@apron-restore-db:5432/apron \
  -e DATABASE_URL_POOLED=postgresql+asyncpg://apron_app:$PWA@apron-restore-db:5432/apron \
  <the other required settings, dummy values are fine> ghcr.io/ledgercross-team/apron-api:<tag>
docker exec apron-restore-api curl -s localhost:8000/readyz
# expected: {"status":"ok","database":"ok"}
```

## Restore a document object

A deleted or corrupted object comes back from `objects/<key>`. It takes two hops, because the
backup token cannot write to `apron-production`:

```sh
K=<storage_key from the document row>
docker run --rm -v /tmp/obj:/o --env-file backup.env --entrypoint sh apron-backup:restore \
  -c "aws s3 cp s3://\$BACKUP_BUCKET/objects/$K /o/obj --only-show-errors"
docker run --rm -v /tmp/obj:/o --env-file storage.env --entrypoint sh apron-backup:restore \
  -c "aws s3 cp /o/obj s3://\$STORAGE_BUCKET/$K --only-show-errors"
sudo rm -rf /tmp/obj
```

An object deleted more than 30 days after its last copy was made is gone. That includes objects
the retention job (#176) removed on purpose, which is the intended outcome.

## Promote or discard

Discard, the normal end of a drill:
`docker rm -f apron-restore-api apron-restore-db && docker network rm apron-restore`, then
delete the env files and any downloaded dump.

Promote, restoring production: **never done by one person.** It needs a second person present
and a change ticket naming the dump. Restore over production only after the verify step above
passes on a throwaway copy of the same dump. The order: stop `apron-api`, `apron-worker` and
`apron-auth`. Take a fresh `pg-backup` of the current state (the lock keeps it). Restore into
the production database with the same `pg_restore --clean --if-exists --exit-on-error`. Run
`database.md` section 11. Redeploy the API compose, since `apron-migrate` applies any migrations
newer than the dump. Restore the objects that the restored rows reference and that are missing.
