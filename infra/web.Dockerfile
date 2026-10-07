# Static build of apps/web served by nginx. Build context is the repo root:
#   docker build -f infra/web.Dockerfile -t apron-web .
FROM node:22-alpine AS build
ARG GIT_SHA=unknown
ARG VITE_API_BASE_URL
ARG VITE_IT_GUIDE_URL
RUN corepack enable
WORKDIR /src
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/web/package.json apps/web/
RUN pnpm install --frozen-lockfile --filter @apron/web
COPY apps/web apps/web
# /privacy renders docs/legal/privacy-policy.md at build time
COPY docs/legal docs/legal
RUN VITE_API_BASE_URL=${VITE_API_BASE_URL} VITE_IT_GUIDE_URL=${VITE_IT_GUIDE_URL} pnpm --filter @apron/web build
RUN echo "{\"sha\":\"${GIT_SHA}\"}" > apps/web/dist/version.json

FROM nginx:1.27-alpine
ARG VITE_API_BASE_URL
# Uploads PUT straight to presigned storage URLs (#191), so the storage origin
# must be in connect-src or the browser blocks every upload (#671).
ARG STORAGE_ENDPOINT
COPY --from=build /src/apps/web/dist /usr/share/nginx/html
# Security headers (issue 279), in their own file: nginx does not inherit
# add_header from a parent block once a location sets its own, so every
# location that wants these includes this file explicitly rather than
# relying on inheritance. CSP has no 'unsafe-inline' for scripts; the build
# emits no inline script, and a nonce would need server-side templating this
# static nginx stage does not have, so it stays out of scope here.
COPY <<'HEADERS' /etc/nginx/security-headers.conf
add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self' __API_ORIGIN__ __STORAGE_ORIGIN__; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; report-uri __API_ORIGIN__/csp-report" always;
add_header Strict-Transport-Security "max-age=63072000; includeSubDomains" always;
add_header X-Content-Type-Options "nosniff" always;
add_header Referrer-Policy "strict-origin-when-cross-origin" always;
add_header Permissions-Policy "geolocation=(), camera=(), microphone=(), payment=(), usb=()" always;
HEADERS
RUN test -n "${STORAGE_ENDPOINT}" || { echo "STORAGE_ENDPOINT build arg is required (#671)" >&2; exit 1; }; \
    storage_origin="$(printf '%s' "${STORAGE_ENDPOINT}" | sed -E 's#^(https?://[^/]+).*#\1#')"; \
    sed -i -e "s#__API_ORIGIN__#${VITE_API_BASE_URL}#g" -e "s#__STORAGE_ORIGIN__#${storage_origin}#g" \
      /etc/nginx/security-headers.conf
# SPA: every path falls back to index.html so the router owns routing
COPY <<'CONF' /etc/nginx/conf.d/default.conf
server {
  listen 80;
  root /usr/share/nginx/html;
  include /etc/nginx/security-headers.conf;
  location /assets/ {
    include /etc/nginx/security-headers.conf;
    add_header Cache-Control "public, max-age=31536000, immutable";
  }
  location = /version.json {
    include /etc/nginx/security-headers.conf;
    add_header Cache-Control "no-store";
  }
  location / { try_files $uri /index.html; }
}
CONF
