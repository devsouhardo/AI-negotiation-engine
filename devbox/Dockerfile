# crabbox + Daytona snapshot image for APRON: bakes the slow, static tools a box needs.
# App code is NOT copied; crabbox syncs the working tree at run time, so the build context is just devbox/.
#
# Build (repo root, after `daytona login`):
#   daytona snapshot create apron-test --dockerfile devbox/Dockerfile --context devbox --cpu 4 --memory 8 --disk 20 --region us
# Then .crabbox.yaml points at it: daytona.snapshot: apron-test

FROM python:3.12-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl gnupg git jq lsof procps sudo iptables tmux \
 && rm -rf /var/lib/apt/lists/*

# Node 22 (web app, e2e package, playwright-cli)
RUN curl -fsSL https://deb.nodesource.com/setup_22.x | bash - && apt-get install -y --no-install-recommends nodejs && rm -rf /var/lib/apt/lists/*
RUN corepack enable && corepack prepare pnpm@10.15.0 --activate

# uv (Python deps for apps/api)
RUN curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh && uv --version

# Doppler CLI: the box gets one dev service token (DOPPLER_TOKEN via env.allow) and runs everything through `doppler run`.
RUN curl -Ls https://cli.doppler.com/install.sh | sh && doppler --version

# docker-in-docker for the compose infra (postgres with pgvector, pgbouncer, minio).
# Docker PINNED to 27.0.3: 28+ defaults to the containerd overlayfs snapshotter, which Daytona's kernel rejects.
ARG DOCKER_VERSION=27.0.3
RUN curl -fsSL "https://download.docker.com/linux/static/stable/x86_64/docker-${DOCKER_VERSION}.tgz" -o /tmp/docker.tgz \
 && tar -xzf /tmp/docker.tgz -C /usr/local/bin --strip-components=1 \
 && rm /tmp/docker.tgz \
 && mkdir -p /usr/local/lib/docker/cli-plugins \
 && curl -fsSL "https://github.com/docker/compose/releases/download/v2.29.7/docker-compose-linux-x86_64" -o /usr/local/lib/docker/cli-plugins/docker-compose \
 && chmod +x /usr/local/lib/docker/cli-plugins/docker-compose \
 && dockerd --version && docker --version && docker compose version
RUN echo 'ALL ALL=(root) NOPASSWD: /usr/local/bin/dockerd, /usr/bin/dockerd, /usr/sbin/dockerd' > /etc/sudoers.d/dockerd \
 && chmod 0440 /etc/sudoers.d/dockerd

# Browser e2e: Google Chrome (the `chrome` channel playwright-cli uses), pinned playwright and playwright-cli, bundled ffmpeg for video.
ARG PLAYWRIGHT_VERSION=1.55.0
ARG PLAYWRIGHT_CLI_VERSION=0.1.19
RUN npx --yes playwright@${PLAYWRIGHT_VERSION} install --with-deps chrome \
 && npm install -g @playwright/cli@${PLAYWRIGHT_CLI_VERSION} \
 && playwright-cli --version
RUN node "$(npm root -g)/@playwright/cli/node_modules/playwright-core/cli.js" install ffmpeg
