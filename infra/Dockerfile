# Runtime image for the API and worker. Build context is the repository root:
#   docker build -f infra/Dockerfile --build-arg GIT_SHA=<sha> .
FROM python:3.12-alpine AS build

ARG GIT_SHA=unknown

COPY --from=ghcr.io/astral-sh/uv:0.12.13 /uv /uvx /bin/

WORKDIR /src
COPY apps/api/pyproject.toml apps/api/uv.lock ./

# Keep the dependency installation isolated from the source copy so Docker can
# reuse this layer when only application code changes.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv
RUN uv sync --locked --no-dev --no-install-project

COPY apps/api/app ./app

# The API's /version route and Sentry integration read the installed
# distribution version. Install the application metadata with the commit sha
# as a PEP 440 local version segment (for example, 0.1.0+abc1234).
RUN sed -i "s/^version = \"0.1.0\"$/version = \"0.1.0+${GIT_SHA}\"/" pyproject.toml \
    && uv pip install --python /opt/venv/bin/python --no-deps .

FROM python:3.12-alpine

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN apk add --no-cache curl

WORKDIR /app
COPY --from=build /opt/venv /opt/venv
# The migrate service runs `alembic upgrade head` here; script_location is the
# installed app package (app:migrations), so only the ini file is needed.
COPY apps/api/alembic.ini ./alembic.ini

RUN addgroup --system --gid 10001 apron \
    && adduser --system --uid 10001 --ingroup apron --no-create-home apron

USER apron

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
