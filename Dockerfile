FROM python:3.14.7-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app
RUN pip install --no-cache-dir uv==0.12.5

# Development and tests (ADR 0013): the workflow runs on Linux, where LangGraph's native
# dependencies load. Source, tests and config are mounted, so code changes need no rebuild.
FROM base AS dev
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --all-groups
USER 10001:10001

# Every test and the type check (ADR 0013). Adds what the app does not need:
# Chromium's headless shell, which draws the synthetic invoices; Node.js, which runs pyright
# (fetched by its first run here); and a named account, which the policy gate's CLI looks up.
FROM dev AS test
USER root
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
# libatomic1 first: Playwright's own Node.js needs it to install anything.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --create-home tester
USER 10001:10001
RUN pyright --version

FROM base AS runtime
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY config ./config
RUN uv sync --frozen --no-dev
USER 10001:10001
# The review API (ADR 0013); on k3d the Helm chart in deploy/helm runs it (milestone 8).
CMD ["invoice-review", "serve"]

# The review screen, built once and served by nginx, which forwards /api to the review API.
FROM node:26-alpine AS ui-build
WORKDIR /ui
COPY ui/package.json ui/package-lock.json ./
RUN npm ci
COPY ui/index.html ui/tsconfig.json ui/vite.config.ts ./
COPY ui/src ./src
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.29-alpine AS ui
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=ui-build /ui/dist /usr/share/nginx/html
