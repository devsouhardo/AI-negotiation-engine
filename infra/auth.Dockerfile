# Better Auth service (apps/auth). Build context is the repo root:
#   docker build -f infra/auth.Dockerfile -t apron-auth .
FROM node:22-alpine AS build
RUN corepack enable
WORKDIR /src
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/auth/package.json apps/auth/
RUN pnpm install --frozen-lockfile --filter @apron/auth
COPY apps/auth apps/auth
RUN pnpm --filter @apron/auth build && pnpm --filter @apron/auth --prod --legacy deploy /out

FROM node:22-alpine
ENV NODE_ENV=production
WORKDIR /app
COPY --from=build /out/node_modules ./node_modules
COPY --from=build /out/package.json ./
COPY --from=build /src/apps/auth/dist ./dist
USER node
EXPOSE 3001
# migrations are idempotent and run before the server (see package.json start)
CMD ["sh", "-c", "node dist/migrate.js && node dist/server.js"]
