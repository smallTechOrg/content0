# content0: one Cloud Run image (API, web app, MCP on one origin). Renders with Playwright's Chromium and exports
# video with ffmpeg; the fonts it draws with are the bundled ones in src/content0/fonts/bundled (no system fonts
# are relied on). `content0 selfcheck` proves the three work inside the image.
#
#   docker build -t content0:gate .
#   docker run --rm -e CONTENT0_ENV=test content0:gate content0 selfcheck
#
# Migrations run at start (`content0 serve` upgrades to the Alembic head while CONTENT0_AUTO_MIGRATE is on, the
# default), the same way sales0 and scraper0 deploy (A185).

# --- 1. the web app ---------------------------------------------------------------------------------------------
FROM node:22.16.0-bookworm-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- 2. Python dependencies -------------------------------------------------------------------------------------
FROM python:3.12-slim-bookworm AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY --from=ghcr.io/astral-sh/uv:0.9.7 /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
# The project itself is installed editable: it runs from /app/src, so content0.config.REPO_ROOT is /app and
# alembic.ini, migrations/ and frontend/dist are found next to it.
RUN uv sync --frozen --no-dev

# --- 3. runtime -------------------------------------------------------------------------------------------------
FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH" PYTHONPATH=/app/src \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    CONTENT0_HOST=0.0.0.0 CONTENT0_BROWSER_CHANNEL=chromium CONTENT0_LOG_FORMAT=json
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
# ffmpeg for MP4 and GIF; Playwright's Chromium with its system libraries (libatomic1 first: Playwright's
# bundled Node needs it before its own --with-deps installer runs). Non-root user content0 (uid 10001).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libatomic1 ca-certificates \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/* /root/.cache \
    && chmod -R a+rx /ms-playwright \
    && useradd --system --uid 10001 --create-home --home-dir /home/content0 --shell /usr/sbin/nologin content0
COPY alembic.ini ./
COPY migrations ./migrations
COPY src ./src
COPY --from=web /web/dist ./frontend/dist
USER content0
EXPOSE 8080
# Cloud Run injects $PORT.
CMD ["sh", "-c", "CONTENT0_PORT=${PORT:-8080} exec content0 serve"]
