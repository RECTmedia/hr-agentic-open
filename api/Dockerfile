# Built from the repo root (Coolify: base directory "/", Dockerfile "api/Dockerfile"): it also copies the migrations.
FROM python:3.12-slim
# WeasyPrint (report and portal-CV PDFs) needs pango; fonts so PDFs aren't blank boxes.
RUN apt-get update && apt-get install -y --no-install-recommends \
      libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libfontconfig1 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH" MIGRATIONS_DIR=/migrations
COPY api/pyproject.toml api/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY api/ ./
COPY supabase/migrations/ /migrations/
# Manager + 2 workers practice module (only used with WORKSHOP_W9_ENABLED=true); can be bind-mounted
# over /workshop-ai so local edits take effect immediately.
COPY workshop-ai/ /workshop-ai/
EXPOSE 8000
# One worker on purpose: chat cards, the AI-settings cache and the /karir caps are per process.
# Migrations run first and are idempotent; --proxy-headers so Coolify's proxy passes the real scheme and client.
# If start-up fails, stay up 10 minutes so the error can be read in Coolify's log instead of a silent restart loop.
CMD ["sh", "-c", "python scripts/migrate.py && uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips '*'; code=$?; echo \"api stopped (exit $code); waiting 10 minutes so this log can be read\"; sleep 600; exit $code"]
