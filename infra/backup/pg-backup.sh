#!/bin/sh
# One APRON backup: a pg_dump of the database, then a copy of new document objects.
# The apron-backup service (infra/dokploy/web.compose.yml) runs it at start and daily at 03:15 UTC;
# run it by hand with `docker exec <apron-backup container> pg-backup [prefix]`. docs/runbooks/restore.md.
#
# The dump runs as the superuser apron: every other role is NOBYPASSRLS and would silently dump
# zero tenant rows. -Fc keeps owners and grants, so a restore needs no hand-rebuilt GRANTs
# (Dokploy's built-in backup passes --no-owner --no-acl, which is why this exists).
# Keys are timestamped and apron-db-backups has a 30-day bucket lock, so nothing is overwritten.
set -eu

prefix="${1:-postgres}"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
dump="/tmp/apron-$stamp.dump"
trap 'rm -f "$dump"' EXIT

PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -Fc -U apron -d "${PGDATABASE:-apron}" -f "$dump"
aws s3 cp "$dump" "s3://$BACKUP_BUCKET/$prefix/apron-$stamp.dump" --only-show-errors
# Document keys are unique and never rewritten, so sync only ever adds. R2 has no object
# versioning; this copy is how a deleted document comes back.
aws s3 sync "s3://$STORAGE_BUCKET" "s3://$BACKUP_BUCKET/objects" --only-show-errors

touch /tmp/last-ok
echo "backup ok s3://$BACKUP_BUCKET/$prefix/apron-$stamp.dump $(wc -c < "$dump") bytes"
