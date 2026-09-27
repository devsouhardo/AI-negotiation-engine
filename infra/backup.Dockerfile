# pg_dump 18 (matches the server) plus the AWS CLI for R2. Used by apron-backup in
# infra/dokploy/web.compose.yml.
FROM postgres:18-alpine
RUN apk add --no-cache aws-cli
COPY infra/backup/pg-backup.sh /usr/local/bin/pg-backup
