# Static build of apps/web served by nginx. Build context is the repo root:
#   docker build -f infra/web.Dockerfile -t apron-web .
FROM node:22-alpine AS build
RUN corepack enable
WORKDIR /src
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/web/package.json apps/web/
RUN pnpm install --frozen-lockfile --filter @apron/web
COPY apps/web apps/web
# /privacy renders docs/legal/privacy-policy.md at build time
COPY docs/legal docs/legal
RUN pnpm --filter @apron/web build

FROM nginx:1.27-alpine
COPY --from=build /src/apps/web/dist /usr/share/nginx/html
# SPA: every path falls back to index.html so the router owns routing
COPY <<'CONF' /etc/nginx/conf.d/default.conf
server {
  listen 80;
  root /usr/share/nginx/html;
  location /assets/ { add_header Cache-Control "public, max-age=31536000, immutable"; }
  location / { try_files $uri /index.html; }
}
CONF
